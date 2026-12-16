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
import re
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


async def _wait_proc(proc: subprocess.Popen, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while proc.poll() is None:
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(0.05)
    return True


# Keys that ask a held window for another episode. They are mpv's own
# playlist keys, which did nothing when every episode was a one-file playlist.
_SESSION_KEYS = ((">", "next"), ("ENTER", "next"), ("<", "prev"))
_CLIENT = "anime-sh"


class _Session:
    """One mpv kept open (``--idle``) that plays file after file in a window.

    Only one handle reads its event queue at a time (``busy``); the IPC stream
    is shared, so each handle picks out its own playlist entry.
    """

    def __init__(self, proc: subprocess.Popen, ipc: _AsyncIpc | _ThreadedPipeIpc) -> None:
        self.proc = proc
        self.ipc = ipc
        self.queue = ipc.queue
        self.busy = False
        self.dead = False
        self.paused = False
        self._last_id = 1000

    def alive(self) -> bool:
        return not self.dead and self.proc.poll() is None

    def request_id(self) -> int:
        self._last_id += 1
        return self._last_id

    def send(self, command, request_id: int | None = None) -> None:
        msg: dict = {"command": command}
        if request_id is not None:
            msg["request_id"] = request_id
        self.ipc.send(msg)

    async def ask(self, command, timeout: float) -> dict | None:
        """Send ``command`` and return its reply, dropping anything else that
        arrives. Only for when no handle is reading the queue."""
        rid = self.request_id()
        self.send(command, rid)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                msg = await asyncio.wait_for(self.queue.get(), remaining)
            except (asyncio.TimeoutError, TimeoutError):
                return None
            if msg is None:
                self.queue.put_nowait(None)
                self.dead = True
                return None
            if msg.get("request_id") == rid:
                return msg

    def kill(self) -> None:
        self.dead = True
        _kill(self.proc)
        self.ipc.close()

    async def close(self) -> None:
        """Quit mpv; terminate it after a short grace, then kill it."""
        try:
            if self.proc.poll() is None:
                self.send(["quit"])
                if not await _wait_proc(self.proc, _QUIT_GRACE_S):
                    with contextlib.suppress(OSError):
                        self.proc.terminate()
                    await _wait_proc(self.proc, _TERMINATE_GRACE_S)
        finally:
            self.kill()


_ANY_ENTRY = -1  # the load reply named no playlist entry: accept any


class _FileState:
    """How far one file in a held window has got."""

    __slots__ = ("position", "duration", "started", "progressed")

    def __init__(self) -> None:
        self.position = 0
        self.duration = 0
        self.started = False  # mpv began this file (start-file)
        self.progressed = False  # a frame past 0 s was shown


class MpvPlaybackHandle:
    def __init__(
        self, proc: subprocess.Popen, transport: _AsyncIpc | _ThreadedPipeIpc, *,
        session: _Session | None = None, load_id: int | None = None,
        subtitle: "asyncio.Future | None" = None,
    ) -> None:
        self._proc = proc
        self._t = transport
        self._queue = transport.queue
        self._stopping = False
        # Held-window mode: this handle is one file in a longer-lived mpv.
        self._session = session
        self._load_id = load_id
        self._entry: int | None = None
        self._ended = False
        self._subtitle = subtitle
        self._sub_sender: asyncio.Task | None = None
        self._state = _FileState()

    def _send(self, *command) -> None:
        # Never blocks and never raises: a command to an mpv that is already
        # gone is simply dropped.
        self._t.send({"command": list(command)})

    def events(self) -> AsyncIterator[MpvEvent]:
        if self._session is not None:
            return self._session_events()
        return self._process_events()

    async def _session_events(self) -> AsyncIterator[MpvEvent]:
        """Events of this file in a held window.

        Everything before mpv acknowledges this load belongs to an earlier
        episode, as does any event of another playlist entry; both are skipped.
        The session observes time-pos/duration/pause once, when it opens.
        """
        s = self._session
        assert s is not None
        st = self._state  # on the handle, so a second events() call picks up

        def mine(msg: dict) -> bool:
            return self._entry == _ANY_ENTRY or msg.get("playlist_entry_id") == self._entry

        while True:
            msg = await self._queue.get()
            if msg is None:  # mpv is gone (closed window, crash)
                self._queue.put_nowait(None)
                s.dead = True
                self._ended = True
                if self._stopping:
                    reason, error = "stop", None
                elif st.progressed:
                    reason, error = "disconnect", None
                else:
                    reason, error = "error", "mpv closed before playback started"
                yield MpvEvent(st.position, st.duration, s.paused, eof=True, reason=reason,
                              error=error)
                return
            event = msg.get("event")
            if event == "property-change" and msg.get("name") == "pause":
                s.paused = bool(msg.get("data"))
            if self._entry is None:
                if self._load_id is None or msg.get("request_id") != self._load_id:
                    continue
                if msg.get("error") != "success":
                    self._ended = True
                    error = f"mpv refused the stream ({msg.get('error')})"
                    log.info("mpv: %s", error)
                    yield MpvEvent(0, 0, s.paused, eof=True, reason="error", error=error)
                    return
                data = msg.get("data") or {}
                self._entry = data.get("playlist_entry_id", _ANY_ENTRY) \
                    if isinstance(data, dict) else _ANY_ENTRY
                continue
            if event == "start-file":
                st.started = st.started or mine(msg)
                continue
            if event == "end-file":
                if not mine(msg):
                    continue
                self._ended = True
                reason = msg.get("reason", "eof")
                if reason == "quit":  # the window is closing: never load into it again
                    s.dead = True
                error = None
                if reason == "error":
                    error = str(msg.get("file_error") or "unknown error")
                    log.info("mpv could not play the stream: %s", error)
                yield MpvEvent(st.position, st.duration, s.paused, eof=True, reason=reason,
                               error=error)
                return
            if event == "shutdown":
                self._ended = True
                s.dead = True
                yield MpvEvent(st.position, st.duration, s.paused, eof=True, reason="quit")
                return
            if not st.started:
                continue
            if event == "client-message":
                # A request, not an ending: the caller decides whether there is
                # an episode to go to, then stops this one. Ignored until the
                # episode shows a frame, so a key pressed while it loads
                # cannot pass for a stream that never started.
                args = msg.get("args") or []
                if st.progressed and len(args) >= 2 and args[0] == _CLIENT \
                        and args[1] in ("next", "prev"):
                    yield MpvEvent(st.position, st.duration, s.paused, eof=False,
                                   reason=args[1])
            elif event == "file-loaded":
                if self._subtitle is not None and self._sub_sender is None:
                    self._sub_sender = asyncio.ensure_future(self._add_subtitle())
            elif event == "property-change":
                name, value = msg.get("name"), msg.get("data")
                if name == "time-pos" and value is not None:
                    second = int(value)
                    if second == st.position and st.progressed:
                        continue
                    st.position = second
                    if st.position > 0 and not st.progressed:
                        st.progressed = True
                        self._send("show-text", "", 1)  # clear "Loading episode …"
                    yield MpvEvent(st.position, st.duration, s.paused, eof=False)
                elif name == "duration" and value is not None:
                    st.duration = int(value)

    async def _add_subtitle(self) -> None:
        """Attach the subtitle once the file is open, so fetching it never
        holds back the first frame (mpv opened a ``--sub-file`` URL before it
        showed any video)."""
        try:
            track = await self._subtitle
        except Exception as e:  # noqa: BLE001 -- no subtitle beats no episode
            log.debug("subtitle unavailable: %s", e)
            return
        if track is None or self._ended or self._stopping:
            return
        path, title, lang = track
        self._send("sub-add", path, "select", title, *([lang] if lang else []))

    async def _process_events(self) -> AsyncIterator[MpvEvent]:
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
        return await _wait_proc(self._proc, timeout)

    async def _await_end(self, timeout: float) -> bool:
        """Read the shared queue until this file's ``end-file``; False if mpv
        did not get there in ``timeout`` (or went away)."""
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            try:
                msg = await asyncio.wait_for(self._queue.get(), remaining)
            except (asyncio.TimeoutError, TimeoutError):
                return False
            if msg is None:
                self._queue.put_nowait(None)
                return False
            if self._entry is None and msg.get("request_id") == self._load_id:
                if msg.get("error") != "success":
                    return True  # it never loaded, so there is nothing to stop
                data = msg.get("data") or {}
                self._entry = data.get("playlist_entry_id", _ANY_ENTRY) \
                    if isinstance(data, dict) else _ANY_ENTRY
                continue
            if msg.get("event") == "end-file" and (
                self._entry in (None, _ANY_ENTRY)
                or msg.get("playlist_entry_id") == self._entry
            ):
                return True

    async def _stop_file(self) -> None:
        """Held window: end this file but keep the window for the next one.
        An mpv that will not stop in time is killed; the next play opens a new
        window."""
        s = self._session
        assert s is not None
        for task in (self._subtitle, self._sub_sender):
            if task is not None and not task.done():
                task.cancel()
        try:
            if not self._ended and s.alive():
                self._send("stop")
                if await self._await_end(_QUIT_GRACE_S + _TERMINATE_GRACE_S):
                    self._ended = True
                else:
                    s.kill()
        except BaseException:
            s.kill()
            raise
        finally:
            s.busy = False

    async def stop(self) -> None:
        """Close mpv, within a few seconds, whatever state it is in.

        ``quit`` is only a courtesy: mpv blocked on a stalled host may never act
        on it, so after a short grace the process is terminated and then killed.
        Safe to call twice, and it does not leave mpv behind when cancelled.
        """
        self._stopping = True
        if self._session is not None:
            await self._stop_file()
            return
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


def _localize_subtitle(stream: Stream, *, any_format: bool = False) -> str | None:
    """Download the chosen WebVTT track, repair it, and return a local path.

    mpv streamed the provider's file as-is, and a blank line inside one cue made
    it drop every subtitle after that point. Returns None (play with the URL as
    before) for non-VTT tracks or on any failure. Files older than a day are
    pruned here, so an mpv that is still running keeps its copy.

    ``any_format`` also keeps other text formats (ASS, SRT), byte for byte: a
    local file opens instantly, a remote one stalls mpv while it downloads.
    """
    subs = prioritize_subtitles(stream.subtitles, stream.preferred_subtitle_language)
    if not subs:
        return None
    url = subs[0].url
    url_path = url.lower().split("?")[0]
    is_vtt = url_path.endswith(".vtt")
    if not url.lower().startswith(("http://", "https://")) or not (is_vtt or any_format):
        return None
    headers = {"User-Agent": next((v for k, v in stream.headers.items()
                                   if k.lower() == "user-agent"), _DEFAULT_UA)}
    referer = next((v for k, v in stream.headers.items() if k.lower() == "referer"), None)
    if referer:
        headers["Referer"] = referer
    try:
        d = _subtitle_dir()
        now = time.time()
        for old in d.glob("*.*"):
            with contextlib.suppress(OSError):
                if now - old.stat().st_mtime > _SUBTITLE_KEEP_S:
                    old.unlink()
        raw = _fetch_subtitle(url, headers)
        text = raw.decode("utf-8-sig", errors="replace")
        if not text.lstrip().startswith("WEBVTT"):
            if is_vtt or not any_format or not text.strip():
                return None
            ext = os.path.splitext(url_path)[1]
            if not re.fullmatch(r"\.[a-z0-9]{1,5}", ext):
                ext = ".srt"
            path = d / f"{uuid.uuid4().hex}{ext}"
            path.write_bytes(raw)
            return str(path)
        path = d / f"{uuid.uuid4().hex}.vtt"
        path.write_text(repair_webvtt(text), encoding="utf-8")
        return str(path)
    except Exception as exc:  # network, disk, decode: fall back to the URL
        log.debug("subtitle prefetch failed (%s); mpv will stream it", type(exc).__name__)
        return None


async def _session_subtitle(stream: Stream) -> tuple[str, str, str] | None:
    """The track a held window adds after the file opens: ``(path or URL,
    title, language)``, or None when there is none to add."""
    subs = prioritize_subtitles(stream.subtitles, stream.preferred_subtitle_language)
    if not subs:
        return None
    chosen = subs[0]
    local = None
    try:
        local = await asyncio.wait_for(
            asyncio.to_thread(_localize_subtitle, stream, any_format=True),
            _SUBTITLE_FETCH_DEADLINE_S + 1,
        )
    except (asyncio.TimeoutError, TimeoutError):
        log.debug("subtitle prefetch ran past its budget; mpv will stream it")
    path = local or chosen.url
    if not _is_fetchable(path):
        log.warning("skipping subtitle track with unsupported URL %r", path[:80])
        return None
    lang = player_language_tags(chosen.lang).split(",")[0]
    return path, chosen.label or chosen.lang or "Subtitles", lang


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


# `loadfile` with per-file options as its fourth argument (and the replies
# that name the playlist entry) arrived in mpv 0.38. Older builds keep the
# one-window-per-episode launch.
_SESSION_MIN_VERSION = (0, 38)

# The per-episode flags of `_build_args` and the loadfile option each becomes
# in a held window; the rest of that argument list is global and was set when
# the window opened. The subtitle is added after the file opens instead.
_PER_FILE_OPTIONS = {
    "--force-media-title": "force-media-title",
    "--user-agent": "user-agent",
    "--referrer": "referrer",
    "--start": "start",
    "--audio-file": "audio-files-append",
    "--hr-seek": "hr-seek",
    "--slang": "slang",
}

# How long "Loading episode …" stays up; the first frame clears it sooner.
_MESSAGE_MS = 60_000


def _parse_version(text) -> tuple[int, int] | None:
    m = re.search(r"(\d+)\.(\d+)", str(text or ""))
    return (int(m[1]), int(m[2])) if m else None


def _escape_list_item(value: str) -> str:
    return value.replace("\\", "\\\\").replace(",", "\\,")


class MpvPlayer:
    name = "mpv"

    def __init__(self, binary: str = "mpv", extra_args: list[str] | None = None) -> None:
        self._binary = binary
        self._extra_args = extra_args or []
        self._holds = 0
        self._session: _Session | None = None
        self._session_ok = True  # False once this mpv proved too old for it

    @contextlib.asynccontextmanager
    async def hold(self):
        """Keep one window open for every ``play`` inside the block."""
        self._holds += 1
        try:
            yield
        finally:
            self._holds -= 1
            if self._holds == 0 and self._session is not None:
                session, self._session = self._session, None
                try:
                    await session.close()
                except BaseException:
                    session.kill()
                    raise

    async def show_message(self, text: str) -> None:
        s = self._session
        if s is not None and s.alive():
            s.send(["show-text", text, _MESSAGE_MS])

    def _session_args(self, binary: str, ipc_path: str) -> list[str]:
        return [
            binary,
            f"--input-ipc-server={ipc_path}",
            "--no-terminal",
            # Stay open between episodes, with the window up.
            "--idle=yes",
            "--force-window=yes",
            "--keep-open=no",
            # What a new episode must not inherit, back to mpv.conf's values:
            # a pause (it would wait, paused at 0 s, and pass for a stream that
            # never started); loops, which would keep it from ever ending (or
            # replay the last episode's A-B timestamps in this one); and delays
            # tuned to the previous source's timing. Volume and speed carry
            # on, as in any mpv playlist.
            "--reset-on-next-file-append=pause",
            "--reset-on-next-file-append=loop-file",
            "--reset-on-next-file-append=loop-playlist",
            "--reset-on-next-file-append=ab-loop-a",
            "--reset-on-next-file-append=ab-loop-b",
            "--reset-on-next-file-append=sub-delay",
            "--reset-on-next-file-append=audio-delay",
            "--ytdl=no",  # see _build_args
            "--hls-bitrate=max",
            "--user-agent=" + _DEFAULT_UA,
            *_BUFFER_ARGS,
            *self._extra_args,
        ]

    def _file_options(self, binary: str, stream: Stream, title: str,
                      start_s: int) -> dict[str, str]:
        """``_build_args``'s per-episode flags as loadfile options, so the
        held window plays a stream exactly as a fresh mpv would."""
        args = self._build_args(binary, stream, title, start_s, "-")
        # [binary, *own flags, *player.args, "--", url]
        end = len(args) - 1 - args[::-1].index("--") if "--" in args else len(args)
        own = args[1:end]
        extra = self._extra_args
        if extra and own[-len(extra):] == extra:
            own = own[:-len(extra)]
        overridden = {a.split("=", 1)[0] for a in self._extra_args if a.startswith("--")}
        options: dict[str, str] = {}
        headers = [a.split("=", 1)[1] for a in self._extra_args
                   if a.startswith("--http-header-fields-append=")]
        for arg in own:
            flag, _, value = arg.partition("=")
            if flag == "--http-header-fields-append":
                headers.append(value)
            elif flag in _PER_FILE_OPTIONS and flag not in overridden:
                options[_PER_FILE_OPTIONS[flag]] = value
        if headers:
            # One list option per file (an -append key would keep only the
            # last header), so commas inside a value are escaped.
            options["http-header-fields"] = ",".join(_escape_list_item(h) for h in headers)
        return options

    async def _held_session(self, binary: str) -> _Session | None:
        """The window to load into, opened on first use; None when this mpv
        cannot hold one, or the open one is busy with another handle."""
        s = self._session
        if s is not None and s.alive():
            return None if s.busy else s
        if s is not None:
            s.kill()
            self._session = None
        path = _ipc_path()
        proc = await _spawn(self._session_args(binary, path))
        ipc = _make_ipc(path)
        try:
            await ipc.connect(10.0, proc)
        except BaseException:
            _kill(proc)
            ipc.close()
            raise
        s = _Session(proc, ipc)
        try:
            reply = await s.ask(["get_property", "mpv-version"], 3.0)
            version = _parse_version((reply or {}).get("data"))
            if reply is None or (version is not None and version < _SESSION_MIN_VERSION):
                log.info("mpv %s can't keep one window across episodes; opening one per episode",
                         (reply or {}).get("data"))
                self._session_ok = False
                await s.close()
                return None
            for key, action in _SESSION_KEYS:
                s.send(["keybind", key, f"script-message {_CLIENT} {action}"])
            for i, prop in enumerate(("time-pos", "duration", "pause"), start=1):
                s.send(["observe_property", i, prop])
        except BaseException:
            s.kill()
            raise
        self._session = s
        return s

    def _load(self, session: _Session, binary: str, stream: Stream, title: str,
              start_s: int) -> MpvPlaybackHandle:
        url = check_media_url(stream.url)
        options = self._file_options(binary, stream, title, start_s)
        subtitle = (asyncio.ensure_future(_session_subtitle(stream))
                    if stream.subtitles else None)
        rid = session.request_id()
        handle = MpvPlaybackHandle(session.proc, session.ipc, session=session,
                                   load_id=rid, subtitle=subtitle)
        session.busy = True
        session.send({"name": "loadfile", "url": url, "flags": "replace",
                      "options": options}, rid)
        return handle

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

        if self._holds and self._session_ok:
            session = await self._held_session(binary)
            if session is not None:
                return self._load(session, binary, stream, title, start_s)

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
