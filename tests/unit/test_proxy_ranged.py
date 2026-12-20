"""anizone's CDNs: through the proxy, each segment as parallel byte ranges.

Those CDNs give one connection about the video's own bitrate, so mpv -- one
segment at a time, one connection -- waited long for the first frame and
stalled at every dip. The proxy now fetches a segment as a small first range
(whose Content-Range gives the size) and the rest as pieces on a shared pool
of connections, which serves the segment mpv is waiting on first.
"""

from __future__ import annotations

import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin

import httpx
import pytest

from anime_sh.domain.models import Stream, StreamKind
from anime_sh.infra.proxy import deobfuscate
from anime_sh.infra.proxy.deobfuscate import DeobfuscatingProxy
from anime_sh.infra.proxy.ranged import PriorityPool

BODY = os.urandom(700_000)
_RANGE = re.compile(r"bytes=(\d+)-(\d+)")


class _Cdn:
    """A local CDN: one segment, with or without Range support."""

    def __init__(
        self, *, ranges: bool = True, bad_pieces: bool = False, slow_head: str = "",
        slow_from: int = -1, gate: threading.Event | None = None,
        stall_once_at: int = -1, size_unknown: bool = False,
    ) -> None:
        self.ranges_seen: list[str | None] = []
        self.inflight = self.max_inflight = 0
        self.stalled = False
        self.peers: set[int] = set()  # client ports: one per connection
        lock = threading.Lock()
        cdn = self
        base = ""

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                cdn.peers.add(self.client_address[1])
                path = self.path.split("?")[0]
                if path == "/media.m3u8":
                    body = (f"#EXTM3U\n#EXT-X-TARGETDURATION:9\n#EXTINF:9.0,\n"
                            f"{base}/seg0.ts\n#EXT-X-ENDLIST\n").encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                rng = self.headers.get("Range")
                with lock:
                    cdn.ranges_seen.append(rng)
                    cdn.inflight += 1
                    cdn.max_inflight = max(cdn.max_inflight, cdn.inflight)
                try:
                    m = _RANGE.fullmatch(rng or "")
                    slow = path == slow_head and m is not None and m.group(1) == "0"
                    time.sleep(0.6 if slow else 0.15)  # long enough to overlap
                    if not (ranges and m) or (bad_pieces and m.group(1) != "0"):
                        self.send_response(200)
                        self.send_header("Content-Length", str(len(BODY)))
                        self.end_headers()
                        self.wfile.write(BODY)
                        return
                    lo, hi = int(m.group(1)), min(int(m.group(2)), len(BODY) - 1)
                    if gate is not None and slow_from >= 0 and hi >= slow_from:
                        gate.wait(10)  # the tail is held until the test lets it go
                    if lo == stall_once_at and not cdn.stalled:
                        # half the range, then nothing: a stuck connection
                        cdn.stalled = True
                        self.send_response(206)
                        self.send_header("Content-Range", f"bytes {lo}-{hi}/{len(BODY)}")
                        self.send_header("Content-Length", str(hi - lo + 1))
                        self.end_headers()
                        self.wfile.write(BODY[lo:lo + (hi - lo + 1) // 2])
                        self.wfile.flush()
                        time.sleep(8)
                        return
                    self.send_response(206)
                    total = "*" if size_unknown else str(len(BODY))
                    self.send_header("Content-Range", f"bytes {lo}-{hi}/{total}")
                    self.send_header("Content-Length", str(hi - lo + 1))
                    self.end_headers()
                    self.wfile.write(BODY[lo:hi + 1])
                finally:
                    with lock:
                        cdn.inflight -= 1

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.base = base
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def ranged_local(monkeypatch):
    """The local CDN counts as one of the ranged hosts; pieces small enough
    that the test body is several of them."""
    monkeypatch.setattr(deobfuscate, "_RANGED_HOSTS", ("127.0.0.1",))
    monkeypatch.setattr(deobfuscate, "_RANGE_PIECE", 128 * 1024)


@pytest.fixture
def proxy():
    p = DeobfuscatingProxy()
    yield p
    p.stop()


def test_a_segment_comes_in_as_parallel_ranges(ranged_local, proxy):
    cdn = _Cdn()
    try:
        status, body = proxy._fetch_segment(f"{cdn.base}/seg0.ts", None)
    finally:
        cdn.close()
    assert status == 200
    assert body == BODY
    assert cdn.ranges_seen[0] == f"bytes=0-{deobfuscate._RANGE_PIECE - 1}"
    assert all(r is not None for r in cdn.ranges_seen)
    assert len(cdn.ranges_seen) >= 3
    assert cdn.max_inflight >= 2


def test_a_server_that_ignores_ranges_is_read_whole(ranged_local, proxy):
    cdn = _Cdn(ranges=False)
    try:
        status, body = proxy._fetch_segment(f"{cdn.base}/seg0.ts", None)
    finally:
        cdn.close()
    assert (status, body) == (200, BODY)
    assert len(cdn.ranges_seen) == 1


def test_a_range_answered_with_the_whole_file_fails_the_attempt(ranged_local, proxy):
    cdn = _Cdn(bad_pieces=True)
    try:
        with pytest.raises(OSError):
            proxy._fetch_segment(f"{cdn.base}/seg0.ts", None)
    finally:
        cdn.close()


def test_other_hosts_still_fetch_a_segment_whole(proxy):
    cdn = _Cdn()
    try:
        status, body = proxy._fetch_segment(f"{cdn.base}/seg0.ts", None)
    finally:
        cdn.close()
    assert (status, body) == (200, BODY)
    assert cdn.ranges_seen == [None]


def test_anizone_streams_are_routed_through_the_proxy(proxy):
    anizone = Stream(url="https://seiryuu.vid-cdn.xyz/abc/video/1080/playlist.m3u8",
                     kind=StreamKind.HLS)
    suzaku = Stream(url="https://suzaku.xin-cdn.xyz/abc/video/720/playlist.m3u8",
                    kind=StreamKind.HLS)
    other = Stream(url="https://example.com/abc/playlist.m3u8", kind=StreamKind.HLS)
    assert proxy.rewrite(anizone).url.startswith("http://127.0.0.1:")
    assert proxy.rewrite(suzaku).url.startswith("http://127.0.0.1:")
    assert proxy.rewrite(other) is other


def test_mpv_gets_the_exact_segment_through_the_proxy(ranged_local, proxy):
    cdn = _Cdn()
    try:
        stream = proxy.rewrite(Stream(url=f"{cdn.base}/media.m3u8", kind=StreamKind.HLS))
        with httpx.Client(timeout=20) as mpv:
            playlist = mpv.get(stream.url).text
            seg_url = next(ln for ln in playlist.splitlines() if ln and not ln.startswith("#"))
            seg = mpv.get(seg_url)
    finally:
        cdn.close()
    assert seg.status_code == 200
    assert seg.content == BODY
    assert len(cdn.ranges_seen) >= 3
    # mpv's request and the read-ahead's share one fetch: no range twice
    assert len(cdn.ranges_seen) == len(set(cdn.ranges_seen))


def test_mpv_gets_the_first_bytes_before_the_last_piece_is_in(ranged_local, proxy, monkeypatch):
    """The relay sends pieces as they land: the first bytes of a segment reach
    mpv while later pieces are still on their way."""
    slow_last = threading.Event()
    cdn = _Cdn(slow_from=len(BODY) - 50_000, gate=slow_last)
    try:
        stream = proxy.rewrite(Stream(url=f"{cdn.base}/media.m3u8", kind=StreamKind.HLS))
        with httpx.Client(timeout=20) as mpv:
            playlist = mpv.get(stream.url).text
            seg_url = next(ln for ln in playlist.splitlines() if ln and not ln.startswith("#"))
            with mpv.stream("GET", seg_url) as resp:
                assert resp.status_code == 200
                assert int(resp.headers["Content-Length"]) == len(BODY)
                it = resp.iter_bytes()
                first = next(it)
                assert first == BODY[: len(first)]
                assert not slow_last.is_set()  # the last piece is still held back
                slow_last.set()
                rest = first + b"".join(it)
    finally:
        slow_last.set()
        cdn.close()
    assert rest == BODY


def test_the_pool_serves_the_earliest_priority_first():
    pool = PriorityPool(1, "test")
    gate = threading.Event()
    ran: list[int] = []
    try:
        blocker = pool.submit(lambda: (0,), gate.wait, 5)
        later = [pool.submit(lambda p=p: (1, p), ran.append, p) for p in (7, 3, 5)]
        gate.set()
        blocker.result(timeout=5)
        for f in later:
            f.result(timeout=5)
    finally:
        pool.close()
    assert ran == [3, 5, 7]


def test_closing_the_pool_cancels_what_has_not_started():
    pool = PriorityPool(1, "test")
    gate, started = threading.Event(), threading.Event()
    running = pool.submit(lambda: (0,), lambda: (started.set(), gate.wait(5))[1])
    assert started.wait(5)  # the worker holds it before anything else is queued
    queued = pool.submit(lambda: (0,), lambda: "never")
    pool.close()
    gate.set()
    assert running.result(timeout=5) is True
    assert queued.cancelled()
    assert pool.submit(lambda: (0,), lambda: "late").cancelled()


def test_background_work_leaves_the_reserve_for_urgent_work():
    """Read-ahead may not take the last connections: mpv's segment starts at
    once instead of after a piece of read-ahead finishes."""
    pool = PriorityPool(3, "test", reserve=1)
    gate = threading.Event()
    started: list[str] = []
    lock = threading.Lock()

    def job(name: str) -> None:
        with lock:
            started.append(name)
        gate.wait(5)

    try:
        bg = [pool.submit(lambda: (1, i), job, f"bg{i}") for i in range(4)]
        time.sleep(0.3)
        assert sorted(started) == ["bg0", "bg1"]  # 3 workers, 1 kept back
        urgent = pool.submit(lambda: (0,), job, "urgent")
        time.sleep(0.3)
        assert "urgent" in started  # did not wait for the gate
        gate.set()
        for f in [*bg, urgent]:
            f.result(timeout=5)
    finally:
        gate.set()
        pool.close()


def test_a_waiting_segment_that_mpv_asks_for_moves_up():
    """Keys are read when a worker picks, so a read-ahead segment mpv starts
    waiting on goes ahead of read-ahead queued before it."""
    pool = PriorityPool(1, "test")
    gate, started = threading.Event(), threading.Event()
    ran: list[str] = []
    rank = {"a": (1, 1), "b": (1, 2)}
    try:
        blocker = pool.submit(lambda: (0,), lambda: (started.set(), gate.wait(5)))
        assert started.wait(5)
        fa = pool.submit(lambda: rank["a"], ran.append, "a")
        fb = pool.submit(lambda: rank["b"], ran.append, "b")
        rank["b"] = (0, 2)  # mpv now waits on b
        pool.poke()
        gate.set()
        for f in (blocker, fa, fb):
            f.result(timeout=5)
    finally:
        pool.close()
    assert ran == ["b", "a"]


def test_the_segment_started_first_is_served_first(ranged_local, proxy):
    """mpv's segment starts first but its first range is slow; a read-ahead
    segment started after it queues all its pieces first. On one connection,
    mpv's segment still finishes first: its pieces jump the queue."""
    cdn = _Cdn(slow_head="/a.ts")
    proxy._ranged._pool.close()
    proxy._ranged._pool = PriorityPool(1, "test")  # one connection: order shows
    done: dict[str, float] = {}

    def fetch(name: str) -> None:
        status, body = proxy._fetch_segment(f"{cdn.base}/{name}.ts", None)
        assert (status, body) == (200, BODY)
        done[name] = time.monotonic()

    try:
        a = threading.Thread(target=fetch, args=("a",))
        a.start()
        time.sleep(0.05)
        fetch("b")
        a.join(10)
    finally:
        cdn.close()
    assert set(done) == {"a", "b"}
    assert done["a"] < done["b"]


def test_a_stalled_piece_is_finished_on_another_connection(ranged_local, proxy, monkeypatch):
    """One connection stops halfway through its range. Past the piece deadline
    the rest of that range -- only the rest -- is asked for again, and the
    segment arrives whole long before the stalled connection would give up."""
    monkeypatch.setattr(deobfuscate, "_RANGE_PIECE_DEADLINE_S", 1.0)
    proxy._ranged.close()
    proxy._ranged = proxy._new_ranged()
    piece = deobfuscate._RANGE_PIECE
    stuck = 2 * piece
    cdn = _Cdn(stall_once_at=stuck)
    try:
        started = time.monotonic()
        status, body = proxy._fetch_segment(f"{cdn.base}/seg0.ts", None)
        took = time.monotonic() - started
    finally:
        cdn.close()
    assert (status, body) == (200, BODY)
    assert took < 4.0
    resumed = [r for r in cdn.ranges_seen if r and r.startswith(f"bytes={stuck + piece // 2}-")]
    assert resumed == [f"bytes={stuck + piece // 2}-{stuck + piece - 1}"]


def _wait_for(pred, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not pred() and time.monotonic() < deadline:
        time.sleep(0.02)
    return pred()


def test_warming_a_playlist_opens_connections_before_mpv_asks(ranged_local, proxy):
    """Once the playlist is in, connections to the segment host are opened
    in the background; the first segment then goes out over them instead of
    waiting on new handshakes."""
    cdn = _Cdn()
    try:
        stream = proxy.rewrite(Stream(url=f"{cdn.base}/media.m3u8", kind=StreamKind.HLS))
        proxy.warm(stream)
        n = deobfuscate._CONNS_WARMED
        assert _wait_for(lambda: cdn.ranges_seen.count("bytes=0-0") == n and cdn.inflight == 0)
        time.sleep(0.1)  # the client hands each connection back to its pool
        opened = set(cdn.peers)
        assert len(opened) >= n  # each on its own connection
        # The audio playlist on the same host does not open a second set.
        proxy._warm_connections("#EXTINF:9.0,\nseg0.ts\n", f"{cdn.base}/audio.m3u8", None)
        status, body = proxy._fetch_segment(f"{cdn.base}/seg0.ts", None)
        assert (status, body) == (200, BODY)
        time.sleep(0.2)
        assert cdn.ranges_seen.count("bytes=0-0") == n
        assert cdn.peers == opened  # the segment needed no new connection
    finally:
        cdn.close()


def test_only_ranged_hosts_and_media_playlists_open_connections(proxy, monkeypatch):
    opened: list[str] = []
    monkeypatch.setattr(proxy, "_open_connection", lambda url, h: opened.append(url))
    seg = "#EXTM3U\n#EXTINF:9.0,\nseg0.ts\n#EXT-X-ENDLIST\n"
    master = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nvideo/1080/playlist.m3u8\n"
    proxy._warm_connections(seg, "https://cdn.example.com/a/playlist.m3u8", None)
    proxy._warm_connections(master, "https://seiryuu.vid-cdn.xyz/x/playlist.m3u8", None)
    time.sleep(0.2)
    assert opened == []
    proxy._warm_connections(seg, "https://seiryuu.vid-cdn.xyz/x/video/1080/playlist.m3u8", None)
    assert _wait_for(lambda: len(opened) == deobfuscate._CONNS_WARMED)
    assert set(opened) == {"https://seiryuu.vid-cdn.xyz/x/video/1080/seg0.ts"}


def test_a_range_answer_without_a_size_falls_back_to_the_whole_segment(ranged_local, proxy):
    """A 206 whose Content-Range has no total ("bytes 0-x/*") cannot be split:
    mpv must still get the whole segment, never just that first part."""
    cdn = _Cdn(size_unknown=True)
    try:
        stream = proxy.rewrite(Stream(url=f"{cdn.base}/media.m3u8", kind=StreamKind.HLS))
        with httpx.Client(timeout=20) as c:
            playlist = c.get(stream.url).text
            seg = next(ln for ln in playlist.splitlines() if ln and not ln.startswith("#"))
            resp = c.get(urljoin(stream.url, seg))
    finally:
        cdn.close()
    assert resp.status_code == 200
    assert resp.content == BODY
