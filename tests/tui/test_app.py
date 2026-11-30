"""Headless TUI tests via Textual's Pilot — no real terminal needed.

Drives the app with fake services and asserts on the widget tree: home
populates, search-as-you-type swaps in results, and selecting an episode calls
playback. This is how the TUI is verified in CI.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from textual.widgets import Label, ListView, Static

from anime_sh.domain.events import PlaybackEvent
from anime_sh.domain.models import (
    Anime,
    AnimeId,
    Audio,
    FavoriteItem,
    Format,
    ListEntry,
    ResumeItem,
    SearchResult,
    SourceOption,
    Status,
    Title,
    WatchProgress,
)
from anime_sh.app.settings import SettingsService
from anime_sh.tui import AnimeShApp, TuiServices
from anime_sh.tui.cards import Shelf
from anime_sh.tui.screens.detail import DetailScreen
from anime_sh.tui.screens.sources import SourcesScreen
from anime_sh.tui.screens.watch_order import WatchOrderItem, WatchOrderScreen
from anime_sh.tui.widgets import SourceItem
from anime_sh.tui.screens.help import HelpScreen
from anime_sh.tui.screens.mylist import MyListScreen


def _anime(anilist, title, eps=12):
    return Anime(id=AnimeId(anilist=anilist), title=Title(romaji=title),
                 format=Format.TV, episode_count=eps, year=2023)


class FakeSearch:
    async def search(self, query, *, limit=25):
        return [SearchResult(anime=_anime(1, "Frieren")),
                SearchResult(anime=_anime(2, "Fruits Basket"))]


class FakeMetadata:
    name = "fake"
    async def trending(self, *, limit=20):
        return [_anime(10, "One Piece", eps=1100), _anime(11, "Bleach")]
    async def seasonal(self, season, year):
        return [_anime(20, "New Show", eps=12)]
    async def sequel(self, anime_id):
        return None
    async def relations(self, anime_id):
        return []


class FakeTracker:
    def __init__(self, entries=None):
        self.entries = entries or []
    async def fetch_list(self):
        return list(self.entries)


class FakeLibrary:
    def __init__(self):
        self.progress = []
        self.favorites_list = []
        self.continue_items = None  # None → the default single-show list
        self.marks = []

    async def mark_watched(self, anime, up_to, *, single=False):
        self.marks.append((anime.id, up_to))
        return [float(i) for i in range(1, int(up_to) + 1)]
    async def continue_watching(self, *, limit=20):
        if self.continue_items is not None:
            return list(self.continue_items)
        prog = WatchProgress(AnimeId(anilist=1), 5.0, 300, 1400,
                             datetime.now(timezone.utc))
        return [ResumeItem(anime=_anime(1, "Frieren"), progress=prog)]
    async def progress_for(self, anime_id):
        return list(self.progress)
    async def favorites(self):
        return list(self.favorites_list)


class FakePlayback:
    def __init__(self):
        self.played = []
        self.available = []
    async def play_and_track(self, anime, number, *, audio=None, source=None):
        self.played.append((anime.id.anilist, number))
    async def available_episodes(self, anime, *, audio=None, source=None):
        return list(self.available)
    async def list_sources(self, anime, *, audio=None):
        return []
    def set_on_event(self, cb):
        self.on_event = cb


def _make_app(tracker=None):
    playback = FakePlayback()
    services = TuiServices(
        search=FakeSearch(), metadata=FakeMetadata(),
        library=FakeLibrary(), playback=playback,
        aclose=_noop, tracker=tracker,
        # A throwaway config: opening Settings in a test must never write the
        # developer's real one.
        settings=SettingsService(Path(tempfile.mkdtemp()) / "config.toml"),
    )
    return AnimeShApp(services, theme="tokyo-night"), playback


async def _noop():
    return None


async def test_home_populates_trending_and_continue():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert len(app.query_one("#trending", Shelf).cards) == 2
        cont = app.query_one("#continue", Shelf)
        assert len(cont.cards) == 1
        # Regression: a populated Continue Watching shelf must be visible (it
        # used to stay hidden because the worker never re-showed it).
        assert cont.display is True
        assert app.query_one("#sec-continue").display is True
        assert len(app.query_one("#seasonal", Shelf).cards) == 1


async def test_clearing_search_restores_home_sections():
    # Regression: emptying the search box must hide results and bring the home
    # sections back — not leave stale matches on screen.
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        search = app.query_one("#search")
        search.focus()
        await pilot.press(*"frieren")
        await pilot.pause(0.5)
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert app.query_one("#results", Shelf).display is True
        # Clear the box.
        search.value = ""
        await pilot.pause()
        assert app.query_one("#results", Shelf).display is False
        assert app.query_one("#trending").display is True


async def test_caught_up_show_is_dimmed_with_countdown():
    from datetime import timedelta
    from anime_sh.domain.models import Status

    class AiringMeta(FakeMetadata):
        async def get(self, anime_id):
            # Ep 6 airs in 2 days; 5 aired.
            return Anime(
                id=anime_id, title=Title(romaji="Frieren"), format=Format.TV,
                status=Status.RELEASING, next_airing_episode=6,
                next_airing_at=datetime.now(timezone.utc) + timedelta(days=2),
            )

    class CaughtUpLibrary(FakeLibrary):
        async def continue_watching(self, *, limit=20):
            # Finished ep 5 (the latest aired); ep 6 not out yet → caught up.
            prog = WatchProgress(AnimeId(anilist=1), 5.0, 1400, 1400,
                                 datetime.now(timezone.utc), completed=True)
            return [ResumeItem(anime=_anime(1, "Frieren"), progress=prog)]

    playback = FakePlayback()
    services = TuiServices(search=FakeSearch(), metadata=AiringMeta(),
                           library=CaughtUpLibrary(), playback=playback, aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        cont = app.query_one("#continue", Shelf)
        assert len(cont.cards) == 1
        # Caught up and waiting: the card's caption is the countdown to the next
        # episode, not a resume position. A row used to carry this as a `dim`
        # flag; under a poster the state *is* the caption, so that is what is
        # checked — and it is the line a reader actually sees.
        caption = cont.cards[0].caption
        assert caption.startswith("ep 6 "), (
            f"a caught-up show should count down to ep 6, not say {caption!r}"
        )
        assert cont.cards[0].fraction == 0.0, "nothing to resume, so no bar"


async def test_favorites_section_shows_when_present_else_hidden():
    playback = FakePlayback()
    library = FakeLibrary()
    library.favorites_list = [FavoriteItem(anime=_anime(3, "Bocchi"),
                                           added_at=datetime.now(timezone.utc))]
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=playback, aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        favs = app.query_one("#favorites", Shelf)
        assert len(favs.cards) == 1 and favs.display is True


async def test_my_list_screen_groups_entries():
    entries = [
        ListEntry(anime=_anime(1, "Now"), status="CURRENT", progress=5, score=8.0),
        ListEntry(anime=_anime(2, "Todo"), status="PLANNING", progress=0),
    ]
    app, _ = _make_app(tracker=FakeTracker(entries))
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.press("l")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, MyListScreen)
        # Both entries rendered across the grouped lists.
        total = sum(len(lv) for lv in app.screen.query(ListView))
        assert total == 2


async def test_my_list_arrows_walk_through_every_group():
    """Focus starts on the first row, and Down runs off one group into the next."""
    entries = [
        ListEntry(anime=_anime(1, "Now"), status="CURRENT", progress=5, score=8.0),
        ListEntry(anime=_anime(2, "Next"), status="CURRENT", progress=1),
        ListEntry(anime=_anime(3, "Todo"), status="PLANNING", progress=0),
    ]
    app, _ = _make_app(tracker=FakeTracker(entries))
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.press("l")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        groups = list(app.screen.query(ListView))
        assert app.focused is groups[0] and groups[0].index == 0
        await pilot.press("down", "down")
        await pilot.pause()
        assert app.focused is groups[1] and groups[1].index == 0
        await pilot.press("up")
        await pilot.pause()
        assert app.focused is groups[0] and groups[0].index == 1


async def test_my_list_warns_without_tracker():
    app, _ = _make_app(tracker=None)
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.press("l")
        await pilot.pause()
        assert not isinstance(app.screen, MyListScreen)  # stays home; just a toast


async def test_help_overlay_opens_on_question_mark():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        # Home focuses a browse list by default, so `?` opens help immediately.
        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        await pilot.press("escape")  # any key dismisses
        await pilot.pause()
        assert not isinstance(app.screen, HelpScreen)


async def test_search_shows_results_and_hides_home():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        app.query_one("#search").focus()
        await pilot.press(*"frieren")
        await pilot.pause(0.5)  # let the debounce timer + worker run
        await app.workers.wait_for_complete()
        await pilot.pause()
        results = app.query_one("#results", Shelf)
        assert results.display is True
        assert len(results.cards) == 2
        assert app.query_one("#trending").display is False


async def test_home_refreshes_continue_watching_on_resume():
    # Watching a show then pressing Esc back to Home must re-query the library —
    # otherwise Continue Watching keeps showing the launch-time state.
    library = FakeLibrary()
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=FakePlayback(), aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert len(app.query_one("#continue", Shelf).cards) == 1
        # Simulate the library changing while a detail screen is open.
        now = datetime.now(timezone.utc)
        library.continue_items = [
            ResumeItem(anime=_anime(2, "Bocchi"),
                       progress=WatchProgress(AnimeId(anilist=2), 3.0, 300, 1400, now)),
            ResumeItem(anime=_anime(1, "Frieren"),
                       progress=WatchProgress(AnimeId(anilist=1), 5.0, 300, 1400, now)),
        ]
        await app.push_screen(DetailScreen(_anime(1, "Frieren")))
        await pilot.pause()
        await app.pop_screen()  # Esc back to Home → should refresh
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        cont = app.query_one("#continue", Shelf)
        assert len(cont.cards) == 2  # re-queried, now shows both
        assert cont.cards[0].anime.title.preferred == "Bocchi"


async def test_selecting_item_opens_detail():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        # Navigate: select the continue-watching card -> DetailScreen.
        cont = app.query_one("#continue", Shelf)
        cont.focus()
        cont.index = 0
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, DetailScreen)
        assert app.screen.anime.title.preferred == "Frieren"


async def test_source_picker_keeps_the_provider_selected_by_the_user():
    app, playback = _make_app()
    choices = [
        SourceOption("hianime", "correct-1", "Long Series Title", 12, Audio.SUB, 1.0),
        SourceOption("anikoto", "mini-1", "Long Series [Mini]", 4, Audio.SUB, 0.82),
    ]

    async def list_sources(anime, *, audio=None):
        return choices

    playback.list_sources = list_sources
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await app.push_screen(SourcesScreen(_anime(42, "Long Series Title")))
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert isinstance(app.screen, SourcesScreen)
        rows = app.screen.query_one("#sources", ListView).children
        assert len(rows) == 2 and all(isinstance(row, SourceItem) for row in rows)
        await pilot.press("down", "enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, DetailScreen)
        assert app.screen.source.provider == "anikoto"


async def test_detail_order_key_lists_relations_and_opens_selected_title():
    from anime_sh.domain.models import Format

    class FranchiseMetadata(FakeMetadata):
        async def relations(self, anime_id):
            return [
                ("SEQUEL", _anime(3, "Third Season")),
                ("PREQUEL", _anime(1, "First Season")),
                ("SIDE_STORY", Anime(
                    id=AnimeId(anilist=4), title=Title(romaji="Franchise Movie"),
                    format=Format.MOVIE, year=2021,
                )),
            ]

    app = AnimeShApp(TuiServices(
        search=FakeSearch(), metadata=FranchiseMetadata(),
        library=FakeLibrary(), playback=FakePlayback(), aclose=_noop,
    ), theme="tokyo-night")
    current = _anime(2, "Second Season")
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        detail = DetailScreen(current)
        await app.push_screen(detail)
        await pilot.pause()
        await pilot.press("o")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        assert isinstance(app.screen, WatchOrderScreen)
        rows = app.screen.query_one("#watch-order-list", ListView).children
        assert all(isinstance(row, WatchOrderItem) for row in rows)
        assert [row.relation for row in rows] == [
            "Before this", "Current", "After this", "Related · side story",
        ]
        assert [row.anime.title.preferred for row in rows] == [
            "First Season", "Second Season", "Third Season", "Franchise Movie",
        ]
        # Choosing a related entry routes through source selection for that title.
        rows[0].parent.index = 0
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert isinstance(app.screen, DetailScreen)
        assert app.screen.anime.title.preferred == "First Season"


async def test_selecting_episode_triggers_playback():
    app, playback = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(_anime(1, "Frieren", eps=3))
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        episodes = detail.query_one("#episodes", ListView)
        assert len(episodes) == 3
        episodes.focus()
        episodes.index = 1
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert playback.played == [(1, 2.0)]


async def test_episode_marks_and_next_up_cursor():
    # Ep 1 watched, ep 2 half-watched: list shows ✓ / ▸ 50% and the cursor
    # lands on the in-progress episode.
    playback = FakePlayback()
    library = FakeLibrary()
    now = datetime.now(timezone.utc)
    library.progress = [
        WatchProgress(AnimeId(anilist=1), 1.0, 1400, 1400, now, completed=True),
        WatchProgress(AnimeId(anilist=1), 2.0, 700, 1400, now, completed=False),
    ]
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=playback, aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(_anime(1, "Frieren", eps=3))
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        episodes = detail.query_one("#episodes", ListView)
        items = list(episodes.children)
        assert [it.watched for it in items] == [True, False, False]
        assert [it.progress_pct for it in items] == [None, 50, None]
        assert episodes.index == 1  # next up = the in-progress episode
        # The call-to-action points at resuming the in-progress episode.
        action = str(detail.query_one("#detail-action").render())
        assert "resume episode 2" in action.lower()


async def test_synced_progress_marks_all_earlier_episodes():
    # The AniList-sync bug: pulling a list writes one "watched up to episode 6"
    # row per show. That must light up episodes 1-6 as ✓ (linear watching), not
    # leave 1-5 blank — and the overall bar must read 6/12.
    playback = FakePlayback()
    library = FakeLibrary()
    now = datetime.now(timezone.utc)
    library.progress = [
        WatchProgress(AnimeId(anilist=1), 6.0, 0, 0, now, completed=True),
    ]
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=playback, aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(_anime(1, "Frieren", eps=12))
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        items = list(detail.query_one("#episodes", ListView).children)
        assert [it.watched for it in items[:6]] == [True] * 6
        assert [it.watched for it in items[6:]] == [False] * 6
        assert items[6].is_next  # cursor target: first unwatched
        assert "6 of 12 watched" in str(detail.query_one("#detail-progress").render())


async def test_detail_refreshes_marks_after_playing():
    # The reported bug: watched ✓ marks didn't update until the screen was
    # re-opened. Playing an episode now refreshes the list in place.
    library = FakeLibrary()

    class MarkingPlayback(FakePlayback):
        async def play_and_track(self, anime, number, *, audio=None, source=None):
            self.played.append((anime.id.anilist, number))
            library.progress.append(
                WatchProgress(anime.id, number, 1400, 1400,
                              datetime.now(timezone.utc), completed=True))

    playback = MarkingPlayback()
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=playback, aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(_anime(1, "Frieren", eps=3))
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        episodes = detail.query_one("#episodes", ListView)
        assert [it.watched for it in episodes.children] == [False, False, False]
        episodes.focus()
        episodes.index = 0
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert playback.played == [(1, 1.0)]
        # Episode 1's ✓ appears without re-opening the screen.
        assert detail.query_one("#episodes", ListView).children[0].watched is True


async def test_marks_refresh_live_on_playback_event():
    # An episode finishing mid auto-next fires a playback status event. The
    # detail screen must update its ✓ marks live off that event, not only when
    # the whole auto-next run ends (the reported "have to esc and re-enter" bug).
    library = FakeLibrary()
    now = datetime.now(timezone.utc)
    library.progress = [
        WatchProgress(AnimeId(anilist=1), 1.0, 1400, 1400, now, completed=True),
    ]
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=FakePlayback(), aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(_anime(1, "Frieren", eps=3))
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        items = detail.query_one("#episodes", ListView).children
        assert [it.watched for it in items] == [True, False, False]
        # Episode 2 completes during auto-next → a playback event fires.
        library.progress.append(
            WatchProgress(AnimeId(anilist=1), 2.0, 1400, 1400, now, completed=True))
        app._on_playback_event(PlaybackEvent("Next episode: 3/3", "next_episode", 3))
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        items = detail.query_one("#episodes", ListView).children
        assert [it.watched for it in items] == [True, True, False]  # ep 2 now ✓, live


async def test_resume_pin_advances_after_you_finish_it():
    # Opened from Continue Watching with a pinned "resume episode 2". Once you
    # finish ep 2, the cursor + call-to-action must roll on to ep 3 — not stay
    # stuck on the episode you just completed.
    library = FakeLibrary()
    now = datetime.now(timezone.utc)
    library.progress = [
        WatchProgress(AnimeId(anilist=1), 1.0, 1400, 1400, now, completed=True),
    ]
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=FakePlayback(), aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(_anime(1, "Frieren", eps=5), resume_episode=2.0)
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        episodes = detail.query_one("#episodes", ListView)
        assert episodes.index == 1  # cursor on the pinned resume episode (ep 2)
        # Finish episode 2 → a playback event fires; the action line rolls on to ep 3.
        library.progress.append(
            WatchProgress(AnimeId(anilist=1), 2.0, 1400, 1400, now, completed=True))
        app._on_playback_event(PlaybackEvent("Next episode: 3/5", "next_episode", 3))
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        # The call to action rolls on to ep 3, but the cursor stays on the
        # episode you chose while playback is running (TUI-02); it moves on
        # when the run ends and the list is repainted for good.
        assert episodes.index == 1
        assert "play episode 3" in str(
            detail.query_one("#detail-action").render()).lower()


async def test_episode_list_not_doubled_by_concurrent_renders():
    # Regression: when a series auto-completes, the play/marks/episodes workers
    # all re-render the episode list at once. Concurrent clear+append used to
    # interleave and double the list (Ep 1-12 shown twice). Renders serialize now.
    import asyncio as _asyncio

    app, _ = _make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(_anime(1, "Frieren", eps=3))
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        nums = [1.0, 2.0, 3.0]
        await _asyncio.gather(*(detail._render_episodes(nums) for _ in range(5)))
        await pilot.pause()
        assert len(detail.query_one("#episodes", ListView)) == 3  # not 15


async def test_unlisted_episodes_stay_listed_and_are_tried_anyway():
    # Planned 3 eps, only 1-2 listed: the full season stays visible and the
    # missing one is marked unavailable. It has aired, though, so Enter tries
    # it (TUI-11) instead of refusing; truly unaired ones stay inert (see
    # test_availability).
    app, playback = _make_app()
    playback.available = [1.0, 2.0]
    async with app.run_test() as pilot:
        await pilot.pause()
        detail = DetailScreen(_anime(1, "Frieren", eps=3))
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        episodes = detail.query_one("#episodes", ListView)
        assert len(episodes) == 3  # not trimmed to the 2 available
        items = list(episodes.children)
        assert [it.available for it in items] == [True, True, False]
        assert "3/3" not in (detail.sub_title or "") and "2/3" in detail.sub_title
        episodes.focus()
        episodes.index = 2  # the unavailable one
        await pilot.press("enter")
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        assert playback.played == [(1, 3.0)]  # aired, just unlisted: tried


async def test_home_survives_a_failing_library():
    """A database error must not take the whole TUI down.

    Continue Watching ran unguarded in its worker, so a momentarily locked or
    damaged database raised straight out of it and crashed the app on launch
    with a traceback. It should degrade to a warning and leave the rest usable.
    """
    app, _ = _make_app()

    async def boom(*a, **k):
        raise RuntimeError("database is locked")

    app.services.library.continue_watching = boom
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        # Still alive, and the sections that don't depend on it still rendered.
        assert app.is_running
        assert len(app.query_one("#trending", Shelf).cards) == 2


def test_aired_episode_is_not_mislabeled_as_future():
    now = datetime.now(timezone.utc)
    show = Anime(
        id=AnimeId(anilist=77),
        title=Title(romaji="The Exiled Heavy Knight"),
        status=Status.RELEASING,
        episode_count=24,
        next_airing_episode=18,
        next_airing_at=now + timedelta(days=7),
    )
    label = DetailScreen(show)._unavailable_label(17)
    assert "aired" in label
    assert "not on this source" in label
    assert "not aired yet" not in label


async def test_source_without_the_pinned_episode_does_not_offer_it():
    """Reproduces the reported screen: a 12-episode season opened on a source
    that only carries 4.

    The resume pin skipped the availability check, so the screen offered
    "Play Episode 5 · up next" and parked the cursor there while the list below
    marked episode 5 unavailable — pressing Enter could only fail. The missing
    episodes were also labelled "not aired yet" on a season that finished airing
    in 2025; the real reason is the source, and switching source fixes it.
    """
    from anime_sh.tui.widgets import EpisodeItem

    now = datetime.now(timezone.utc)
    library = FakeLibrary()
    library.progress = [
        WatchProgress(AnimeId(anilist=1), float(n), 1400, 1400, now, completed=True)
        for n in range(1, 5)
    ]
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=FakePlayback(), aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        # A finished 12-episode season, pinned to episode 5 by Continue Watching.
        show = _anime(1, "Bumpkin", eps=12)
        detail = DetailScreen(show, resume_episode=5.0)
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

        # The source carries only episodes 1-4.
        await detail._render_episodes([float(n) for n in range(1, 13)],
                                      available={1.0, 2.0, 3.0, 4.0})
        await pilot.pause()

        text = str(detail.query_one("#detail-action", Static).render())
        assert "Play Episode 5" not in text, "offered an episode this source lacks"
        assert "no further episodes" in text.lower()

        # And the unavailable episodes blame the source, not the airing schedule.
        items = list(detail.query_one("#episodes", ListView).children)
        ep5 = [i for i in items if isinstance(i, EpisodeItem) and i.number == 5.0][0]
        assert "not aired yet" not in str(ep5.query_one(Label).render())


async def test_the_show_you_just_watched_leads_continue_watching():
    """Finished ep 3 of Magic Repo Man and it sat sixth, behind five shows
    paused at 1–68% weeks ago; the hero was one of those. The library returns
    the most recently played show first, and that one now leads; the rest keep
    the part-watched-first order."""
    library = FakeLibrary()
    now = datetime.now(timezone.utc)
    library.continue_items = [
        ResumeItem(anime=_anime(3, "Magic Repo Man", eps=6),
                   progress=WatchProgress(AnimeId(anilist=3), 3.0, 1371, 1371, now,
                                          completed=True)),
        ResumeItem(anime=_anime(4, "Ready Show", eps=12),
                   progress=WatchProgress(AnimeId(anilist=4), 2.0, 1400, 1400, now,
                                          completed=True)),
        ResumeItem(anime=_anime(5, "Chitose", eps=11),
                   progress=WatchProgress(AnimeId(anilist=5), 1.0, 14, 1400, now)),
    ]
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=FakePlayback(), aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        titles = [c.anime.title.preferred for c in app.query_one("#continue", Shelf).cards]
        assert titles == ["Magic Repo Man", "Chitose", "Ready Show"]


async def test_caught_up_shows_wait_at_the_back_until_their_next_episode_airs():
    """Caught up on Magic Repo Man (ep 3 of an airing show, ep 4 not out) and it
    still led the shelf, because it was the last show played. A show with
    nothing to play now waits at the back, soonest next episode first; one
    whose next episode has aired is "ready" and rejoins the front."""
    from dataclasses import replace
    library = FakeLibrary()
    now = datetime.now(timezone.utc)

    def airing(aid, title, next_ep, delta):
        return replace(_anime(aid, title, eps=None), status=Status.RELEASING,
                       next_airing_episode=next_ep, next_airing_at=now + delta)

    def done(aid, ep):
        return WatchProgress(AnimeId(anilist=aid), ep, 1400, 1400, now, completed=True)

    library.continue_items = [
        ResumeItem(anime=airing(3, "Magic Repo Man", 4, timedelta(days=6)),
                   progress=done(3, 3.0)),
        ResumeItem(anime=airing(6, "Soon Show", 8, timedelta(days=2)),
                   progress=done(6, 7.0)),
        ResumeItem(anime=airing(7, "New Ep Show", 5, timedelta(days=5)),
                   progress=done(7, 3.0)),
        ResumeItem(anime=_anime(5, "Chitose", eps=11),
                   progress=WatchProgress(AnimeId(anilist=5), 1.0, 14, 1400, now)),
    ]
    services = TuiServices(search=FakeSearch(), metadata=FakeMetadata(),
                           library=library, playback=FakePlayback(), aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test() as pilot:
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        titles = [c.anime.title.preferred for c in app.query_one("#continue", Shelf).cards]
        assert titles == ["Chitose", "New Ep Show", "Soon Show", "Magic Repo Man"]


async def test_detail_lists_scheduled_episodes_when_the_total_is_unknown():
    """Magic Repo Man: AniList has no episode total but publishes eps 7–12;
    the source carries 1–6. All twelve belong on the list, the last six marked
    with when they air."""
    from datetime import timedelta
    from anime_sh.domain.models import Status

    soon = datetime.now(timezone.utc) + timedelta(hours=2)
    sched = tuple((n, soon + timedelta(days=7 * (n - 7))) for n in range(7, 13))

    class AiringMeta(FakeMetadata):
        async def get(self, anime_id):
            return Anime(id=anime_id,
                         title=Title(romaji='Kashita Maryoku wa "[Revo Barai]" de',
                                     english="Magic Repo Man"),
                         format=Format.TV, status=Status.RELEASING,
                         episode_count=None, next_airing_episode=7,
                         next_airing_at=soon, airing_schedule=sched)

    playback = FakePlayback()
    playback.available = [float(n) for n in range(1, 7)]
    services = TuiServices(search=FakeSearch(), metadata=AiringMeta(),
                           library=FakeLibrary(), playback=playback, aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause()
        start = Anime(id=AnimeId(anilist=1), title=Title(romaji="Magic Repo Man"),
                      format=Format.TV, status=Status.RELEASING)
        detail = DetailScreen(start)
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        items = list(detail.query_one("#episodes", ListView).children)
        assert [it.number for it in items] == [float(n) for n in range(1, 13)]
        assert all(it.available for it in items[:6])
        assert not any(it.available for it in items[6:])
        assert "airs in" in items[6].detail and "airs in" in items[11].detail
        # The romaji's brackets are text, not markup.
        from textual.markup import to_content
        assert "[Revo Barai]" in to_content(detail._header_text()).plain


async def test_an_unreleased_show_lists_nothing_playable():
    """Slime 4th Season Part 3 (2027): the sources matched the previous season,
    so the screen offered its 24 episodes and "start episode 1". Nothing has
    aired, so nothing may be offered, whatever a source claims."""
    from anime_sh.domain.models import Status

    class UpcomingMeta(FakeMetadata):
        async def get(self, anime_id):
            return Anime(id=anime_id,
                         title=Title(romaji="Tensei Shitara Slime Datta Ken 4th Season Part 3"),
                         format=Format.TV, status=Status.NOT_YET_RELEASED, year=2027)

    playback = FakePlayback()
    playback.available = [float(n) for n in range(1, 25)]  # the wrong season's list
    services = TuiServices(search=FakeSearch(), metadata=UpcomingMeta(),
                           library=FakeLibrary(), playback=playback, aclose=_noop)
    app = AnimeShApp(services, theme="tokyo-night")
    async with app.run_test(size=(160, 50)) as pilot:
        await pilot.pause()
        start = Anime(id=AnimeId(anilist=217331),
                      title=Title(romaji="Tensei Shitara Slime Datta Ken 4th Season Part 3"),
                      format=Format.TV, status=Status.NOT_YET_RELEASED, year=2027)
        detail = DetailScreen(start)
        await app.push_screen(detail)
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()
        items = list(detail.query_one("#episodes", ListView).children)
        assert len(items) <= 1
        assert not any(it.available for it in items)
        assert "not released" in items[0].detail
        action = str(detail.query_one("#detail-action", Static).render())
        assert "start episode" not in action and "not released" in action.lower()
        assert "24 episodes available" not in (detail.sub_title or "")
        await pilot.press("enter")
        await pilot.pause()
        assert playback.played == []
