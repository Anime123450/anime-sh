"""Playback events drive the Detail screen (TUI-02): marks repaint only when an
event says they may have changed, and the cursor stays on the chosen episode."""

from __future__ import annotations

from datetime import datetime, timezone

from anime_sh.domain.events import EVENT_KINDS, PlaybackEvent
from anime_sh.domain.models import AnimeId, WatchProgress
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


async def _open(eps=5):
    library = FakeLibrary()
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=FakePlayback(), aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    detail = DetailScreen(_anime(1, "Frieren", eps=eps))
    return app, library, detail


async def _settle(app, pilot):
    await pilot.pause()
    await wait_for_workers(app)
    await pilot.pause()


def _count_refreshes(detail):
    calls = []
    real = detail.refresh_marks
    detail.refresh_marks = lambda: (calls.append(1), real())[1]
    return calls


async def test_only_mark_changing_events_refresh_the_marks():
    app, _, detail = await _open()
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.push_screen(detail)
        await _settle(app, pilot)
        calls = _count_refreshes(detail)
        for kind in EVENT_KINDS:
            before = len(calls)
            app._on_playback_event(PlaybackEvent(f"event {kind}", kind, 2))
            await _settle(app, pilot)
            expected = kind in ("started", "completed", "next_episode")
            assert (len(calls) - before == 1) is expected, kind


async def test_a_legacy_plain_string_does_not_refresh():
    app, _, detail = await _open()
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.push_screen(detail)
        await _settle(app, pilot)
        calls = _count_refreshes(detail)
        app._on_playback_event("Episode 2/5 - trying HD-1")
        await _settle(app, pilot)
        assert calls == []


async def test_cursor_stays_on_the_chosen_episode_when_marks_repaint():
    app, library, detail = await _open()
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.push_screen(detail)
        await _settle(app, pilot)
        episodes = detail.query_one("#episodes")
        episodes.index = 3  # the user chose episode 4
        # Episodes 1-2 finish: the next-to-watch row moves to 3, not 4.
        now = datetime.now(timezone.utc)
        for n in (1.0, 2.0):
            library.progress.append(
                WatchProgress(AnimeId(anilist=1), n, 1400, 1400, now, completed=True))
        app._on_playback_event(PlaybackEvent("episode done", "completed", 2))
        await _settle(app, pilot)
        assert [it.watched for it in episodes.children][:3] == [True, True, False]
        assert episodes.index == 3


async def test_warning_events_toast_as_warnings():
    app, _, detail = await _open()
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.push_screen(detail)
        await _settle(app, pilot)
        app._on_playback_event(PlaybackEvent("megaplay gave up", "attempt_failed", 2))
        app._on_playback_event(PlaybackEvent("trying hianime", "status", 2))
        await pilot.pause()
        severities = [n.severity for n in app._notifications][-2:]
        assert severities == ["warning", "information"]
