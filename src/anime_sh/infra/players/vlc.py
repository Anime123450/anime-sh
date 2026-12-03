"""VLC as a player backend, driven over its loopback HTTP control interface.

Each play starts its own VLC process — never a running VLC the user has open:
``--no-one-instance`` (and its started-from-file variant, on by default on
Windows) stop VLC from handing the URL to an existing window. That process is
the only one this module ever stops or kills.

Control is VLC's HTTP interface, bound to 127.0.0.1 on a port picked at run
time and protected by a fresh random password per play. The password is passed
to that one child on its command line and kept in memory; it is never written
to config, settings or logs (the debug log redacts it).

VLC has no "end of file" event over HTTP, so a natural end is inferred: a
transition from playing to stopped, with a known duration, the last position
within ``max(5 s, 2 %)`` of the end, and no stop requested by us. That is
best-effort — stopping by hand inside that window reads as a natural end and
can start the next episode. Unknown duration or the window simply closing never
counts as finished.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import ntpath
import os
import posixpath
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import AsyncIterator, Callable, Mapping
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from ...domain.errors import PlayerError, PlayerUnavailable
from ...domain.models import Stream
from ...domain.subtitles import player_language_tags, prioritize_subtitles, repair_webvtt
from .mpv import _DEFAULT_UA, _is_fetchable, check_media_url
from .vlc_http import VlcAuthRejected, VlcControlError, VlcHttpClient, VlcUnreachable

log = logging.getLogger(__name__)

_PORT_ATTEMPTS = 3
#: Headers VLC can send for an HTTP input. Anything else cannot be expressed.
_SUPPORTED_HEADERS = frozenset({"user-agent", "referer"})


def reached_end(position_s: float, duration_s: float) -> bool:
    """Whether a stop at ``position_s`` counts as the episode having ended."""
    if duration_s <= 0:
        return False
    return position_s >= duration_s - max(5.0, 0.02 * duration_s)


def _free_port() -> int:
    """A port the OS says is free on loopback right now.

    There is a window between closing this socket and VLC binding it; a
    collision there shows up as a refused password and is retried.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------- #
# Finding vlc
# --------------------------------------------------------------------------- #
def _standard_locations(platform: str, env: Mapping[str, str]) -> list[str]:
    if platform == "win32":
        roots = [env.get("ProgramFiles"), env.get("ProgramW6432"),
                 env.get("ProgramFiles(x86)")]
        found = [ntpath.join(r, "VideoLAN", "VLC", "vlc.exe") for r in roots if r]
        if env.get("LOCALAPPDATA"):
            found.append(ntpath.join(env["LOCALAPPDATA"], "Programs", "VideoLAN",
                                     "VLC", "vlc.exe"))
        return found
    if platform == "darwin":
        return ["/Applications/VLC.app/Contents/MacOS/VLC"]
    return ["/usr/bin/vlc", "/usr/local/bin/vlc", "/snap/bin/vlc",
            "/var/lib/flatpak/exports/bin/org.videolan.VLC"]


def _in_folder(folder: str, platform: str) -> list[str]:
    if platform == "win32":
        return [ntpath.join(folder, "vlc.exe")]
    if platform == "darwin":
        return [posixpath.join(folder, "Contents", "MacOS", "VLC"),
                posixpath.join(folder, "VLC.app", "Contents", "MacOS", "VLC"),
                posixpath.join(folder, "vlc")]
    return [posixpath.join(folder, "vlc")]


