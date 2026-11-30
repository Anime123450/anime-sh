"""mpv IPC transport, handle lifecycle and cancellation -- against a fake mpv.

The fake speaks mpv's JSON-lines protocol over a real named pipe (Windows) or
Unix socket, in this process, so the transport code under test is the real one.
A sleeping Python child stands in for the mpv *process*.

What these protect (all measured against real mpv 0.40 on Windows 11):
- a write from the event loop must not wait for a pending read -- on one
  synchronous pipe handle it did, and ``stop()`` froze the loop for 87-95 s;
- ``stop()`` must end a mpv that ignores ``quit``;
- cancelling ``play()`` after the process exists must not leave it running.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time

import pytest

import anime_sh.infra.players.mpv as mpv_mod
from anime_sh.domain.errors import PlayerError
from anime_sh.domain.models import Stream, StreamKind
from anime_sh.infra.players.mpv import (
    MpvPlaybackHandle,
    MpvPlayer,
    _AsyncIpc,
    _ipc_path,
    _LineParser,
    _ThreadedPipeIpc,
)

pytestmark = pytest.mark.asyncio


class FakeMpv(asyncio.Protocol):
    """One client connection as seen by the (fake) mpv."""

    def __init__(self) -> None:
        self.transport = None
        self.received: list[dict] = []
        self._buf = b""

    def connection_made(self, transport) -> None:
        self.transport = transport

    def data_received(self, data: bytes) -> None:
        self._buf += data
        *lines, self._buf = self._buf.split(b"\n")
        self.received.extend(json.loads(x) for x in lines if x.strip())

    def say(self, obj: dict) -> None:
        self.transport.write((json.dumps(obj) + "\n").encode())

    def hang_up(self) -> None:
        self.transport.close()

    def commands(self) -> list[str]:
        return [m["command"][0] for m in self.received if "command" in m]


async def _serve(path: str):
    """Listen on ``path``; returns (clients, close)."""
    loop = asyncio.get_running_loop()
    clients: list[FakeMpv] = []

    def factory() -> FakeMpv:
        c = FakeMpv()
        clients.append(c)
        return c

    if sys.platform == "win32":
        servers = await loop.start_serving_pipe(factory, path)  # type: ignore[attr-defined]
    else:
        servers = [await loop.create_unix_server(factory, path)]

    def close() -> None:
        for s in servers:
            s.close()
        for c in clients:  # accepted connections are not the listener's to close
            if c.transport is not None and not c.transport.is_closing():
                c.transport.abort()

    return clients, close


async def _until(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition not met in time"
        await asyncio.sleep(0.01)


@pytest.fixture
def sleeper():
    """A process that ignores everything we send it, like an mpv stuck on a dead host."""
    procs: list[subprocess.Popen] = []

    def make() -> subprocess.Popen:
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        procs.append(p)
        return p

    yield make
    for p in procs:
        if p.poll() is None:
            p.kill()
        p.wait()


async def _handle(path, sleeper, ipc_cls=_AsyncIpc):
    clients, close = await _serve(path)
    ipc = ipc_cls(path)
    proc = sleeper()
    await ipc.connect(5.0, proc)
    await _until(lambda: clients and clients[0].transport is not None)
    return MpvPlaybackHandle(proc, ipc), clients[0], close


# -- parsing -------------------------------------------------------------- #

async def test_parser_reassembles_split_lines_and_skips_garbage():
    """mpv's lines arrive in arbitrary chunks; one corrupt line must not end the stream."""
    p = _LineParser()
    assert p.feed(b'{"event":"a"}\n{"ev') == [{"event": "a"}]
    assert p.feed(b'ent":"b"}\nnot json\n\n[1,2]\n{"event":"c"}\n') == [
        {"event": "b"}, {"event": "c"},
    ]


# -- transport ------------------------------------------------------------ #

async def test_a_send_does_not_wait_for_the_pending_read(sleeper):
    """The B-01 regression: the server is silent (reader parked), and commands
    written from the loop must still go out at once and never block the loop."""
    path = _ipc_path()
    handle, server, close = await _handle(path, sleeper)
    try:
        lag = 0.0

        async def ticker():
            nonlocal lag
            last = time.monotonic()
            while True:
                await asyncio.sleep(0.02)
                now = time.monotonic()
                lag = max(lag, now - last - 0.02)
                last = now

        t = asyncio.create_task(ticker())
        started = time.monotonic()
        await handle.seek(5)
        assert time.monotonic() - started < 0.5
        await _until(lambda: "seek" in server.commands())
        assert lag < 0.5, f"event loop stalled for {lag:.2f}s"
        t.cancel()
    finally:
        await handle.stop()
        close()


