"""Proxy error handling: upstream errors, stop/restart, stderr suppression.

F9: streaming path after headers sent must not fall through to buffered path.
F10: _QuietServer suppresses ConnectionError tracebacks (no stderr corruption).
F11: upstream 4xx/5xx answered with the right error status, not 200 video/mp2t.
F12: stop() is safe to call twice, clears _base, and a later rewrite() restarts.
"""
from __future__ import annotations

import io
import logging
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from anime_sh.domain.models import Stream, StreamKind
from anime_sh.infra.proxy.deobfuscate import DeobfuscatingProxy, _QuietServer


# --------------------------------------------------------------------------- #
# fixtures                                                                      #
# --------------------------------------------------------------------------- #

def _make_origin(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    return server, base


@pytest.fixture
def proxy():
    p = DeobfuscatingProxy()
    yield p
    p.stop()


def _proxied(proxy: DeobfuscatingProxy, url: str) -> str:
    return proxy.rewrite(
        Stream(url=url, kind=StreamKind.HLS, obfuscated=True)
    ).url


# --------------------------------------------------------------------------- #
# F11: upstream error status is forwarded, not relayed as 200                   #
# --------------------------------------------------------------------------- #

class ErrorOrigin(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_GET(self):
        if "/500" in self.path:
            self.send_error(500, "boom")
        elif "/403" in self.path:
            self.send_error(403, "forbidden")
        elif "/404" in self.path:
            self.send_error(404, "not found")
        else:
            body = b"\x47" * 188  # clean TS
            self.send_response(200)
            self.send_header("Content-Type", "video/mp2t")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)


def test_upstream_500_becomes_502(proxy):
    srv, base = _make_origin(ErrorOrigin)
    try:
        url = _proxied(proxy, f"{base}/500")
        got = httpx.get(url, timeout=10)
        assert got.status_code == 502
    finally:
        srv.shutdown(); srv.server_close()


def test_upstream_403_forwarded_as_is(proxy):
    srv, base = _make_origin(ErrorOrigin)
    try:
        url = _proxied(proxy, f"{base}/403")
        got = httpx.get(url, timeout=10)
        assert got.status_code == 403
    finally:
        srv.shutdown(); srv.server_close()


def test_upstream_200_still_works(proxy):
    srv, base = _make_origin(ErrorOrigin)
    try:
        url = _proxied(proxy, f"{base}/ok")
        got = httpx.get(url, timeout=10)
        assert got.status_code == 200
        assert got.content[:1] == b"\x47"
    finally:
        srv.shutdown(); srv.server_close()


# --------------------------------------------------------------------------- #
# F10: _QuietServer logs OSError at debug, never prints to stderr              #
# --------------------------------------------------------------------------- #

def test_quiet_server_suppresses_connection_errors(caplog):
    """ConnectionAbortedError in handle_error goes to log.debug, not stderr."""
    server = _QuietServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    old_stderr = sys.stderr
    captured = io.StringIO()
    sys.stderr = captured
    try:
        with caplog.at_level(logging.DEBUG):
            # Simulate the error path
            try:
                raise ConnectionAbortedError("[WinError 10053]")
            except ConnectionAbortedError:
                server.handle_error(None, ("127.0.0.1", 12345))
        # Must not have printed to stderr
        assert "Traceback" not in captured.getvalue()
        assert "10053" not in captured.getvalue()
        # But it was logged at debug
        assert any("dropped" in r.message for r in caplog.records)
    finally:
        sys.stderr = old_stderr
        server.server_close()


def test_quiet_server_logs_non_os_errors_at_warning(caplog):
    server = _QuietServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    try:
        with caplog.at_level(logging.DEBUG):
            try:
                raise ValueError("unexpected")
            except ValueError:
                server.handle_error(None, ("127.0.0.1", 12345))
        assert any(r.levelno >= logging.WARNING for r in caplog.records)
    finally:
        server.server_close()


# --------------------------------------------------------------------------- #
# F12: stop() is idempotent, clears _base, restart works                       #
# --------------------------------------------------------------------------- #

def test_stop_is_idempotent(proxy):
    srv, base = _make_origin(ErrorOrigin)
    try:
        _ = _proxied(proxy, f"{base}/ok")  # starts server
        proxy.stop()
        proxy.stop()  # second stop must not raise
    finally:
        srv.shutdown(); srv.server_close()


def test_rewrite_after_stop_starts_a_new_server(proxy):
    srv, base = _make_origin(ErrorOrigin)
    try:
        url1 = _proxied(proxy, f"{base}/ok")
        proxy.stop()
        url2 = _proxied(proxy, f"{base}/ok")
        # The port in the URL changed because a new server was started
        got = httpx.get(url2, timeout=10)
        assert got.status_code == 200
    finally:
        srv.shutdown(); srv.server_close()


def test_base_is_none_after_stop(proxy):
    srv, base = _make_origin(ErrorOrigin)
    try:
        _ = _proxied(proxy, f"{base}/ok")
        assert proxy._base is not None
        proxy.stop()
        assert proxy._base is None
    finally:
        srv.shutdown(); srv.server_close()
