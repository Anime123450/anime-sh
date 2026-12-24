"""Cover caches are bounded, and only a real 404 is remembered as missing (TUI-13)."""

from __future__ import annotations

import httpx
import pytest

from anime_sh.tui import coverart
from anime_sh.tui.coverart import BoundedCache, cover_known_missing, fetch_cover

from .test_home_design import _app, _settle
from .workers import wait_for_workers


def test_bounded_cache_evicts_least_recently_used():
    c = BoundedCache(3)
    for k in "abc":
        c[k] = k
    assert c["a"] == "a"  # touch a: b is now the oldest
    c["d"] = "d"
    assert "b" not in c and {"a", "c", "d"} == {k for k in "abcd" if k in c}
    assert len(c) == 3


def test_render_caches_are_bounded():
    assert isinstance(coverart._COVER_CACHE, BoundedCache)
    assert coverart._COVER_CACHE.maxsize == 256
    assert isinstance(coverart._BANNER_CACHE, BoundedCache)


@pytest.fixture
def _net(monkeypatch, tmp_path):
    """Route fetch_cover's HTTP client through a handler; no disk cache."""
    monkeypatch.setattr(coverart, "cached_cover", lambda url: None)
    monkeypatch.setattr(coverart, "_store_cover", lambda url, data: None)
    coverart._KNOWN_MISSING.clear()

    def install(handler):
        real = httpx.AsyncClient

        def factory(*a, **kw):
            kw["transport"] = httpx.MockTransport(handler)
            return real(*a, **kw)

        monkeypatch.setattr(httpx, "AsyncClient", factory)

    return install


async def test_a_404_is_remembered_as_missing(_net):
    _net(lambda req: httpx.Response(404))
    assert await fetch_cover("https://x/404.jpg") is None
    assert cover_known_missing("https://x/404.jpg")


@pytest.mark.parametrize("status", [500, 503, 429])
async def test_a_server_error_is_not_missing(_net, status):
    _net(lambda req: httpx.Response(status))
    assert await fetch_cover("https://x/e.jpg") is None
    assert not cover_known_missing("https://x/e.jpg")


async def test_a_timeout_is_not_missing(_net):
    def boom(req):
        raise httpx.ConnectTimeout("slow")

    _net(boom)
    assert await fetch_cover("https://x/t.jpg") is None
    assert not cover_known_missing("https://x/t.jpg")


async def test_a_later_success_clears_the_missing_mark(_net):
    state = {"status": 404}
    _net(lambda req: httpx.Response(state["status"], content=b"img"))
    assert await fetch_cover("https://x/c.jpg") is None
    assert cover_known_missing("https://x/c.jpg")
    state["status"] = 200
    assert await fetch_cover("https://x/c.jpg") == b"img"
    assert not cover_known_missing("https://x/c.jpg")


async def test_posters_fetched_together_share_a_client(_net, monkeypatch):
    # A client each was a connection each, to the same host: 40 posters took over
    # three seconds, and the app was frozen for most of it.
    asked, made = [], []
    _net(lambda req: asked.append(req.url.path) or httpx.Response(404))
    fake = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: made.append(1) or fake(**kw))
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        await wait_for_workers(app)
        asked.clear()
        made.clear()
        posters = [(-n, f"https://x/{n}.jpg") for n in range(1, 9)]
        await app.screen._fetch_covers(posters).wait()

    assert sorted(asked) == [f"/{n}.jpg" for n in range(1, 9)]
    assert len(made) == 1


async def _home_after(monkeypatch, *, missing: bool):
    import anime_sh.tui.screens.home as home_mod

    async def _fetch(url, client=None):
        return None

    monkeypatch.setattr(home_mod, "fetch_cover", _fetch)
    monkeypatch.setattr(home_mod, "cached_cover", lambda url: None)
    monkeypatch.setattr(home_mod, "cover_known_missing", lambda url: missing)
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        await wait_for_workers(app)
        return app.screen


async def test_home_remembers_a_404_but_not_a_transient_failure(monkeypatch):
    screen = await _home_after(monkeypatch, missing=True)
    assert len(screen._covers) > 0
    assert all(screen._covers.get(k) == b"" for k in list(screen._covers._d))

    screen = await _home_after(monkeypatch, missing=False)
    # Nothing recorded as a permanent answer; the failure is only cooling off.
    assert len(screen._covers) == 0
    assert len(screen._cover_retry) > 0
