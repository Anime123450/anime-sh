"""Read-ahead of HLS segments through the proxy: parallel, hedged, bounded.

The stall this guards against was measured, not guessed: mpv asked the proxy for
segment 4, the CDN never answered, and playback sat at 0:05 for 91 s with mpv's
own timeout never firing. One request at a time also capped the download rate
below the video's bitrate on reanime's CDN, so the buffer drained however deep
it was allowed to be.
"""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import httpx
import pytest

from anime_sh.domain.models import Stream, StreamKind
from anime_sh.infra.proxy.deobfuscate import DeobfuscatingProxy
from anime_sh.infra.proxy.prefetch import SegmentPrefetcher

SEGS = [f"https://cdn.example/seg{i}.ts" for i in range(40)]


class _Recorder:
    """A fake CDN: records every request, can hang the first try at a URL."""

    def __init__(self, hang_first: frozenset[str] | set[str] = frozenset(), status: dict | None = None,
                 delay: float = 0.0):
        self.calls: list[str] = []
        self.hang_first = set(hang_first)
        self.status = status or {}
        self.delay = delay
        self.lock = threading.Lock()
        self.live = 0
        self.peak = 0
        self.release = threading.Event()

    def __call__(self, url: str, headers):
        with self.lock:
            first = url not in self.calls
            self.calls.append(url)
            self.live += 1
            self.peak = max(self.peak, self.live)
        try:
            if first and url in self.hang_first:
                self.release.wait(30)  # a CDN sitting on the request
                raise TimeoutError("deadline")
            time.sleep(self.delay)
            code = self.status.get(url, 200)
            if isinstance(code, list):  # a sequence of answers, one per try
                code = code.pop(0) if len(code) > 1 else code[0]
            return code, f"body:{url}".encode()
        finally:
            with self.lock:
                self.live -= 1


@pytest.fixture
def make():
    made: list[SegmentPrefetcher] = []
    recorders: list[_Recorder] = []

    def _make(rec: _Recorder, **kw) -> SegmentPrefetcher:
        kw.setdefault("hedge_after_s", 0.2)
        p = SegmentPrefetcher(rec, **kw)
        p.register("https://cdn.example/index.m3u8", SEGS)
        made.append(p)
        recorders.append(rec)
        return p

    yield _make
    for rec in recorders:
        rec.release.set()
    for p in made:
        p.close()


def test_a_segment_the_cdn_sits_on_is_raced_not_waited_on(make):
    """The 91 s stall: the first request never answers. A second one, started
    once the first is clearly slow, must deliver the segment in its place."""
    rec = _Recorder(hang_first={SEGS[4]})
    p = make(rec)

    started = time.monotonic()
    got = p.get(SEGS[4], None)
    took = time.monotonic() - started

    assert got == (200, f"body:{SEGS[4]}".encode())
    assert took < 2.0, f"waited {took:.1f}s on a request that was never going to answer"
    assert rec.calls.count(SEGS[4]) == 2


def test_segments_ahead_are_fetched_in_parallel_before_they_are_asked_for(make):
    rec = _Recorder(delay=0.15)
    p = make(rec, workers=6, ahead=12)

    p.get(SEGS[0], None)
    deadline = time.monotonic() + 3
    while len(set(rec.calls)) < 13 and time.monotonic() < deadline:
        time.sleep(0.02)

    assert set(SEGS[1:13]) <= set(rec.calls), "the window ahead was not fetched"
    assert rec.peak > 1, "segments were still fetched one at a time"
    assert SEGS[13] not in rec.calls, "fetched past the window"


def test_a_segment_fetched_ahead_is_served_without_asking_the_cdn_again(make):
    rec = _Recorder()
    # Nothing here is slow on purpose. A short hedge would race a second
    # request against any fetch a loaded CI runner happens to stall.
    p = make(rec, ahead=5, hedge_after_s=10)
    p.get(SEGS[0], None)
    deadline = time.monotonic() + 3
    while SEGS[5] not in rec.calls and time.monotonic() < deadline:
        time.sleep(0.02)

    for url in SEGS[1:6]:
        assert p.get(url, None) == (200, f"body:{url}".encode())
    for url in SEGS[1:6]:
        assert rec.calls.count(url) == 1


def test_an_urgent_fetch_counts_before_its_thread_runs_so_the_queued_one_stands_down():
    """mpv asks for a segment whose read-ahead task is queued but not yet run.
    get() starts it at once; if that start only counted once its thread ran,
    the queued task could run first, see the segment unstarted, and fetch it as
    well. Seen on a loaded macOS runner as two requests for one segment."""
    rec = _Recorder()
    rec.hang_first = {SEGS[1]}  # keep the urgent attempt in flight
    p = SegmentPrefetcher(rec, workers=1, ahead=0, hedge_after_s=10)
    p.register("https://cdn.example/index.m3u8", SEGS)
    try:
        with p._lock:  # the urgent thread cannot count itself while this is held
            entry = p._entry("https://cdn.example/index.m3u8", 1, None)
            p._start_now(entry)
            assert entry.attempts == 1, "the urgent start was not counted when it was made"

        p._work(entry, False)  # the queued read-ahead task, arriving late

        deadline = time.monotonic() + 3
        while SEGS[1] not in rec.calls and time.monotonic() < deadline:
            time.sleep(0.01)
        time.sleep(0.1)
        assert rec.calls.count(SEGS[1]) == 1
    finally:
        p.close()
        rec.release.set()


