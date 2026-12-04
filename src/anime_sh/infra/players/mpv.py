"""mpv player driven over its JSON IPC socket.

We talk to mpv through ``--input-ipc-server`` rather than parsing stdout, which
is what makes position tracking, resume, and intro-skip actually work. The
transport differs by OS -- a Windows named pipe vs a Unix domain socket -- and
that difference is abstracted here on day one (§14).

Both are driven by asyncio itself (``create_pipe_connection`` on the Windows
Proactor loop, ``create_unix_connection`` elsewhere), so a read that is waiting
for mpv never occupies a handle that a write needs. That is not a style choice:
the first version read the Windows pipe from a worker thread through an
ordinary synchronous handle, and Windows serialises synchronous I/O per handle
-- every ``seek``/``quit`` the loop wrote waited until mpv next said something.
Against a stalled host that was a 95 second freeze. ``_ThreadedPipeIpc`` is the
fallback for a Windows loop without overlapped pipes; there writes go through
their own thread so the loop at least never blocks on them.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import os
import queue as _queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from typing import AsyncIterator
from urllib.parse import urlsplit

from ...domain.errors import PlayerError, PlayerUnavailable
from ...domain.models import Stream
from ...domain.subtitles import (
    player_language_tags,
    prioritize_subtitles,
    repair_webvtt,
)

log = logging.getLogger(__name__)


@dataclass(slots=True)
class MpvEvent:
    position_s: int
    duration_s: int
    paused: bool
    eof: bool
    # mpv's end-file reason: "eof" (played out) vs "quit"/"stop" (user left).
    # Only "eof" should trigger auto-next. "error" means mpv could not play it
    # (404, DNS failure, stalled host, unsupported format) -- or went away
    # before ever showing a frame.
    reason: str | None = None
    # mpv's own words for an "error" (its end-file ``file_error``, e.g.
    # "loading failed"), so a failed stream can say why instead of just "failed".
    error: str | None = None


# mpv's documented exit statuses. When it dies before the IPC socket is up this
# is the only account of why we get, and "exited (code 2)" alone explains nothing.
_EXIT_REASONS = {
    1: "it failed to initialise",
    2: "it could not play the stream (not found, refused or unreadable)",
    3: "some files could not be played",
}


def _exited_early(proc: subprocess.Popen) -> PlayerError:
    code = proc.returncode
    why = _EXIT_REASONS.get(code)
    return PlayerError(
        f"mpv exited (code {code}) before IPC was ready" + (f": {why}" if why else "")
    )


def _ipc_path() -> str:
    token = uuid.uuid4().hex[:12]
    if sys.platform == "win32":
        return rf"\\.\pipe\anime-sh-{token}"
    return os.path.join(tempfile.gettempdir(), f"anime-sh-{token}.sock")


# How often to retry connecting while mpv has not created its socket yet.
_CONNECT_POLL_S = 0.05
# A message line from mpv is a few hundred bytes; this only bounds a runaway.
_MAX_LINE_BYTES = 8 * 1024 * 1024


class _LineParser:
    """Bytes in, decoded JSON messages out. Shared by every transport."""

    def __init__(self) -> None:
        self._buf = b""

    def feed(self, data: bytes) -> list[dict]:
        self._buf += data
        *lines, self._buf = self._buf.split(b"\n")
        if len(self._buf) > _MAX_LINE_BYTES:
            self._buf = b""  # one runaway line must not become unbounded memory
        out: list[dict] = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if isinstance(msg, dict):
                out.append(msg)
        return out


def _encode(obj: dict) -> bytes:
    return (json.dumps(obj) + "\n").encode()


class _IpcProtocol(asyncio.Protocol):
    def __init__(self, queue: asyncio.Queue) -> None:
        self._queue = queue
        self._parser = _LineParser()

    def data_received(self, data: bytes) -> None:
        for msg in self._parser.feed(data):
            self._queue.put_nowait(msg)

    def connection_lost(self, exc: Exception | None) -> None:
        self._queue.put_nowait(None)  # transport closed / mpv gone


class _AsyncIpc:
    """mpv IPC over asyncio's own transports. Nothing here blocks the loop,
    and cancelling ``connect`` is just cancelling a coroutine."""

    def __init__(self, path: str) -> None:
        self._path = path
        self.queue: asyncio.Queue[dict | None] = asyncio.Queue()
        self._transport: asyncio.BaseTransport | None = None

    async def _open(self, loop: asyncio.AbstractEventLoop) -> None:
        def factory() -> _IpcProtocol:
            return _IpcProtocol(self.queue)

        if sys.platform == "win32":
            self._transport, _ = await loop.create_pipe_connection(  # type: ignore[attr-defined]
                factory, self._path
            )
        else:
            self._transport, _ = await loop.create_unix_connection(factory, self._path)

    async def connect(self, timeout: float, proc: subprocess.Popen) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        last: BaseException | None = None
        while True:
            # If mpv already exited (e.g. a fatal load error), stop waiting --
            # the IPC pipe is never coming, and we want to fail fast so the
            # caller can try the next stream.
            if proc.poll() is not None:
                raise _exited_early(proc)
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                # Bounded: on Windows a busy pipe makes the loop retry on its
                # own, with no end, if we let it. (asyncio.timeout, not
                # wait_for: wait_for can turn a cancellation that lands as the
                # attempt fails into that attempt's OSError, and the loop then
                # carried on connecting for the whole timeout after play() was
                # cancelled.)
                async with asyncio.timeout(max(remaining, 0.1)):
                    await self._open(loop)
                return
            except OSError as exc:  # not there yet (FileNotFound / refused) or timed out
                last = exc
            await asyncio.sleep(_CONNECT_POLL_S)
        raise PlayerError(f"could not connect to mpv IPC at {self._path}: {last}")

    def send(self, obj: dict) -> None:
        t = self._transport
        if t is None or t.is_closing():
            return
        with contextlib.suppress(OSError, RuntimeError):
            t.write(_encode(obj))  # type: ignore[attr-defined]  # buffered, never blocks

    def close(self) -> None:
        t, self._transport = self._transport, None
        if t is not None:
            with contextlib.suppress(OSError, RuntimeError):
                # abort(): drop whatever is still queued. close() would wait to
                # flush it to a peer that may never read again.
                t.abort()  # type: ignore[attr-defined]


class _ThreadedPipeIpc:
    """Windows fallback for an event loop without overlapped pipes
    (``SelectorEventLoop``): a plain synchronous pipe handle.

    Windows serialises synchronous I/O per handle, so a write still waits while
    the reader thread sits in ``read``: a ``seek`` goes out when mpv next speaks
    (it does, every second or so, while playing). What this class guarantees is
    that the *event loop* never waits on the pipe -- writes get their own thread
    -- and that the handle is closed only by the reader, once its read has
    returned (closing a handle under a blocked read is undefined). The reader
    returns when mpv exits, which ``stop()`` makes happen by killing the process
    rather than by asking nicely and waiting.
    """

    def __init__(self, path: str) -> None:
        self._path = path
        self.queue: asyncio.Queue[dict | None] = asyncio.Queue()
        self._fp: io.FileIO | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._out: _queue.SimpleQueue[bytes | None] = _queue.SimpleQueue()

    def _try_open(self) -> None:
        self._fp = open(self._path, "r+b", buffering=0)  # noqa: SIM115 -- closed by the reader thread

    async def connect(self, timeout: float, proc: subprocess.Popen) -> None:
        loop = self._loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        last: BaseException | None = None
        while True:
            if proc.poll() is not None:
                raise _exited_early(proc)
            try:
                # One quick attempt per thread hop; the waiting happens in
                # asyncio.sleep below, which is what makes this cancellable.
                await asyncio.to_thread(self._try_open)
                break
            except OSError as exc:
                last = exc
            if loop.time() >= deadline:
                raise PlayerError(f"could not connect to mpv IPC at {self._path}: {last}")
            await asyncio.sleep(_CONNECT_POLL_S)
        # Daemon threads: a reader parked in read() must not keep the
        # interpreter alive after the app has exited.
        threading.Thread(target=self._read_loop, daemon=True, name="mpv-ipc-read").start()
        threading.Thread(target=self._write_loop, daemon=True, name="mpv-ipc-write").start()

    def _deliver(self, msg: dict | None) -> None:
        with contextlib.suppress(RuntimeError):  # loop already closed
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self.queue.put_nowait, msg)

    def _read_loop(self) -> None:
        fp = self._fp
        parser = _LineParser()
        try:
            while fp is not None:
                try:
                    data = fp.read(4096)
                except (ValueError, OSError):
                    break
                if not data:
                    break
                for msg in parser.feed(data):
                    self._deliver(msg)
        finally:
            self._deliver(None)
            self._out.put(None)  # release the writer too
            with contextlib.suppress(Exception):
                if fp is not None:
                    fp.close()

    def _write_loop(self) -> None:
        while True:
            data = self._out.get()
            if data is None or self._fp is None:
                return
            try:
                self._fp.write(data)
            except (ValueError, OSError):
                return

    def send(self, obj: dict) -> None:
        self._out.put(_encode(obj))

    def close(self) -> None:
        self._out.put(None)  # the reader owns the handle; see class docstring


def _make_ipc(path: str) -> _AsyncIpc | _ThreadedPipeIpc:
    loop = asyncio.get_running_loop()
    if sys.platform == "win32" and not hasattr(loop, "create_pipe_connection"):
        return _ThreadedPipeIpc(path)
    return _AsyncIpc(path)


def _kill(proc: subprocess.Popen) -> None:
    """Make sure ``proc`` is gone. Synchronous but bounded: killing is
    immediate, and this runs on paths (cancellation, failed connect) where an
    ``await`` may itself be interrupted."""
    if proc.poll() is not None:
        return
    with contextlib.suppress(OSError):
        proc.kill()
    with contextlib.suppress(subprocess.TimeoutExpired, OSError):
        proc.wait(timeout=2)


# `stop()` asks mpv to quit and waits this long before taking the process away.
# A healthy mpv exits in well under a second; one stuck on a dead host may not
# answer at all, and the caller is a UI that is waiting.
_QUIT_GRACE_S = 1.0
_TERMINATE_GRACE_S = 1.5


class MpvPlaybackHandle:
    def __init__(self, proc: subprocess.Popen, transport: _AsyncIpc | _ThreadedPipeIpc) -> None:
        self._proc = proc
        self._t = transport
        self._queue = transport.queue
        self._stopping = False

    def _send(self, *command) -> None:
        # Never blocks and never raises: a command to an mpv that is already
        # gone is simply dropped.
        self._t.send({"command": list(command)})

    async def events(self) -> AsyncIterator[MpvEvent]:
        # Observe the properties we care about; mpv pushes changes.
        self._send("observe_property", 1, "time-pos")
        self._send("observe_property", 2, "duration")
        self._send("observe_property", 3, "pause")
        position = 0
        duration = 0
        paused = False
        progressed = False
        while True:
            msg = await self._queue.get()
            if msg is None:  # transport closed / process gone
                self._queue.put_nowait(None)  # any later events() ends too
                if self._stopping:
                    reason, error = "stop", None
                elif progressed:
                    reason, error = "disconnect", None
                else:
                    # mpv went away without ever showing a frame. Reading that
                    # as a normal close made a dead stream look like a clean
                    # end of playback.
                    code = self._proc.poll()
                    reason = "error"
                    error = "mpv closed before playback started" + (
                        f" (exit code {code})" if code is not None else ""
                    )
                    log.info("mpv: %s", error)
                yield MpvEvent(position, duration, paused, eof=True, reason=reason, error=error)
                return
            event = msg.get("event")
            if event == "property-change":
                name, value = msg.get("name"), msg.get("data")
                if name == "time-pos" and value is not None:
                    # mpv reports this every frame (24/s measured); consumers
                    # work in whole seconds, so only a new one is worth a wakeup.
                    second = int(value)
                    if second == position and progressed:
                        continue
                    position = second
                    progressed = progressed or position > 0
                    yield MpvEvent(position, duration, paused, eof=False)
                elif name == "duration" and value is not None:
                    duration = int(value)
                elif name == "pause":
                    paused = bool(value)
            elif event in (
                "end-file", "shutdown",
            ):
                reason = msg.get("reason", "eof" if event == "end-file" else "shutdown")
                error = None
                if reason == "error":
                    error = str(msg.get("file_error") or "unknown error")
                    log.info("mpv could not play the stream: %s", error)
                yield MpvEvent(position, duration, paused, eof=True, reason=reason, error=error)
                return

    async def seek(self, seconds: int) -> None:
        self._send("seek", seconds, "absolute")

    async def _wait_exit(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while self._proc.poll() is None:
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(0.05)
        return True

    async def stop(self) -> None:
        """Close mpv, within a few seconds, whatever state it is in.

        ``quit`` is only a courtesy: mpv blocked on a stalled host may never act
        on it, so after a short grace the process is terminated and then killed.
        Safe to call twice, and it does not leave mpv behind when cancelled.
        """
        self._stopping = True
        try:
            if self._proc.poll() is None:
                self._send("quit")
                if not await self._wait_exit(_QUIT_GRACE_S):
                    with contextlib.suppress(OSError):
                        self._proc.terminate()
                    await self._wait_exit(_TERMINATE_GRACE_S)
        finally:
            _kill(self._proc)  # no-op when it already exited
            self._t.close()

    async def wait(self) -> None:
        """Block until playback finishes (EOF or the window is closed)."""
        async for ev in self.events():
            if ev.eof:
                return


# A browser UA so CDNs that sniff the user-agent serve real media, not a decoy.
_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:150.0) "
    "Gecko/20100101 Firefox/150.0"
)


def resolve_binary(binary: str) -> str | None:
    """The player executable that will actually be launched, or None.

    Public because `anime doctor` has to report *this* path and not whatever
    `shutil.which` finds first -- see the .com/.exe note below. A diagnostic that
    names a binary the app would never run sends the reader after the wrong
    suspect, and this resolution exists precisely because of a bug whose symptom
    ("mpv opens no window") doctor is the tool you reach for.
    """
    found = shutil.which(binary)
    if found is None:
        return None
    # Prefer the GUI mpv.exe over the console mpv.com on Windows: the console
    # build can attach to the parent terminal and never open a video window.
    if found.lower().endswith(".com"):
        exe = found[:-4] + ".exe"
        if os.path.exists(exe):
            return exe
    return found


# Buffering defaults for streamed HLS. mpv was given none of these, so it ran on
# its default `--demuxer-readahead-secs=1` — one second of lookahead for a stream
# that arrives in multi-second segments, each of which may pass through the local
# de-obfuscating proxy first. Any hiccup upstream became a visible stall on a
# connection with bandwidth to spare.
#
# 20 s / 120 s of lookahead then still left playback exposed: the buffer was
# only ever two minutes deep, so a CDN slow spell longer than that drained it.
# Now mpv keeps reading until it has the whole episode (a day of seconds is
# "no limit" for anything this plays) and holds on to it, so a stall can only
# happen before the download has got that far, and a rewind never refetches.
# A 24-minute 1080p episode measured ~0.5-0.7 GiB; the byte caps leave room for
# a film. The cost is that bandwidth up front, which is the point.
#
# These are *defaults*: `player.args` from config is appended after them, and mpv
# takes the last occurrence of an option, so anything set there still wins.
_BUFFER_ARGS = (
    "--cache=yes",
    "--cache-secs=86400",
    "--demuxer-readahead-secs=86400",
    "--demuxer-max-bytes=3GiB",
    "--demuxer-max-back-bytes=1GiB",
    # mpv's default is 60 s per network operation. A host that accepts the
    # connection and then says nothing is not worth waiting a minute on when the
    # next source is a keypress away; 15 s still outlasts a slow-but-alive CDN.
    "--network-timeout=15",
)


_MAX_SUBTITLE_BYTES = 16 * 1024 * 1024
_SUBTITLE_KEEP_S = 24 * 3600


def _subtitle_dir():
    from pathlib import Path
    d = Path(tempfile.gettempdir()) / "anime-sh-subs"
    d.mkdir(parents=True, exist_ok=True)
    return d


# The prefetch sits between Enter and the mpv window, so it gets a hard total
# budget. urlopen's timeout bounds each socket operation, not the download: a
# host that keeps sending a few bytes at a time never trips it, and on Windows
# the DNS lookup ignores it altogether. One launch sat in this fetch for over
# four minutes. Past the budget mpv streams the track by URL, as it did before.
_SUBTITLE_FETCH_DEADLINE_S = 6.0


def _fetch_subtitle(url: str, headers: dict) -> bytes:
    from urllib.request import Request, urlopen
    budget = _SUBTITLE_FETCH_DEADLINE_S
    deadline = time.monotonic() + budget
    chunks: list[bytes] = []
    size = 0
    with urlopen(Request(url, headers=headers), timeout=budget) as r:
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError("subtitle download ran past its time budget")
            # read1, not read(n): read(n) keeps receiving until it has n bytes,
            # so the deadline would only be checked once the file had finished.
            chunk = r.read1(64 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > _MAX_SUBTITLE_BYTES:
                raise ValueError("subtitle exceeds size limit")
    return b"".join(chunks)


async def _localize_subtitle_bounded(stream: Stream) -> str | None:
    """``_localize_subtitle`` off the event loop, abandoned past its budget.

    The fetch enforces the budget itself once connected; this catches what it
    cannot see, like a hung DNS lookup. The worker thread may finish later, but
    the launch no longer waits for it.
    """
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_localize_subtitle, stream),
            _SUBTITLE_FETCH_DEADLINE_S + 1,
        )
    except TimeoutError:
        log.debug("subtitle prefetch ran past its budget; mpv will stream it")
        return None


def _localize_subtitle(stream: Stream) -> str | None:
    """Download the chosen WebVTT track, repair it, and return a local path.

    mpv streamed the provider's file as-is, and a blank line inside one cue made
    it drop every subtitle after that point. Returns None (play with the URL as
    before) for non-VTT tracks or on any failure. Files older than a day are
    pruned here, so an mpv that is still running keeps its copy.
    """
    subs = prioritize_subtitles(stream.subtitles, stream.preferred_subtitle_language)
    if not subs:
        return None
    url = subs[0].url
    if not url.lower().startswith(("http://", "https://")) \
            or not url.lower().split("?")[0].endswith(".vtt"):
        return None
    headers = {"User-Agent": next((v for k, v in stream.headers.items()
                                   if k.lower() == "user-agent"), _DEFAULT_UA)}
    referer = next((v for k, v in stream.headers.items() if k.lower() == "referer"), None)
    if referer:
        headers["Referer"] = referer
    try:
        d = _subtitle_dir()
        now = time.time()
        for old in d.glob("*.vtt"):
            with contextlib.suppress(OSError):
                if now - old.stat().st_mtime > _SUBTITLE_KEEP_S:
                    old.unlink()
        text = _fetch_subtitle(url, headers).decode("utf-8-sig", errors="replace")
        if not text.lstrip().startswith("WEBVTT"):
            return None
        path = d / f"{uuid.uuid4().hex}.vtt"
        path.write_text(repair_webvtt(text), encoding="utf-8")
        return str(path)
    except Exception as exc:  # network, disk, decode: fall back to the URL
        log.debug("subtitle prefetch failed (%s); mpv will stream it", type(exc).__name__)
        return None


def check_media_url(url: str) -> str:
    """The URL to hand to a player, or ``PlayerError``.

    Only ``http(s)`` and a local file that exists are playable here. Everything
    else is refused rather than passed on: a URL is untrusted text from a
    provider, and as a bare argv item ``-o=...`` is an option while
    ``edl://``, ``ytdl://`` or ``file:///`` makes the player read something
    nobody chose. The local proxy's ``http://127.0.0.1:port/...`` URLs are
    ordinary http.
    """
    if not isinstance(url, str) or not url.strip():
        raise PlayerError("the stream has no URL to play")
    if any(c in url for c in "\r\n\x00"):
        raise PlayerError("the stream URL contains control characters; refusing to play it")
    parts = urlsplit(url)
    if parts.scheme.lower() in ("http", "https") and parts.netloc:
        return url
    # A Windows path ("C:\\x.mp4") parses with scheme "c", so test the path
    # itself rather than reasoning about the scheme.
    if os.path.exists(url):
        return url
    raise PlayerError(
        f"refusing to play {url[:80]!r}: not an http(s) URL or an existing local file"
    )


def _is_fetchable(url: str) -> bool:
    """An http(s) URL or an existing local file -- for the secondary inputs
    (audio / subtitle tracks), which are skipped rather than fatal."""
    try:
        check_media_url(url)
    except PlayerError:
        return False
    return True


def _spawn_blocking(args: list[str]) -> subprocess.Popen:
    # Detach stdio so the console build can never block on a shared terminal.
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _reap_orphan(fut: asyncio.Future) -> None:
    if not fut.cancelled() and fut.exception() is None:
        _kill(fut.result())


async def _spawn(args: list[str]) -> subprocess.Popen:
    """Start mpv without blocking the loop, and without losing it if cancelled.

    ``to_thread`` abandons its result when the awaiting task is cancelled, so a
    ``Popen`` that completes a moment later is a running mpv no one holds. The
    shielded future keeps going and the callback kills what it produced.
    """
    loop = asyncio.get_running_loop()
    fut = loop.run_in_executor(None, _spawn_blocking, args)
    try:
        return await asyncio.shield(fut)
    except asyncio.CancelledError:
        fut.add_done_callback(_reap_orphan)
        raise
    except OSError as exc:
        raise PlayerError(f"could not start mpv: {exc}") from exc


class MpvPlayer:
    name = "mpv"

    def __init__(self, binary: str = "mpv", extra_args: list[str] | None = None) -> None:
        self._binary = binary
        self._extra_args = extra_args or []

    def available(self) -> bool:
        return resolve_binary(self._binary) is not None

    def _build_args(self, binary: str, stream: Stream, title: str,
                    start_s: int, ipc_path: str,
                    subtitle_path: str | None = None) -> list[str]:
        url = check_media_url(stream.url)
        args = [
            binary,
            f"--input-ipc-server={ipc_path}",
            f"--force-media-title={title}",
            "--no-terminal",
            "--keep-open=no",
            "--idle=no",
            # mpv hands any URL it opens to yt-dlp first. Our streams are
            # already resolved, so that only cost time: a plain 404 took 6-18 s
            # to be reported (a youtube-dl probe, then the real failure) against
            # 0 s without it. `player.args` comes later and can turn it back on.
            "--ytdl=no",
            # When a master playlist reaches mpv whole (one that carries its
            # own subtitle renditions is not pinned to a variant), take the
            # top variant instead of the bandwidth guess -- the quality setting
            # already chose the source; mpv's own pick only ever went lower.
            "--hls-bitrate=max",
            "--user-agent=" + (stream.headers.get("User-Agent") or _DEFAULT_UA),
            *_BUFFER_ARGS,
        ]
        referer = stream.headers.get("Referer") or stream.headers.get("referer")
        if referer:
            args.append(f"--referrer={referer}")
        if start_s > 0:
            args.append(f"--start=+{start_s}")
        if stream.audio_url:
            if _is_fetchable(stream.audio_url):
                # The resolver split a multi-dub master into variant + audio
                # track; --referrer/--user-agent are global, so this input gets
                # them too.
                args.append(f"--audio-file={stream.audio_url}")
                # An external audio file is seeked on its own demuxer, exactly
                # to the target, while the video restarts at the keyframe
                # before it; mpv then mutes until the video catches up. On
                # AniZone that turned every `seek -5` into 0.4-4 s of silent
                # video (mean 1.9 s). Precise seeks decode the video up to the
                # target as well, and the gap went to zero. Muxed streams keep
                # mpv's faster keyframe seeks; `player.args` still overrides.
                args.append("--hr-seek=yes")
            else:
                log.warning("skipping audio track with unsupported URL %r",
                            stream.audio_url[:80])
        language = player_language_tags(stream.preferred_subtitle_language)
        if language:
            args.append(f"--slang={language}")
        # Any non-Referer/UA headers still go through the generic field -- one
        # option per header. The single `--http-header-fields=a: b,c: d` form
        # splits on commas, so a value containing one (a cookie, an Accept
        # list) became two broken headers.
        for name, value in stream.headers.items():
            if name.lower() in ("referer", "user-agent"):
                continue
            if (not name.strip() or ":" in name
                    or any(c in f"{name}{value}" for c in "\r\n\x00")):
                log.warning("dropping malformed HTTP header %r", name[:40])
                continue
            args.append(f"--http-header-fields-append={name}: {value}")
        subtitles = prioritize_subtitles(
            stream.subtitles, stream.preferred_subtitle_language
        )
        if subtitles:
            sub = subtitle_path or subtitles[0].url
            if _is_fetchable(sub):
                # One explicitly selected external track makes app metadata
                # decisive; mpv cannot infer the provider's language label from
                # the URL itself.
                args.append(f"--sub-file={sub}")
            else:
                log.warning("skipping subtitle track with unsupported URL %r", sub[:80])
        args += self._extra_args
        # "--" ends option parsing: whatever the URL looks like, it is a file.
        args += ["--", url]
        return args

    async def play(
        self, stream: Stream, *, title: str, start_s: int = 0
    ) -> MpvPlaybackHandle:
        binary = resolve_binary(self._binary)
        if binary is None:
            raise PlayerUnavailable(f"{self._binary} not found on PATH")

        path = _ipc_path()
        check_media_url(stream.url)  # fail before spending time on subtitles
        local_sub = await _localize_subtitle_bounded(stream)
        args = self._build_args(binary, stream, title, start_s, path,
                                subtitle_path=local_sub)

        proc = await _spawn(args)
        ipc = _make_ipc(path)
        try:
            await ipc.connect(10.0, proc)
            return MpvPlaybackHandle(proc, ipc)
        except BaseException:
            # Not just PlayerError: a cancelled play() (the user pressed Back,
            # the app is quitting) raises CancelledError here, and that used to
            # skip the cleanup and leave a visible mpv window nobody could
            # reach. Whatever went wrong, the process we started is ours to end.
            _kill(proc)
            ipc.close()
            raise
