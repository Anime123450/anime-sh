"""The proxy fetches each playlist and key once, and can fetch them before mpv asks.

mpv works through a stream one request at a time -- video playlist, its AES
key, a segment, then the audio playlist, its key, a segment -- and on flixcloud
each playlist or key is 0.3-0.5 s of server time. Fetched ahead (``warm``, and
keys as soon as their playlist lands) the audio half is in hand when mpv gets
to it. These tests drive real HTTP through a real server and count what reached
the stand-in CDN.
"""

from __future__ import annotations

import base64
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from anime_sh.domain.models import Stream, StreamKind
from anime_sh.infra.proxy.deobfuscate import DeobfuscatingProxy

MEDIA = "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4.0,\nseg0.ts\n#EXTINF:4.0,\nseg1.ts\n#EXT-X-ENDLIST\n"
LIVE = "#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4.0,\nseg0.ts\n"
MASTER = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=1280x720\nmedia.m3u8\n"
KEYED = ('#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n'
         "#EXTINF:4.0,\nseg0.ts\n#EXT-X-ENDLIST\n")
KEY = b"k3y"


def _xor(text: str) -> str:
    raw = text.encode()
    return base64.b64encode(bytes(c ^ KEY[i % len(KEY)] for i, c in enumerate(raw))).decode()


@pytest.fixture
def origin():
    """A stand-in CDN. ``served`` counts requests per path; ``delay`` slows a
    path down; ``fail`` makes a path answer 500."""
    served: dict[str, int] = {}
    delay: dict[str, float] = {}
    fail: set[str] = set()
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            with lock:
                served[path] = served.get(path, 0) + 1
            time.sleep(delay.get(path, 0))
            if path in fail:
                body, status = b"nope", 500
            elif path == "/media.m3u8":
                body, status = MEDIA.encode(), 200
            elif path == "/live.m3u8":
                body, status = LIVE.encode(), 200
            elif path == "/master.m3u8":
                body, status = MASTER.encode(), 200
            elif path == "/xor.m3u8":
                body, status = _xor(MEDIA).encode(), 200
            elif path == "/keyed.m3u8":
                body, status = KEYED.encode(), 200
            elif path == "/key.bin":
                body, status = bytes(range(16)), 200
            else:
                body, status = b"\x47" + bytes(187), 200
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    yield base, served, delay, fail
    server.shutdown()
    server.server_close()


@pytest.fixture
def proxy():
    p = DeobfuscatingProxy()
    yield p
    p.stop()


def _stream(url: str, key: str | None = None) -> Stream:
    return Stream(url=url, kind=StreamKind.HLS, headers={"Referer": "https://ref/"},
                  obfuscated=True, playlist_key=key)


def test_a_playlist_asked_for_twice_reaches_the_cdn_once(origin, proxy):
    """A clear top-level playlist: the first request learns it is one."""
    base, served, _, _ = origin
    url = proxy.rewrite(_stream(base + "/media.m3u8")).url
    first = httpx.get(url)
    second = httpx.get(url)
    assert first.status_code == second.status_code == 200
    assert first.text == second.text
    assert "/s?u=" in first.text and base not in first.text  # still rewritten
    assert served["/media.m3u8"] == 1


def test_a_child_playlist_of_a_master_is_kept_too(origin, proxy):
    base, served, _, _ = origin
    master = httpx.get(proxy.rewrite(_stream(base + "/master.m3u8")).url).text
    child = next(line for line in master.splitlines() if line.startswith("http"))
    assert httpx.get(child).status_code == 200
    assert httpx.get(child).status_code == 200
    assert served["/media.m3u8"] == 1


def test_an_xor_wrapped_playlist_is_kept_and_still_decoded(origin, proxy):
    base, served, _, _ = origin
    url = proxy.rewrite(_stream(base + "/xor.m3u8", key=base64.b64encode(KEY).decode())).url
    texts = [httpx.get(url).text for _ in range(2)]
    assert texts[0] == texts[1]
    assert "#EXT-X-ENDLIST" in texts[0]
    assert served["/xor.m3u8"] == 1


def test_a_live_playlist_is_fetched_every_time(origin, proxy):
    """No ENDLIST: it grows between reads, so a kept copy would go stale."""
    base, served, _, _ = origin
    url = proxy.rewrite(_stream(base + "/live.m3u8")).url
    httpx.get(url)
    httpx.get(url)
    assert served["/live.m3u8"] == 2


def test_an_error_is_not_kept(origin, proxy):
    base, served, _, fail = origin
    fail.add("/media.m3u8")
    url = proxy.rewrite(_stream(base + "/media.m3u8")).url
    assert httpx.get(url).status_code == 502
    fail.discard("/media.m3u8")
    assert httpx.get(url).status_code == 200
    assert served["/media.m3u8"] == 2