async def test_events_follow_mpv_and_carry_its_error_text(sleeper):
    """B-13: mpv's end-file ``file_error`` reaches the caller instead of being dropped."""
    path = _ipc_path()
    handle, server, close = await _handle(path, sleeper)
    try:
        events = handle.events()
        server.say({"event": "property-change", "name": "duration", "data": 1440.5})
        server.say({"event": "property-change", "name": "time-pos", "data": 12.7})
        first = await asyncio.wait_for(events.__anext__(), 3)
        assert (first.position_s, first.duration_s, first.eof) == (12, 1440, False)
        assert {"observe_property"} <= set(server.commands())

        server.say({"event": "end-file", "reason": "error", "file_error": "loading failed"})
        last = await asyncio.wait_for(events.__anext__(), 3)
        assert last.eof and last.reason == "error" and last.error == "loading failed"
    finally:
        await handle.stop()
        close()


async def test_only_a_new_whole_second_wakes_the_playback_loop(sleeper):
    """mpv reports time-pos on every frame, 24 a second measured on a real
    stream, and each one woke the tracking loop. Everything downstream works in
    whole seconds, so 23 of those 24 changed nothing."""
    path = _ipc_path()
    handle, server, close = await _handle(path, sleeper)
    try:
        events = handle.events()
        for t in (10.0, 10.04, 10.5, 10.96, 11.0, 11.4, 6.2, 6.9):
            server.say({"event": "property-change", "name": "time-pos", "data": t})
        server.say({"event": "end-file", "reason": "quit"})
        seen = []
        while True:
            ev = await asyncio.wait_for(events.__anext__(), 3)
            seen.append(ev.position_s)
            if ev.eof:
                break
        # 6 is a seek back: a new whole second, reported at once.
        assert seen == [10, 11, 6, 6]
    finally:
        await handle.stop()
        close()


async def test_a_clean_end_of_file_has_no_error(sleeper):
    path = _ipc_path()
    handle, server, close = await _handle(path, sleeper)
    try:
        events = handle.events()
        server.say({"event": "end-file", "reason": "eof"})
        ev = await asyncio.wait_for(events.__anext__(), 3)
        assert ev.eof and ev.reason == "eof" and ev.error is None
    finally:
        await handle.stop()
        close()


async def test_disconnect_before_any_progress_reads_as_an_error(sleeper):
    """B-13: mpv vanishing without ever showing a frame is a failed stream, not a normal close."""
    path = _ipc_path()
    handle, server, close = await _handle(path, sleeper)
    try:
        events = handle.events()
        server.hang_up()
        ev = await asyncio.wait_for(events.__anext__(), 3)
        assert ev.eof and ev.reason == "error"
        assert "before playback started" in (ev.error or "")
    finally:
        await handle.stop()
        close()


async def test_disconnect_after_progress_is_a_plain_disconnect(sleeper):
    path = _ipc_path()
    handle, server, close = await _handle(path, sleeper)
    try:
        events = handle.events()
        server.say({"event": "property-change", "name": "time-pos", "data": 3.0})
        await asyncio.wait_for(events.__anext__(), 3)
        server.hang_up()
        ev = await asyncio.wait_for(events.__anext__(), 3)
        assert ev.eof and ev.reason == "disconnect" and ev.error is None
    finally:
        await handle.stop()
        close()


async def test_stop_ends_an_mpv_that_ignores_quit_within_seconds(sleeper):
    """B-01: against a stalled host mpv never acts on ``quit``. stop() used to
    block ~95 s there; it must take the process away itself."""
    path = _ipc_path()
    handle, server, close = await _handle(path, sleeper)
    try:
        started = time.monotonic()
        await handle.stop()
        elapsed = time.monotonic() - started
        assert handle._proc.poll() is not None, "mpv survived stop()"
        assert elapsed < 4.0, f"stop() took {elapsed:.1f}s"
        await _until(lambda: "quit" in server.commands())  # the polite ask went first
        await handle.stop()  # and a second call is harmless
    finally:
        close()


