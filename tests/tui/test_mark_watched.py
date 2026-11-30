"""Marking watched: a refresh never cancels the write (TUI-12), and "Marked"
is only said when something was saved (TUI-15)."""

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


class GatedLibrary(FakeLibrary):
    def __init__(self, *, result="ok", error=None):
        super().__init__()
        self.gate = asyncio.Event()
        self.result = result
        self.error = error
        self.finished = 0
        self.cancelled = 0

    async def mark_watched(self, anime, up_to, *, single=False):
        try:
            await self.gate.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        if self.error:
            raise self.error
        self.finished += 1
        return [] if self.result == "empty" else [float(i) for i in range(1, int(up_to) + 1)]


async def _open(lib, *, library_service=True):
    services = TuiServices(
        search=FakeSearch(), metadata=FakeMetadata(),
        library=lib if library_service else None,
        playback=FakePlayback(), aclose=_noop,
    )
    return AnimeShApp(services, theme="tokyo-night")


async def _detail(app, pilot):
    await pilot.pause()
    d = DetailScreen(_anime(1, "Frieren", eps=5))
    await app.push_screen(d)
    await pilot.pause()
    await app.workers.wait_for_complete()
    return d


def _messages(app):
    return [n.message for n in app._notifications]


async def test_a_marks_refresh_does_not_cancel_a_mark_write():
    lib = GatedLibrary()
    app = await _open(lib)
    async with app.run_test() as pilot:
        d = await _detail(app, pilot)
        d._mark_episodes_up_to(3)
        await pilot.pause()
        d.refresh_marks()  # same exclusive group as the write used to be in
        d.refresh_marks()
        await pilot.pause()
        lib.gate.set()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert lib.cancelled == 0 and lib.finished == 1
        assert "Marked up to Episode 3 as watched" in _messages(app)


async def test_two_quick_marks_both_land():
    lib = GatedLibrary()
    app = await _open(lib)
    async with app.run_test() as pilot:
        d = await _detail(app, pilot)
        d._mark_episodes_up_to(2)
        d._mark_episodes_up_to(4)
        await pilot.pause()
        lib.gate.set()
        await app.workers.wait_for_complete()
        assert lib.cancelled == 0 and lib.finished == 2


async def test_failed_write_does_not_say_marked():
    lib = GatedLibrary(error=RuntimeError("disk full"))
    lib.gate.set()
    app = await _open(lib)
    async with app.run_test() as pilot:
        d = await _detail(app, pilot)
        d._mark_episodes_up_to(3)
        await app.workers.wait_for_complete()
        msgs = _messages(app)
        assert any("Could not mark episode: disk full" in m for m in msgs)
        assert not any(m.startswith("Marked") for m in msgs)


async def test_nothing_written_says_why_instead_of_marked():
    lib = GatedLibrary(result="empty")
    lib.gate.set()
    app = await _open(lib)
    async with app.run_test() as pilot:
        d = await _detail(app, pilot)
        d._mark_episodes_up_to(3)
        await app.workers.wait_for_complete()
        msgs = _messages(app)
        assert any(m.startswith("Nothing was saved") for m in msgs)
        assert not any(m.startswith("Marked") for m in msgs)


async def test_missing_library_says_why_instead_of_marked():
    class NoMark:
        async def progress_for(self, anime_id):
            return []

        async def favorites(self):
            return []

        async def continue_watching(self, *, limit=20):
            return []

    app = await _open(NoMark())
    async with app.run_test() as pilot:
        d = await _detail(app, pilot)
        d._mark_episodes_up_to(3)
        await app.workers.wait_for_complete()
        msgs = _messages(app)
        assert any(m.startswith("Nothing was saved") for m in msgs)
        assert not any(m.startswith("Marked") for m in msgs)
