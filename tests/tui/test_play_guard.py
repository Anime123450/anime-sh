"""A second Enter while an episode is starting says so instead of restarting (TUI-07)."""

from __future__ import annotations

import asyncio

from anime_sh.tui import AnimeShApp, TuiServices
from anime_sh.tui.screens.detail import DetailScreen

from .test_app import (
    FakeLibrary,
    FakeMetadata,
    FakePlayback,
    FakeSearch,
    _anime,
    _noop,
)
from .workers import wait_for_workers


class SlowPlayback(FakePlayback):
    def __init__(self):
        super().__init__()
        self.available = [1.0, 2.0, 3.0]
        self.release = asyncio.Event()
        self.started = 0
        self.cancelled = 0

    async def play_and_track(self, anime, number, *, audio=None, source=None):
        self.started += 1
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


async def test_second_enter_while_resolving_does_not_restart():
    playback = SlowPlayback()
    services = TuiServices(
        search=FakeSearch(), metadata=FakeMetadata(), library=FakeLibrary(),
        playback=playback, aclose=_noop,
    )
    app = AnimeShApp(services, theme="tokyo-night")
    detail = DetailScreen(_anime(1, "Frieren", eps=3))
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.push_screen(detail)
        await pilot.pause()
        await wait_for_workers(app)
        episodes = detail.query_one("#episodes")
        episodes.focus()
        episodes.index = 0
        await pilot.press("enter")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert playback.started == 1
        assert playback.cancelled == 0
        assert any(
            "already starting" in n.message and n.severity == "warning"
            for n in app._notifications
        )
        playback.release.set()
        await wait_for_workers(app)
        await pilot.pause()
        assert detail._playing is None
        # Once it is over, Enter starts a fresh one.
        playback.release.clear()
        await pilot.press("enter")
        await pilot.pause()
        assert playback.started == 2
        playback.release.set()
        await wait_for_workers(app)