def test_the_window_keeps_moving_so_the_whole_episode_is_fetched(make):
    """With mpv told to buffer everything it asks for segment after segment as
    fast as they come; the read-ahead must follow it to the last one."""
    rec = _Recorder()
    p = make(rec, ahead=4)
    for url in SEGS:
        assert p.get(url, None)[0] == 200
    assert set(rec.calls) == set(SEGS)


def test_a_server_error_is_retried_and_a_client_error_is_not(make):
    rec = _Recorder(status={SEGS[0]: [503, 200], SEGS[1]: [403]})
    p = make(rec, ahead=0)

    assert p.get(SEGS[0], None) == (200, f"body:{SEGS[0]}".encode())
    assert p.get(SEGS[1], None)[0] == 403
    assert rec.calls.count(SEGS[1]) == 1, "a 403 will say the same thing again"


def test_a_segment_that_fails_every_attempt_comes_back_as_a_bad_gateway(make):
    """Better a skipped segment than a player waiting forever."""
    rec = _Recorder(status={SEGS[0]: [500]})
    p = make(rec, ahead=0, max_attempts=3)

    assert p.get(SEGS[0], None)[0] == 500
    assert rec.calls.count(SEGS[0]) == 3


def test_a_url_from_no_known_playlist_is_left_to_the_caller(make):
    p = make(_Recorder())
    assert p.get("https://cdn.example/init.mp4", None) is None


def test_a_seek_drops_the_old_window(make):
    rec = _Recorder()
    p = make(rec, ahead=3)
    p.get(SEGS[0], None)
    p.get(SEGS[30], None)
    with p._lock:
        held = {e.index for e in p._entries.values()}
    assert held <= set(range(30, 34))


def test_closing_releases_a_player_still_waiting(make):
    rec = _Recorder(hang_first={SEGS[0]})
    p = make(rec, hedge_after_s=30)
    out: list = []
    t = threading.Thread(target=lambda: out.append(p.get(SEGS[0], None)))
    t.start()
    time.sleep(0.2)
    p.close()
    t.join(3)
    assert not t.is_alive()
    assert out == [None]


# --------------------------------------------------------------------------- #
# through the real proxy                                                        #
# --------------------------------------------------------------------------- #

TS = bytes([0x47]) + b"\x00" * 187


class _Origin(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen: ClassVar[list[str]] = []
    hang: ClassVar[threading.Event] = threading.Event()

    def log_message(self, format, *args):
        pass

    def do_GET(self):
        type(self).seen.append(self.path)
        if self.path.endswith(".m3u8"):
            body = "#EXTM3U\n#EXT-X-TARGETDURATION:4\n" + "".join(
                f"#EXTINF:4.0,\nseg{i}.ts\n" for i in range(8)
            ) + "#EXT-X-ENDLIST\n"
            data = body.encode()
        else:
            if self.path == "/seg2.ts" and type(self).seen.count("/seg2.ts") == 1:
                type(self).hang.wait(20)  # the CDN sits on the first try
            data = TS * 50
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@pytest.fixture
def origin():
    _Origin.seen = []
    _Origin.hang = threading.Event()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Origin)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    _Origin.hang.set()
    srv.shutdown()
    srv.server_close()


def test_through_the_proxy_a_hung_segment_does_not_hang_playback(origin):
    proxy = DeobfuscatingProxy()
    proxy._prefetch._hedge_after_s = 0.3
    try:
        url = proxy.rewrite(
            Stream(url=f"{origin}/index.m3u8", kind=StreamKind.HLS, obfuscated=True)
        ).url
        with httpx.Client(timeout=10) as mpv:
            playlist = mpv.get(url).text
            seg_urls = [ln for ln in playlist.splitlines() if ln.startswith("http")]
            assert len(seg_urls) == 8

            started = time.monotonic()
            bodies = [mpv.get(u) for u in seg_urls]
            took = time.monotonic() - started

        assert all(b.status_code == 200 and b.content == TS * 50 for b in bodies)
        assert took < 5, f"{took:.1f}s: playback waited on the hung request"
        assert _Origin.seen.count("/seg2.ts") == 2
        for i in (0, 1, 3, 4, 5, 6, 7):
            assert _Origin.seen.count(f"/seg{i}.ts") == 1, "fetched twice"
    finally:
        proxy.stop()


def test_touch_moves_the_window_without_waiting(make):
    """touch() is get() for a caller that fetches the segment itself: it starts
    the segment and the read-ahead behind it, returns at once, and says whether
    the segment is already in."""
    rec = _Recorder(delay=0.3)
    p = make(rec, workers=4, ahead=3)

    started = time.monotonic()
    assert p.touch(SEGS[5], None) is False
    assert time.monotonic() - started < 0.2
    deadline = time.monotonic() + 3
    while len(set(rec.calls)) < 4 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert set(rec.calls) == set(SEGS[5:9])
    time.sleep(0.4)
    assert p.touch(SEGS[5], None) is True
    assert p.touch("https://cdn.example/not-registered.ts", None) is None
    assert rec.calls.count(SEGS[5]) == 1
