"""A stalled connect to the CDN is cut short and tried again.

TCP to flixcloud's CDN is 0.2 s every time, but about one TLS handshake in four
takes over 2 s and a few stall for 10-20 s. Through the proxy a stall held the
playlist -- and the first frame -- for the whole 25 s request timeout (10 s
for a segment). Now a connect is given up after 6 s and the proxy's own retry
opens a fresh one. These tests stand in for a stall with a network backend
whose first connect to a port times out at once, as httpcore sees a handshake
that never ends, and note the connect timeout every attempt was given.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpcore
import httpx
import pytest

from anime_sh.domain.models import Stream, StreamKind
from anime_sh.infra.proxy.deobfuscate import DeobfuscatingProxy


def _server(routes):
    served: dict[str, int] = {}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            served[path] = served.get(path, 0) + 1
            body = routes().get(path, b"\x47" + bytes(187))
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, served


@pytest.fixture
def cdn():
    """Two hosts, as on flixcloud: playlists on one, segments on another."""
    segs, seg_served = _server(dict)
    seg_base = f"http://127.0.0.1:{segs.server_address[1]}"
    media = ("#EXTM3U\n#EXT-X-TARGETDURATION:4\n"
             f"#EXTINF:4.0,\n{seg_base}/seg0.ts\n#EXT-X-ENDLIST\n").encode()
    pls, pl_served = _server(lambda: {"/media.m3u8": media})
    yield (f"http://127.0.0.1:{pls.server_address[1]}", pl_served, pls.server_address[1],
           seg_served, segs.server_address[1])
    for s in (pls, segs):
        s.shutdown()
        s.server_close()


class _Stalling:
    """The real network backend, but the first connect to each port in
    ``stall`` times out. Every connect's timeout is noted per port."""

    def __init__(self, real, stall):
        self.real, self.stall = real, set(stall)
        self.timeouts: dict[int, list] = {}

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        self.timeouts.setdefault(port, []).append(timeout)
        if port in self.stall:
            self.stall.discard(port)
            raise httpcore.ConnectTimeout("handshake stalled")
        return self.real.connect_tcp(host, port, timeout=timeout,
                                     local_address=local_address,
                                     socket_options=socket_options)

    def __getattr__(self, name):
        return getattr(self.real, name)


@pytest.fixture
def proxy():
    p = DeobfuscatingProxy()
    yield p
    p.stop()


def _stall(proxy, *ports):
    pool = proxy._client._transport._pool
    pool._network_backend = _Stalling(pool._network_backend, ports)
    return pool._network_backend


def _stream(url):
    return Stream(url=url, kind=StreamKind.HLS, headers={"Referer": "https://ref/"},
                  obfuscated=True)


def test_a_stalled_connect_for_a_playlist_is_tried_again(cdn, proxy):
    base, pl_served, pl_port, _, _ = cdn
    net = _stall(proxy, pl_port)
    resp = httpx.get(proxy.rewrite(_stream(base + "/media.m3u8")).url, timeout=10)
    assert resp.status_code == 200 and "/s?u=" in resp.text
    assert pl_served["/media.m3u8"] == 1
    tries = net.timeouts[pl_port]
    assert len(tries) == 2, "the stalled connect was not tried again"
    assert all(t is not None and t <= 6 for t in tries), f"connects may hang for {tries}"


def test_a_stalled_connect_for_a_segment_is_tried_again(cdn, proxy):
    base, _, _, seg_served, seg_port = cdn
    net = _stall(proxy, seg_port)
    text = httpx.get(proxy.rewrite(_stream(base + "/media.m3u8")).url, timeout=10).text
    seg = next(line for line in text.splitlines() if "/s?u=" in line)
    resp = httpx.get(seg, timeout=15)
    assert resp.status_code == 200 and resp.content[:1] == b"\x47"
    assert seg_served["/seg0.ts"] >= 1
    tries = net.timeouts[seg_port]
    assert len(tries) >= 2, "the stalled connect was not tried again"
    assert all(t is not None and t <= 6 for t in tries), f"connects may hang for {tries}"