def find_vlc(
    path_override: str = "", *,
    which: Callable[[str], str | None] = shutil.which,
    platform: str = sys.platform,
    env: Mapping[str, str] | None = None,
    exists: Callable[[str], bool] = os.path.isfile,
) -> tuple[str | None, str]:
    """``(executable, detail)``: the configured path, then PATH, then the usual
    install locations. A configured path that is wrong is reported as such,
    rather than quietly replaced by some other VLC."""
    env = os.environ if env is None else env
    override = path_override.strip().strip('"')
    if override:
        override = os.path.expanduser(override)
        if exists(override):
            return override, "from player.vlc_path"
        if os.path.isdir(override):
            for candidate in _in_folder(override, platform):
                if exists(candidate):
                    return candidate, "from player.vlc_path"
        return None, (f"player.vlc_path is set to {override!r}, but there is no "
                      "VLC there — fix it or clear it to auto-detect")
    on_path = which("vlc")
    if on_path:
        return on_path, "found on PATH"
    for candidate in _standard_locations(platform, env):
        if exists(candidate):
            return candidate, "found in the standard install location"
    return None, ("VLC not found on PATH or in the standard install location — "
                  "install it from https://www.videolan.org or set player.vlc_path")


# --------------------------------------------------------------------------- #
# Playback
# --------------------------------------------------------------------------- #
@dataclass(slots=True)
class VlcEvent:
    position_s: int
    duration_s: int
    paused: bool
    eof: bool
    # "eof" (inferred natural end), "stop" (stopped early / by us) or
    # "disconnect" (the window closed). Only "eof" may trigger auto-next.
    reason: str | None = None


class VlcPlaybackHandle:
    """One VLC process and its control client. Owns exactly that process."""

    def __init__(self, proc, client, *, poll_interval: float = 0.5,
                 temporary_files: tuple[str, ...] = ()) -> None:
        self._proc = proc
        self._client = client
        self._poll = poll_interval
        self._temporary_files = temporary_files
        self._stop_requested = False
        self._pos = 0
        self._dur = 0

    def _end(self, reason: str) -> VlcEvent:
        return VlcEvent(self._pos, self._dur, False, eof=True, reason=reason)

    async def events(self) -> AsyncIterator[VlcEvent]:
        seen_playing = False
        while True:
            if self._stop_requested:
                yield self._end("stop")
                return
            if self._proc.poll() is not None:
                yield self._end("disconnect")
                return
            try:
                st = await self._client.status()
            except VlcControlError:
                yield self._end("stop" if self._stop_requested else "disconnect")
                return
            if st.state in ("playing", "paused"):
                seen_playing = True
                self._pos, self._dur = st.time_s, st.length_s
                yield VlcEvent(self._pos, self._dur, st.state == "paused", eof=False)
            elif st.state == "stopped" and seen_playing:
                natural = not self._stop_requested and reached_end(self._pos, self._dur)
                yield self._end("eof" if natural else "stop")
                return
            await asyncio.sleep(self._poll)

    async def seek(self, seconds: int) -> None:
        await self._client.seek(seconds)

    async def pause(self) -> None:
        await self._client.pause()

    async def resume(self) -> None:
        await self._client.resume()

    async def stop(self) -> None:
        self._stop_requested = True
        if self._proc.poll() is None:
            with contextlib.suppress(Exception):
                await self._client.stop()
        await _close(self._proc)
        for path in self._temporary_files:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            except OSError as exc:
                log.debug("could not remove temporary subtitle file (%s)", type(exc).__name__)
        self._temporary_files = ()

    async def wait(self) -> None:
        async for ev in self.events():
            if ev.eof:
                return


async def _close(proc) -> None:
    """Stop *our* child: terminate, then kill if it ignores that."""
    if proc.poll() is not None:
        return
    with contextlib.suppress(Exception):
        proc.terminate()
    try:
        await asyncio.to_thread(proc.wait, 5)
    except Exception:
        with contextlib.suppress(Exception):
            proc.kill()


def _spawn(argv: list[str]):
    return subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _redact(argv: list[str]) -> list[str]:
    return ["--http-password=***" if a.startswith("--http-password=") else a
            for a in argv]


_MAX_SUBTITLE_BYTES = 16 * 1024 * 1024
_SUBTITLE_SUFFIXES = {".ass", ".srt", ".ssa", ".sub", ".vtt"}


