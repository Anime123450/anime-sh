"""A worker that raises toasts and logs; it never takes the app down (TUI-10)."""

from __future__ import annotations

import asyncio
import logging

from anime_sh.tui.guard import guarded
from anime_sh.tui.screens.detail import DetailScreen

from .test_app import _anime, _make_app
from .workers import wait_for_workers


class _Host:
    def __init__(self):
        self.toasts = []

    def notify(self, message, **kw):
        self.toasts.append((message, kw))

    @guarded("Couldn't do it")
    async def boom(self):
        raise RuntimeError("bad [/x] markup")

    @guarded("decoration", toast=False)
    async def quiet(self):
        raise RuntimeError("nope")

    @guarded("x")
    async def ok(self):
        return 5

    @guarded("x")
    async def cancelled(self):
        raise asyncio.CancelledError


async def test_guarded_toasts_plain_text_and_logs(caplog):
    host = _Host()
    with caplog.at_level(logging.WARNING, logger="anime_sh.tui.guard"):
        assert await host.boom() is None
    message, kw = host.toasts[0]
    assert message == "Couldn't do it: bad [/x] markup"
    assert kw["markup"] is False and kw["severity"] == "error"
    assert "boom failed" in caplog.text


async def test_guarded_decoration_only_logs_and_passes_results_through():
    host = _Host()
    assert await host.quiet() is None and host.toasts == []
    assert await host.ok() == 5


async def test_guarded_lets_cancellation_through():
    try:
        await _Host().cancelled()
    except asyncio.CancelledError:
        return
    raise AssertionError("CancelledError was swallowed")


async def test_a_failing_worker_does_not_exit_the_app():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        d = DetailScreen(_anime(1, "Frieren", eps=3))
        await app.push_screen(d)
        await pilot.pause()
        await wait_for_workers(app)

        async def _bad(*a, **k):
            raise RuntimeError("disk exploded [/x]")

        app.services.library.toggle_favorite = _bad
        await pilot.press("f")
        await wait_for_workers(app)
        await pilot.pause()
        assert app.is_running
        assert any("disk exploded [/x]" in n.message and n.markup is False
                   for n in app._notifications)
