"""What somebody sees in their first minute, and the keys that make it forgiving.

A real library over a real database, since half of this is about what an *empty*
one looks like. AniList and the player are the stand-ins from ``test_app``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from textual.widgets import Input, Static

from anime_sh.app.library import LibraryService
from anime_sh.domain.errors import MetadataError
from anime_sh.domain.models import AiringEvent, Anime, AnimeId, Status, Title
from anime_sh.infra.db.database import Database
from anime_sh.infra.db.library import SqliteLibrary
from anime_sh.tui import AnimeShApp, TuiServices
from anime_sh.tui.cards import Shelf
from anime_sh.tui.screens.detail import DetailScreen

from .test_app import FakeMetadata, FakePlayback, FakeSearch, _anime, _noop
from .workers import wait_for_workers

NOW = datetime.now(timezone.utc)


class _Metadata(FakeMetadata):
    async def airing_schedule(self, start, end):
        return [AiringEvent(_anime(n, f"Short {n}"), 1.0, NOW + timedelta(hours=n))
                for n in range(50, 53)]


@pytest.fixture
async def library(tmp_path):
    db = Database(tmp_path / "user.db", "migrations")
    yield LibraryService(SqliteLibrary(db))
    await db.close()


@asynccontextmanager
async def _running(library, size=(120, 30), metadata=None):
    app = AnimeShApp(TuiServices(
        search=FakeSearch(), metadata=metadata or _Metadata(), library=library,
        playback=FakePlayback(), aclose=_noop,
    ), theme="tokyo-night")
    async with app.run_test(size=size) as pilot:
        await _settle(app, pilot)
        yield app, pilot


async def _settle(app, pilot):
    await wait_for_workers(app)
    # Twice: a page that scrolls to keep its place does so once it has been laid
    # out, and is drawn there on the next turn.
    await pilot.pause()
    await pilot.pause()


def _on_screen(app) -> str:
    return "\n".join(
        "".join(segment.text for segment in strip)
        for strip in app.screen._compositor.render_strips()
    )


async def test_a_first_look_starts_with_what_is_popular(library):
    async with _running(library) as (app, _):
        assert app.focused.id == "trending"
        assert "↵ opens a show, ↵ again plays it" in _on_screen(app)


async def test_with_a_library_your_own_shows_come_first(library):
    await library.mark_watched(_anime(7, "Mine"), 2)
    async with _running(library) as (app, _):
        assert app.focused.id == "continue"
        assert "again plays it" not in _on_screen(app)


async def test_the_panel_describes_the_search_and_not_the_last_show(library):
    async with _running(library) as (app, pilot):
        await pilot.press("slash", *"frieren")
        await pilot.pause(0.4)
        await _settle(app, pilot)
        assert isinstance(app.focused, Input), "typing is not interrupted"
        first = app.screen.query_one("#results", Shelf).cards[0].anime.title.preferred
        assert first in str(app.screen.query_one("#hero-text", Static).render())


async def test_a_show_can_be_favourited_from_where_you_see_it(library):
    async with _running(library) as (app, pilot):
        await pilot.press("f")
        await _settle(app, pilot)
        shelf = app.screen.query_one("#favorites", Shelf)
        assert shelf.display and len(shelf.cards) == 1
        assert app.screen._shelves()[0] is shelf, "above the shows you don't know"
        await pilot.press("u")
        await _settle(app, pilot)
        assert await library.favorites() == []


async def test_marking_needs_no_confirmation_because_it_can_be_undone(library):
    show = _anime(1, "Frieren", eps=5)
    async with _running(library) as (app, pilot):
        await app.push_screen(DetailScreen(show))
        await _settle(app, pilot)
        await pilot.press("right", "right", "w")
        await _settle(app, pilot)
        assert len(await library.progress_for(show.id)) == 3
        assert any("u undoes it" in n.message for n in app._notifications)
        await pilot.press("u")
        await _settle(app, pilot)
        assert await library.progress_for(show.id) == []


async def test_marking_what_you_have_already_watched_leaves_u_alone(library):
    """It used to say "marked, u undoes it", and `u` then took back something else."""
    show = _anime(1, "Frieren", eps=5)
    await library.mark_watched(show, 3)
    async with _running(library) as (app, pilot):
        await app.push_screen(DetailScreen(show))
        await _settle(app, pilot)
        await pilot.press("left", "left", "w")
        await _settle(app, pilot)
        said = [n.message for n in app._notifications]
        assert any("already watched up to Episode" in m for m in said), said
        assert not any("u undoes it" in m for m in said)


@pytest.mark.parametrize("key", ["q", "f", "enter", "question_mark"])
async def test_the_key_that_closes_the_help_does_nothing_else(library, key):
    async with _running(library) as (app, pilot):
        home = app.screen
        await pilot.press("question_mark")
        await _settle(app, pilot)
        assert app.screen is not home
        await pilot.press(key)
        await _settle(app, pilot)
        assert app.screen is home
        assert app.return_code is None, "it quit"
        assert await library.favorites() == []


async def test_ctrl_p_from_the_help_belongs_to_the_page_behind_it(library):
    await library.mark_watched(_anime(7, "Bocchi the Rock", eps=12), 4)
    async with _running(library, size=(120, 90)) as (app, pilot):
        home = app.screen
        await pilot.press("question_mark", "ctrl+p")
        await pilot.pause(0.5)
        await _settle(app, pilot)
        assert "Reload this page" in _on_screen(app), "the page's own actions"
        await pilot.press(*"bocchi")
        await pilot.pause(0.5)
        await _settle(app, pilot)
        await pilot.press("enter")
        await _settle(app, pilot)
        assert isinstance(app.screen, DetailScreen)
        await pilot.press("escape")
        await _settle(app, pilot)
        assert app.screen is home


async def test_a_short_window_can_read_the_help_to_its_end(library):
    async with _running(library, size=(80, 24)) as (app, pilot):
        await pilot.press("question_mark")
        await _settle(app, pilot)
        assert "↑ ↓ for the rest" in _on_screen(app)
        assert "have not aired yet" not in _on_screen(app), "test premise: it fits"
        await pilot.press("end")
        await pilot.wait_for_animation()
        assert "have not aired yet" in _on_screen(app)


async def test_the_digits_count_the_shelves_you_can_see(library):
    async with _running(library) as (app, pilot):
        shelves = app.screen._shelves()
        assert 1 < len(shelves) < 5, "test premise: a newcomer has empty shelves"
        for number, shelf in enumerate(shelves, 1):
            await pilot.press(str(number))
            assert app.focused is shelf
        await pilot.press("5")
        assert app.focused is shelves[-1], "there is no fifth"


async def test_episodes_that_have_aired_are_listed_before_a_source_answers(library):
    """Nine episodes in and with no announced total, it listed one."""
    show = Anime(id=AnimeId(anilist=1), title=Title(romaji="Weekly"), status=Status.RELEASING,
                 next_airing_episode=10, next_airing_at=NOW + timedelta(days=2))
    screen = DetailScreen(show)
    assert screen._known_episodes() == 9


async def test_ctrl_p_finds_a_show_you_are_watching(library):
    await library.mark_watched(_anime(7, "Bocchi the Rock", eps=12), 4)
    async with _running(library) as (app, pilot):
        await pilot.press("ctrl+p")
        await pilot.pause()
        await pilot.press(*"bocchi")
        await pilot.pause(0.5)
        await _settle(app, pilot)
        shown = _on_screen(app)
        assert "Bocchi the Rock" in shown and "Episode 5 is ready" in shown
        await pilot.press("enter")
        await _settle(app, pilot)
        assert isinstance(app.screen, DetailScreen)
        assert app.screen.anime.title.preferred == "Bocchi the Rock"


async def test_ctrl_p_lists_what_the_keys_do_and_nothing_from_the_framework(library):
    async with _running(library, size=(120, 90)) as (app, pilot):
        await pilot.press("ctrl+p")
        await pilot.pause(0.5)
        await _settle(app, pilot)
        shown = _on_screen(app)
        assert "Undo the last mark or favourite" in shown and "Change the theme" in shown
        assert "Copy selected text" not in shown


class _Unreachable(_Metadata):
    down = True

    async def _ask(self, method, *args, **kwargs):
        if self.down:
            raise MetadataError("connection failed")
        return await method(*args, **kwargs)

    async def airing_schedule(self, start, end):
        return await self._ask(super().airing_schedule, start, end)

    async def trending(self, *, limit=30):
        return await self._ask(super().trending, limit=limit)

    async def seasonal(self, season, year):
        return await self._ask(super().seasonal, season, year)


async def test_with_no_connection_the_keys_work_and_the_screen_says_why(library):
    """It was a blank page whose `q` was typed into a search box nobody could
    see, so the first thing anime-sh did offline was refuse to close."""
    metadata = _Unreachable()
    async with _running(library, metadata=metadata) as (app, pilot):
        shown = _on_screen(app)
        assert "Can't reach AniList" in shown and "r tries again" in shown

        metadata.down = False
        await pilot.press("r")
        await _settle(app, pilot)
        assert app.focused.id == "trending"
        assert "Can't reach AniList" not in _on_screen(app)

    async with _running(library, metadata=_Unreachable()) as (app, pilot):
        await pilot.press("q")
        await pilot.pause()
        assert app._exit, "q did not quit"