def _download_remote_subtitle(url: str, headers: Mapping[str, str]) -> str:
    """Download one external subtitle for VLC's local-only ``--sub-file``.

    Restrict the response size and keep sensitive query parameters out of any
    exception/log text. VLC owns no temporary-file lifecycle, so the playback
    handle removes the file when its process is stopped.
    """
    request_headers = {
        "User-Agent": next((v for k, v in headers.items() if k.lower() == "user-agent"), _DEFAULT_UA),
    }
    referer = next((v for k, v in headers.items() if k.lower() == "referer"), None)
    if referer:
        request_headers["Referer"] = referer
    suffix = PurePosixPath(urlsplit(url).path).suffix.lower()
    if suffix not in _SUBTITLE_SUFFIXES:
        suffix = ".srt"
    path = None
    try:
        with tempfile.NamedTemporaryFile(prefix="anime-sh-sub-", suffix=suffix, delete=False) as f:
            path = f.name
            with urlopen(Request(url, headers=request_headers), timeout=20) as response:
                data = response.read(_MAX_SUBTITLE_BYTES + 1)
            if len(data) > _MAX_SUBTITLE_BYTES:
                raise ValueError("subtitle exceeds size limit")
            if suffix == ".vtt":
                # Same repair as mpv: a blank line inside a cue cut the rest.
                text = data.decode("utf-8-sig", errors="replace")
                if text.lstrip().startswith("WEBVTT"):
                    data = repair_webvtt(text).encode("utf-8")
            f.write(data)
        return path
    except Exception:
        if path is not None:
            with contextlib.suppress(OSError):
                os.unlink(path)
        raise PlayerError(
            "VLC could not download the subtitle; try another source or mpv"
        ) from None


