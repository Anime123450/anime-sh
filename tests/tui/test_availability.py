"""Which episodes you can play, and how sure we are (TUI-04/05/06/11)."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone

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


class Playback(FakePlayback):
    """available_episodes that can be slow, empty or broken."""

    def __init__(self, *, result=(1.0, 2.0), error=None, gate=None):
        super().__init__()
        self.result, self.error, self.gate = list(result), error, gate

    async def available_episodes(self, anime, *, audio=None, source=None):
        if self.gate is not None:
            await self.gate.wait()
        if self.error:
            raise self.error
        return list(self.result)


def _app(playback):
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=FakeLibrary(), playback=playback, aclose=_noop)
    return AnimeShApp(services, theme="tokyo-night")


async def _open(app, pilot, eps=4):
    await pilot.pause()
    detail = DetailScreen(_anime(1, "Frieren", eps=eps))
    await app.push_screen(detail)
    return detail


async def _settle(app, pilot):
    await pilot.pause()
    await wait_for_workers(app)
    await pilot.pause()


async def test_still_checking_says_so_then_reports_the_count():
    gate = asyncio.Event()
    app = _app(Playback(result=(1.0, 2.0), gate=gate))
    async with app.run_test() as pilot:
        detail = await _open(app, pilot)
        await pilot.pause(0.3)
        assert detail._avail_state == "checking"
        assert "checking sources" in detail.sub_title
        gate.set()
        await _settle(app, pilot)
        assert detail._avail_state == "listed"
        assert "2/4 episodes available" in detail.sub_title


async def test_a_source_that_lists_nothing_is_told_apart_from_a_listing():
    app = _app(Playback(result=()))
    async with app.run_test() as pilot:
        detail = await _open(app, pilot)
        await _settle(app, pilot)
        assert detail._avail_state == "empty"
        assert "no source lists episodes" in detail.sub_title
        assert "Enter tries anyway" in detail.sub_title
        # Not blocked: every released episode can still be tried.
        assert all(it.available for it in detail.query_one("#episodes").children)


async def test_a_failed_check_is_an_error_not_silence():
    app = _app(Playback(error=RuntimeError("boom [/x]")))
    async with app.run_test() as pilot:
        detail = await _open(app, pilot)
        await _settle(app, pilot)
        assert detail._avail_state == "failed"
        assert "couldn't check the sources" in detail.sub_title
        warned = [n for n in app._notifications if n.severity == "warning"]
        assert any("Couldn't check which episodes" in n.message for n in warned)
        assert all(it.available for it in detail.query_one("#episodes").children)


async def test_relayout_during_the_availability_check_does_not_kill_it():
    # TUI-06: the relayout worker shared the populate worker's exclusive group,
    # so a resize (or `v`) while the sources were answering cancelled the
    # populate and the list never learned what was actually available.
    gate = asyncio.Event()
    app = _app(Playback(result=(1.0, 2.0), gate=gate))
    async with app.run_test() as pilot:
        detail = await _open(app, pilot)
        await pilot.pause(0.3)
        detail._relayout_episodes()
        await pilot.pause(0.2)
        gate.set()
        await _settle(app, pilot)
        assert detail._avail_state == "listed"
        flags = [it.available for it in detail.query_one("#episodes").children]
        assert flags == [True, True, False, False]


async def test_enter_on_an_aired_but_unlisted_episode_tries_anyway():
    # TUI-11: the source lists 1-2 of a finished 4-episode show. Episode 3 has
    # aired; refusing it with "isn't available yet" was simply wrong.
    playback = Playback(result=(1.0, 2.0))
    app = _app(playback)
    async with app.run_test() as pilot:
        detail = await _open(app, pilot)
        await _settle(app, pilot)
        episodes = detail.query_one("#episodes")
        episodes.focus()
        episodes.index = 2
        await pilot.press("enter")
        await _settle(app, pilot)
        assert playback.played == [(1, 3.0)]
        assert any("trying anyway" in n.message for n in app._notifications)


async def test_an_unaired_episode_is_still_inert():
    # Episode 3 airs tomorrow: nothing to try, so Enter only toasts.
    anime = replace(
        _anime(1, "Frieren", eps=4), next_airing_episode=3,
        next_airing_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    playback = Playback(result=(1.0, 2.0))
    app = _app(playback)
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(anime)
        await app.push_screen(detail)
        await _settle(app, pilot)
        episodes = detail.query_one("#episodes")
        episodes.focus()
        episodes.index = 2
        await pilot.press("enter")
        await _settle(app, pilot)
        assert playback.played == []
        assert any("isn't available yet" in n.message for n in app._notifications)
