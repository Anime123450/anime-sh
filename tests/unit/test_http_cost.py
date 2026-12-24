"""What a request costs the app's own thread, which has the screen to draw."""

from __future__ import annotations

import asyncio
import sys
import threading
from contextlib import asynccontextmanager

import httpx

from anime_sh.infra.http import client as http
from anime_sh.infra.http.client import HttpClient


@asynccontextmanager
async def _server():
    async def answer(reader, writer):
        await reader.readuntil(b"\r\n\r\n")
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    try:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/"
    finally:
        server.close()
        await server.wait_closed()


async def test_the_certificates_are_read_once_and_off_the_app_thread(monkeypatch):
    read_on, made = [], []
    real_context, real_client = httpx.create_ssl_context, httpx.AsyncClient

    def context(*args, **kwargs):
        read_on.append(threading.current_thread())
        return real_context(*args, **kwargs)

    def client(*args, **kwargs):
        made.append(kwargs.get("verify"))
        return real_client(*args, **kwargs)

    monkeypatch.setattr(http, "_tls", None)
    monkeypatch.setattr(httpx, "create_ssl_context", context)
    monkeypatch.setattr(httpx, "AsyncClient", client)

    clients = [HttpClient() for _ in range(3)]
    async with _server() as url:
        # Two at once from each: the second must not make a client of its own.
        texts = await asyncio.gather(*(c.get_text(url) for c in clients for _ in range(2)))
        for c in clients:
            await c.aclose()

    assert texts == ["ok"] * 6
    assert len(read_on) == 1
    assert read_on[0] is not threading.main_thread()
    assert len(made) == 3
    assert len({id(tls) for tls in made}) == 1
    # Shared, and still checking who it is talking to.
    assert made[0].check_hostname and made[0].verify_mode.name == "CERT_REQUIRED"


async def test_a_request_looks_for_no_module_that_is_not_there(monkeypatch):
    # httpcore tries to import sniffio four times per request. When it was not
    # installed, each try searched the whole of sys.path: 7 ms a request.
    looked_for = []

    class Watch:
        @staticmethod
        def find_spec(name, path=None, target=None):
            looked_for.append(name)

    client = HttpClient()
    async with _server() as url:
        await client.get_text(url)  # the first one imports what it needs
        monkeypatch.setattr(sys, "meta_path", [Watch, *sys.meta_path])
        await client.get_text(url)
        await client.aclose()

    assert looked_for == []