class VlcPlayer:
    name = "vlc"

    def __init__(
        self, executable: str, *, extra_args: list[str] | None = None,
        spawn: Callable[[list[str]], object] | None = None,
        client_factory: Callable[[int, str], object] | None = None,
        pick_port: Callable[[], int] | None = None,
        ready_timeout: float = 15.0, poll_interval: float = 0.5,
    ) -> None:
        self.executable = executable
        self.extra_args = list(extra_args or [])
        self._spawn = spawn or _spawn
        self._client_factory = client_factory or (lambda port, pw: VlcHttpClient(port, pw))
        self._pick_port = pick_port or _free_port
        self._ready_timeout = ready_timeout
        self._poll = poll_interval

    def available(self) -> bool:
        return os.path.isfile(self.executable)

    def _argv(self, stream: Stream, title: str, start_s: int, port: int,
              password: str, *, default_subtitle_path: str | None = None) -> list[str]:
        headers = {k.lower(): v for k, v in stream.headers.items()}
        argv = [
            self.executable,
            # Our own instance: never hand the URL to a VLC the user has open.
            "--no-one-instance",
            "--no-one-instance-when-started-from-file",
            "--no-playlist-enqueue",
            "--no-qt-privacy-ask",
            "--extraintf=http",
            "--http-host=127.0.0.1",
            f"--http-port={port}",
            f"--http-password={password}",
            f"--meta-title={title}",
            # A whole HLS master (one with its own subtitle renditions is not
            # pinned to a variant) plays at the top variant for the rest of
            # the episode. VLC's default adaptive logic starts low and steps
            # down whenever its bandwidth estimate dips: the 360p complaint.
            "--adaptive-logic=highest",
        ]
        if headers.get("referer"):
            argv.append(f"--http-referrer={headers['referer']}")
        if start_s > 0:
            argv.append(f"--start-time={int(start_s)}")
        preferred = player_language_tags(stream.preferred_subtitle_language)
        if preferred:
            argv.append(f"--sub-language={preferred}")
        subs = prioritize_subtitles(
            stream.subtitles, stream.preferred_subtitle_language
        )
        # Secondary inputs are as untrusted as the stream URL: an unsupported
        # one costs that track, not the episode.
        slaves = [stream.audio_url] if stream.audio_url and _is_fetchable(stream.audio_url) else []
        if subs:
            first = default_subtitle_path or subs[0].url
            if _is_fetchable(first):
                argv.append(f"--sub-file={first}")
            slaves += [s.url for s in subs[1:] if _is_fetchable(s.url)]
        if slaves:
            # The separate audio track (a split multi-dub master) rides here too.
            argv.append("--input-slave=" + "#".join(slaves))
        argv += self.extra_args
        # "--" ends option parsing, so a URL can never be read as a VLC option.
        argv += ["--", check_media_url(stream.url)]
        # Per-input, after the URL: vlc.exe sets its own user agent on the
        # libvlc instance after parsing the command line, so a global
        # --http-user-agent is silently replaced by "VLC/3.x" (seen on 3.0.23).
        argv.append(f":http-user-agent={headers.get('user-agent') or _DEFAULT_UA}")
        return argv

    async def play(
        self, stream: Stream, *, title: str, start_s: int = 0
    ) -> VlcPlaybackHandle:
        unsupported = sorted(k for k in stream.headers
                             if k.lower() not in _SUPPORTED_HEADERS)
        if unsupported:
            # Refused before launch: dropping them would play a broken stream
            # (or nothing) with no hint why.
            raise PlayerError(
                "VLC can't send the HTTP header(s) this source needs: "
                f"{', '.join(unsupported)}. Try another source, or switch to mpv "
                "(`anime config set player.name mpv`), which supports them."
            )

        check_media_url(stream.url)  # refuse before downloading subtitles or launching
        subs = prioritize_subtitles(
            stream.subtitles, stream.preferred_subtitle_language
        )
        temporary_files: tuple[str, ...] = ()
        default_subtitle_path: str | None = None
        if subs and urlsplit(subs[0].url).scheme.lower() in {"http", "https"}:
            default_subtitle_path = await asyncio.to_thread(
                _download_remote_subtitle, subs[0].url, stream.headers
            )
            temporary_files = (default_subtitle_path,)

        transferred = False
        try:
            for attempt in range(1, _PORT_ATTEMPTS + 1):
                port = self._pick_port()
                password = secrets.token_urlsafe(32)
                argv = self._argv(
                    stream, title, start_s, port, password,
                    default_subtitle_path=default_subtitle_path,
                )
                log.debug("launching VLC (attempt %d): %s", attempt, _redact(argv))
                try:
                    proc = await asyncio.to_thread(self._spawn, argv)
                except FileNotFoundError:
                    raise PlayerUnavailable(f"VLC not found at {self.executable}") from None
                except OSError as e:
                    raise PlayerError(f"couldn't start VLC: {e}") from None
                client = self._client_factory(port, password)
                try:
                    outcome = await self._wait_ready(proc, client)
                except Exception:
                    await _close(proc)
                    raise
                if outcome == "ready":
                    transferred = True
                    return VlcPlaybackHandle(
                        proc, client, poll_interval=self._poll,
                        temporary_files=temporary_files,
                    )
                await _close(proc)
                if outcome == "timeout":
                    raise PlayerError(
                        f"VLC started but its control interface did not answer within "
                        f"{self._ready_timeout:g}s")
                log.debug("VLC control port %d was taken; retrying", port)
            raise PlayerError(
                f"couldn't get a free loopback port for VLC's control interface after "
                f"{_PORT_ATTEMPTS} tries")
        finally:
            if not transferred:
                for path in temporary_files:
                    with contextlib.suppress(OSError):
                        os.unlink(path)

    async def _wait_ready(self, proc, client) -> str:
        """``"ready"``, ``"collision"`` or ``"timeout"``; raises if VLC exits."""
        deadline = time.monotonic() + self._ready_timeout
        while True:
            code = proc.poll()
            if code is not None:
                raise PlayerError(
                    f"VLC exited with code {code} before its control interface "
                    "came up")
            try:
                await client.status()
                return "ready"
            except VlcAuthRejected:
                return "collision"
            except VlcUnreachable:
                pass  # not listening yet
            except VlcControlError:
                return "collision"  # someone else's server on our port
            if time.monotonic() >= deadline:
                return "timeout"
            await asyncio.sleep(self._poll)
