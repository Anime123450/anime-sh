"""The source picker says which sources list the episode you are about to play (TUI-08)."""

from __future__ import annotations

from anime_sh.domain.models import Audio, SourceOption
from anime_sh.tui import AnimeShApp, TuiServices
from anime_sh.tui.screens.sources import SourcesScreen
from anime_sh.tui.widgets import SourceItem

from .test_app import (
    FakeLibrary,
    FakeMetadata,
    FakePlayback,
    FakeSearch,
    _anime,
    _noop,
)
from .workers import wait_for_workers

A = SourceOption("hianime", "a", "Frieren", 28, Audio.SUB, 1.0)
B = SourceOption("anikoto", "b", "Frieren", 12, Audio.SUB, 0.95)
C = SourceOption("animegg", "c", "Frieren", 28, Audio.SUB, 0.95)


class Playback(FakePlayback):
    async def list_sources(self, anime, *, audio=None):
        return [A, B, C]

    async def available_episodes(self, anime, *, audio=None, source=None):
        if source is C:
            raise RuntimeError("boom")
        return [1.0, 2.0, 3.0] if source is A else [1.0, 2.0]


def _app():
    services = TuiServices(
        search=FakeSearch(), metadata=FakeMetadata(), library=FakeLibrary(),
        playback=Playback(), aclose=_noop,
    )
    return AnimeShApp(services, theme="tokyo-night")


def _row_text(item: SourceItem) -> str:
    return item._text(40)


async def test_picker_marks_which_sources_list_the_episode():
    app = _app()
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = SourcesScreen(_anime(1, "Frieren"), pick=True, episode=3.0)
        await app.push_screen(screen)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        rows = {i.source.provider: i for i in screen.query(SourceItem)}
        assert "has it" in _row_text(rows["hianime"])
        assert "not listed" in _row_text(rows["anikoto"])
        # A source that errors reads as not listing it, and does not break the rest.
        assert "not listed" in _row_text(rows["animegg"])
        assert "ep 3" in str(screen.query_one("#sources-head").render())


async def test_picker_without_an_episode_has_no_extra_column():
    app = _app()
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = SourcesScreen(_anime(1, "Frieren"), pick=True)
        await app.push_screen(screen)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        for row in screen.query(SourceItem):
            assert "has it" not in _row_text(row) and "not listed" not in _row_text(row)



class MeasuredPlayback(Playback):
    async def measure_source(self, anime, episode, source):
        from types import SimpleNamespace

        if source is A:
            return SimpleNamespace(label="1080p · English subs")
        raise RuntimeError("measuring failed")


async def test_picker_shows_what_each_source_measured_at():
    services = TuiServices(
        search=FakeSearch(), metadata=FakeMetadata(), library=FakeLibrary(),
        playback=MeasuredPlayback(), aclose=_noop,
    )
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        screen = SourcesScreen(_anime(1, "Frieren"), pick=True, episode=1.0)
        await app.push_screen(screen)
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()
        rows = {i.source.provider: i for i in screen.query(SourceItem)}
        assert "1080p · English subs" in _row_text(rows["hianime"])
        # a source whose measuring fails keeps its plain "has it" row
        assert "has it" in _row_text(rows["anikoto"])
        assert "English subs" not in _row_text(rows["anikoto"])