@pytest.mark.skipif(sys.platform != "win32", reason="the fallback exists for Windows loops")
async def test_the_threaded_fallback_never_blocks_the_loop_and_stop_still_ends_mpv(sleeper):
    """The B-01 guarantees that survive on the synchronous-handle fallback (used
    only when the loop has no overlapped pipes): the loop never waits on the
    pipe, and stop() takes the process away instead of waiting for it.

    What it cannot do is deliver a write while its reader is parked in read() --
    Windows serialises synchronous I/O per handle -- so a ``seek`` goes out when
    mpv next speaks. That is why the overlapped transport is the default.
    """
    path = _ipc_path()
    handle, server, close = await _handle(path, sleeper, ipc_cls=_ThreadedPipeIpc)
    try:
        events = handle.events()
        server.say({"event": "property-change", "name": "time-pos", "data": 4.0})
        ev = await asyncio.wait_for(events.__anext__(), 3)
        assert ev.position_s == 4
        started = time.monotonic()
        await handle.seek(9)
        assert time.monotonic() - started < 0.5, "a send blocked the event loop"
        started = time.monotonic()
        await handle.stop()
        assert time.monotonic() - started < 4.0
        assert handle._proc.poll() is not None
    finally:
        close()


# -- connect -------------------------------------------------------------- #

async def test_connect_fails_fast_when_mpv_already_exited():
    proc = await asyncio.to_thread(subprocess.Popen, [sys.executable, "-c", "raise SystemExit(2)"])
    await asyncio.to_thread(proc.wait)
    with pytest.raises(PlayerError, match="before IPC was ready.*could not play"):
        await _AsyncIpc(_ipc_path()).connect(5.0, proc)


async def test_connect_can_be_cancelled_promptly(sleeper):
    """B-02: connect used to sit in a worker thread for up to 10 s, deaf to cancellation."""
    task = asyncio.create_task(_AsyncIpc(_ipc_path()).connect(10.0, sleeper()))
    await asyncio.sleep(0.2)
    started = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - started < 1.0


# -- play(): no orphan on cancel ------------------------------------------- #

def _fake_play_env(monkeypatch, procs, *, spawn_delay=0.0):
    monkeypatch.setattr(mpv_mod, "resolve_binary", lambda b: "mpv")

    def spawn(args):
        time.sleep(spawn_delay)
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        procs.append(p)
        return p

    monkeypatch.setattr(mpv_mod, "_spawn_blocking", spawn)


STREAM = Stream(url="https://cdn.example/ep.m3u8", kind=StreamKind.HLS)


async def test_cancelling_play_while_connecting_kills_mpv(monkeypatch):
    """B-02: CancelledError is a BaseException; the cleanup only caught PlayerError."""
    procs: list[subprocess.Popen] = []
    _fake_play_env(monkeypatch, procs)  # nothing ever listens on the pipe
    try:
        task = asyncio.create_task(MpvPlayer().play(STREAM, title="t"))
        await _until(lambda: procs)
        await asyncio.sleep(0.15)  # now inside connect()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert procs[0].poll() is not None, "mpv still running after play() was cancelled"
    finally:
        for p in procs:
            p.kill()
            p.wait()


async def test_cancelling_play_during_spawn_kills_the_process_that_appears(monkeypatch):
    """B-02: a Popen still running in its worker thread when play() is cancelled
    finishes later with nobody holding it."""
    procs: list[subprocess.Popen] = []
    _fake_play_env(monkeypatch, procs, spawn_delay=0.4)
    try:
        task = asyncio.create_task(MpvPlayer().play(STREAM, title="t"))
        await asyncio.sleep(0.1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await _until(lambda: procs, timeout=3)
        await _until(lambda: procs[0].poll() is not None, timeout=3)
    finally:
        for p in procs:
            p.kill()
            p.wait()


async def test_play_refuses_a_bad_url_before_starting_anything(monkeypatch):
    procs: list[subprocess.Popen] = []
    _fake_play_env(monkeypatch, procs)
    with pytest.raises(PlayerError, match="refusing"):
        await MpvPlayer().play(Stream(url="--script=evil.lua", kind=StreamKind.MP4), title="t")
    assert procs == []