def test_requests_that_overlap_share_one_fetch(origin, proxy):
    """The media playlist of a master, as mpv gets it once the master has been
    pinned to one variant."""
    base, served, delay, _ = origin
    master = httpx.get(proxy.rewrite(_stream(base + "/master.m3u8")).url).text
    url = next(line for line in master.splitlines() if line.startswith("http"))
    delay["/media.m3u8"] = 0.5
    results: list[int] = []
    threads = [threading.Thread(target=lambda: results.append(httpx.get(url).status_code))
               for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert results == [200, 200, 200]
    assert served["/media.m3u8"] == 1


def test_warm_fetches_the_video_and_audio_playlists_before_they_are_asked_for(origin, proxy):
    base, served, delay, _ = origin
    delay["/media.m3u8"] = delay["/live.m3u8"] = 0.4
    s = proxy.rewrite(Stream(url=base + "/media.m3u8", kind=StreamKind.HLS,
                             audio_url=base + "/master.m3u8", obfuscated=True))
    t0 = time.monotonic()
    proxy.warm(s)
    assert time.monotonic() - t0 < 0.2, "warm() must not block"
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and (
        served.get("/media.m3u8", 0) < 1 or served.get("/master.m3u8", 0) < 1
    ):
        time.sleep(0.02)
    time.sleep(0.5)  # the slow one lands
    t1 = time.monotonic()
    assert httpx.get(s.url).status_code == 200
    assert time.monotonic() - t1 < 0.3, "the warmed playlist should already be in hand"
    assert httpx.get(s.audio_url).status_code == 200
    assert served["/media.m3u8"] == 1 and served["/master.m3u8"] == 1


def test_a_request_arriving_mid_warm_waits_for_it_instead_of_fetching_again(origin, proxy):
    base, served, delay, _ = origin
    delay["/media.m3u8"] = 0.6
    s = proxy.rewrite(_stream(base + "/media.m3u8"))
    proxy.warm(s)
    deadline = time.monotonic() + 1
    while not served.get("/media.m3u8") and time.monotonic() < deadline:
        time.sleep(0.01)
    assert served.get("/media.m3u8") == 1, "warm() never started the fetch"
    assert httpx.get(s.url).status_code == 200  # lands while that one is in flight
    assert served["/media.m3u8"] == 1


def test_warm_leaves_an_unproxied_stream_alone(origin, proxy):
    base, served, _, _ = origin
    proxy.warm(Stream(url=base + "/media.m3u8", kind=StreamKind.HLS))
    time.sleep(0.3)
    assert served == {}


def test_stop_forgets_what_was_kept(origin, proxy):
    base, served, _, _ = origin
    httpx.get(proxy.rewrite(_stream(base + "/media.m3u8")).url)
    proxy.stop()
    httpx.get(proxy.rewrite(_stream(base + "/media.m3u8")).url)
    assert served["/media.m3u8"] == 2


def _key_url(proxy, base):
    text = httpx.get(proxy.rewrite(_stream(base + "/keyed.m3u8")).url).text
    line = next(line for line in text.splitlines() if line.startswith("#EXT-X-KEY"))
    return line.split('URI="')[1].split('"')[0]


def test_an_aes_key_is_fetched_once(origin, proxy):
    """The warmed copy and mpv's own ask -- or a second rendition naming the
    same key -- share one fetch."""
    base, served, delay, _ = origin
    delay["/key.bin"] = 0.3
    key = _key_url(proxy, base)
    assert [httpx.get(key).content for _ in range(2)] == [bytes(range(16))] * 2
    assert served["/key.bin"] == 1


def test_the_key_is_sent_for_as_soon_as_its_playlist_lands(origin, proxy):
    base, served, delay, _ = origin
    delay["/key.bin"] = 0.5
    key = _key_url(proxy, base)  # the playlist is in; the key is on its way
    deadline = time.monotonic() + 2
    while not served.get("/key.bin") and time.monotonic() < deadline:
        time.sleep(0.01)
    assert served.get("/key.bin") == 1, "the key was not fetched ahead of mpv"
    assert httpx.get(key).content == bytes(range(16))
    assert served["/key.bin"] == 1


def test_a_failed_key_is_asked_for_again(origin, proxy):
    base, served, _, fail = origin
    fail.add("/key.bin")
    key = _key_url(proxy, base)
    assert httpx.get(key).status_code == 502
    fail.discard("/key.bin")
    assert httpx.get(key).content == bytes(range(16))
