"""Whatever you press, you can see what you are pointing at.

The panel at the top describes the card under the cursor, and Enter acts on it.
Page Down, End, the mouse wheel, a smaller window or your first favourite could
each leave that card outside the window, and then the screen described one show
while pointing at another. So these press things and look at where the cursor
is, rather than at which method moved it.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from textual import events
from textual._compositor import Compositor
from textual.widgets import Label, ListView

from anime_sh.app.settings import SettingsService
from anime_sh.domain.models import ListEntry, SearchResult
from anime_sh.tui import AnimeShApp, TuiServices
from anime_sh.tui.cards import Shelf
from anime_sh.tui.screens.detail import DetailScreen
from anime_sh.tui.screens.watch_order import WatchOrderScreen
from anime_sh.tui.widgets import EpisodeGrid

from .test_app import FakeMetadata, FakePlayback, FakeSearch, FakeTracker, _anime, _noop
from .test_first_minute import _running, _settle, library  # noqa: F401

SIZES = [(80, 24), (120, 30), (160, 50)]
KEYS = ("pagedown", "pagedown", "pagedown", "pageup", "end", "home", "G", "g",
        *["down"] * 6, "right", "right", *["up"] * 3, "tab", "shift+tab", "3", "1")


class _Metadata(FakeMetadata):
    async def trending(self, *, limit=20):
        return [_anime(100 + n, f"Popular {n}") for n in range(12)]

    async def seasonal(self, season, year):
        return [_anime(200 + n, f"New {n}") for n in range(12)]

    async def airing_schedule(self, start, end):
        return []


class _Search(FakeSearch):
    async def search(self, query, *, limit=25):
        return [SearchResult(anime=_anime(300 + n, f"Found {n}")) for n in range(40)]


def _cursor(app):
    """The card, the row or the episode the next Enter would act on."""
    focused = app.focused
    if isinstance(focused, EpisodeGrid):
        return focused.current
    if isinstance(focused, Shelf):
        return focused.cards[min(focused.index, len(focused.cards) - 1)]
    assert isinstance(focused, ListView), f"nothing selected: focus is on {focused!r}"
    return focused.highlighted_child


def _seen(app) -> bool:
    """Is all of it in the window, or as much as the window has room for?"""
    card, focused = _cursor(app), app.focused
    if isinstance(focused, EpisodeGrid):
        region, around = focused.cursor_region, focused.ancestors_with_self
    else:
        region, around = card.region, card.ancestors
    window = region
    for box in around:
        if box is app.screen:
            break
        window = window.intersection(box.region)
        region = region if box.region.height >= region.height else region.crop_size(
            (region.width, box.region.height))
    return window.height >= region.height > 0


async def _press_all(app, pilot, keys=KEYS):
    lost = []
    for n, key in enumerate(keys):
        await pilot.press(key)
        await _settle(app, pilot)
        if not _seen(app):
            lost.append(f"{n}:{key}")
    return lost


async def _fill(library):  # noqa: F811
    for n in range(1, 4):
        await library.mark_watched(_anime(n, f"Mine {n}"), 2)


@pytest.mark.parametrize("size", SIZES)
async def test_no_key_on_the_home_page_loses_the_cursor(library, size):  # noqa: F811
    await _fill(library)
    async with _running(library, size, _Metadata()) as (app, pilot):
        assert await _press_all(app, pilot) == []


@pytest.mark.parametrize("size", SIZES)
async def test_no_key_in_search_results_loses_the_cursor(library, size):  # noqa: F811
    async with _running(library, size, _Metadata()) as (app, pilot):
        app.services.search = _Search()
        await pilot.press("slash", *"found")
        await pilot.pause(0.4)
        await _settle(app, pilot)
        await pilot.press("enter")
        await _settle(app, pilot)
        assert app.focused.id == "results"
        assert await _press_all(app, pilot, KEYS[:-4]) == []


@pytest.mark.parametrize("size", SIZES)
async def test_no_key_in_a_long_episode_list_loses_the_cursor(library, size):  # noqa: F811
    async with _running(library, size, _Metadata()) as (app, pilot):
        await app.push_screen(DetailScreen(_anime(9, "Long Runner", eps=400)))
        await _settle(app, pilot)
        episodes = app.focused
        assert isinstance(episodes, EpisodeGrid)
        assert await _press_all(app, pilot, KEYS[:-4]) == []
        await pilot.press("end")
        await _settle(app, pilot)
        assert episodes.index == len(episodes.items) - 1
        await pilot.press("home")
        await _settle(app, pilot)
        assert episodes.index == 0


@pytest.mark.parametrize("size", SIZES)
async def test_my_list_is_one_list_to_every_key(size):
    entries = [ListEntry(anime=_anime(n + 100 * g, f"{status} {n}"), status=status, progress=0)
               for g, status in enumerate(("CURRENT", "PLANNING", "COMPLETED"))
               for n in range(1, 21)]
    app = AnimeShApp(TuiServices(
        search=FakeSearch(), metadata=_Metadata(), library=_NoLibrary(),
        playback=FakePlayback(), aclose=_noop, tracker=FakeTracker(entries),
    ), theme="tokyo-night")
    async with app.run_test(size=size) as pilot:
        await _settle(app, pilot)
        await pilot.press("l")
        await _settle(app, pilot)
        await _settle(app, pilot)
        groups = list(app.screen.query(ListView))
        assert await _press_all(app, pilot, KEYS[:-6]) == []
        await pilot.press("end")
        await _settle(app, pilot)
        assert app.focused is groups[-1] and _seen(app)
        await pilot.press("home")
        await _settle(app, pilot)
        assert app.focused is groups[0] and groups[0].index == 0 and _seen(app)


class _NoLibrary:
    async def continue_watching(self, *, limit=20):
        return []

    async def progress_for(self, anime_id):
        return []

    async def favorites(self):
        return []


async def test_your_first_favourite_does_not_move_the_card_you_are_on(library):  # noqa: F811
    async with _running(library, (120, 30), _Metadata()) as (app, pilot):
        await pilot.press("down", "right")
        await _settle(app, pilot)
        card = _cursor(app)
        before = card.region
        assert _seen(app)
        for _ in range(2):  # a shelf appears above it, and then goes again
            await pilot.press("f")
            await _settle(app, pilot)
            assert _cursor(app) is card and _seen(app)
            assert card.region == before, "it moved under your eyes"


async def test_the_cursor_goes_with_the_mouse_wheel(library):  # noqa: F811
    await _fill(library)
    async with _running(library, (120, 30), _Metadata()) as (app, pilot):
        started = _cursor(app)
        body = app.screen.query_one("#body")
        for turn in (events.MouseScrollDown, events.MouseScrollUp):
            for _ in range(12):
                x, y = body.region.center
                app.screen._forward_event(turn(
                    body, int(x), int(y), 0, 0, 0, False, False, False,
                    screen_x=int(x), screen_y=int(y)))
                await _settle(app, pilot)
                assert _cursor(app).region.intersection(body.region).height > 0
        assert _cursor(app) is started, "back at the top, back where you began"


async def test_a_click_selects_the_card_you_clicked_and_the_page_holds_still(library):  # noqa: F811
    await _fill(library)
    async with _running(library, (120, 44), _Metadata()) as (app, pilot):
        body = app.screen.query_one("#body")
        target = next(
            card for shelf in app.screen.query(Shelf) if shelf.display and shelf is not app.focused
            for card in shelf.cards[1:]
            if card.region.intersection(body.region).height > 1)
        was = target.region
        # By widget: a click by position alone reaches the shelf without saying
        # which card it was on, which a real one always does.
        spot = (2, target.region.intersection(body.region).y - was.y + 1)
        await pilot.click(target, offset=spot)
        await _settle(app, pilot)
        assert _cursor(app) is target and not isinstance(app.screen, DetailScreen)
        assert target.region == was
        await pilot.click(target, offset=spot)
        await _settle(app, pilot)
        assert isinstance(app.screen, DetailScreen), "the second click opens it"


async def test_a_click_on_a_heading_leaves_the_arrow_keys_working(library):  # noqa: F811
    await _fill(library)
    async with _running(library, (120, 30), _Metadata()) as (app, pilot):
        heading = next(label for label in app.screen.query("#body Label").results(Label)
                       if label.display and label.region.height)
        await pilot.click(heading)
        await _settle(app, pilot)
        card = _cursor(app)
        await pilot.press("right")
        await _settle(app, pilot)
        assert _cursor(app) is not card and _seen(app)


async def test_a_smaller_window_still_shows_the_cursor(library):  # noqa: F811
    await _fill(library)
    async with _running(library, (160, 50), _Metadata()) as (app, pilot):
        await pilot.press("G", "right")
        await _settle(app, pilot)
        card = _cursor(app)
        for size in ((120, 30), (80, 24), (160, 50)):
            await pilot.resize_terminal(*size)
            await _settle(app, pilot)
            await _settle(app, pilot)
            assert _cursor(app) is card and _seen(app), size


@pytest.mark.parametrize("layout", ["grid", "list"])
async def test_a_smaller_window_still_shows_the_episode(library, layout, monkeypatch):  # noqa: F811
    monkeypatch.setattr(DetailScreen, "_configured_layout", staticmethod(lambda: layout))
    async with _running(library, (160, 50), _Metadata()) as (app, pilot):
        await app.push_screen(DetailScreen(_anime(9, "Long Runner", eps=60)))
        await _settle(app, pilot)
        await pilot.press("end")
        await _settle(app, pilot)
        episode = _cursor(app).number
        for size in ((120, 30), (80, 24), (80, 14), (160, 50), (80, 14)):
            await pilot.resize_terminal(*size)
            await _settle(app, pilot)
            await _settle(app, pilot)
            assert _cursor(app).number == episode == 60 and _seen(app), size


async def test_a_key_brings_back_the_episode_the_wheel_went_past(library):  # noqa: F811
    async with _running(library, (80, 24), _Metadata()) as (app, pilot):
        await app.push_screen(DetailScreen(_anime(9, "Long Runner", eps=200)))
        await _settle(app, pilot)
        episodes = app.focused
        for start, keys in (("home", ("up", "home", "pageup")),
                            ("end", ("down", "end", "pagedown"))):
            for key in keys:
                await pilot.press(start)
                await _settle(app, pilot)
                episodes.scroll_to(
                    y=episodes.max_scroll_y if start == "home" else 0, animate=False)
                await pilot.pause()
                assert not _seen(app)
                await pilot.press(key)
                await _settle(app, pilot)
                assert _seen(app), key


async def test_up_from_the_first_episode_goes_on_to_the_synopsis(library):  # noqa: F811
    """The window is too short for both, and only a mouse could reach it."""
    show = replace(_anime(9, "Long Story", eps=60), synopsis="A road to a far place. " * 40)
    async with _running(library, (60, 12), _Metadata()) as (app, pilot):
        await app.push_screen(DetailScreen(show))
        await _settle(app, pilot)
        page = app.screen.query_one("#detail-body")
        await pilot.press("end", "home")
        await _settle(app, pilot)
        assert _seen(app) and page.scroll_y, "there is not room for both here"
        for _ in range(4):
            await pilot.press("up")
            await _settle(app, pilot)
        assert page.scroll_y == 0
        await pilot.press("down")
        await _settle(app, pilot)
        assert _seen(app)


async def test_a_list_takes_the_room_there_is(library, tmp_path):  # noqa: F811
    """These two stopped at ten lines in any window: four of the ten themes, and
    half a screen of nothing below them."""
    async def relations(_id):
        return [("SEQUEL", _anime(50 + n, f"Sequel {n}")) for n in range(9)]

    async with _running(library, (120, 40), _Metadata()) as (app, pilot):
        app.services.settings = SettingsService(tmp_path / "config.toml")
        app.services.metadata.relations = relations
        await pilot.press("comma")
        await _settle(app, pilot)
        for name in ("settings-list", "watch-order-list"):
            rows = app.screen.query_one(f"#{name}", ListView)
            assert len(rows.children) >= 10
            assert all(row.region.height and row.region in rows.region
                       for row in rows.children), f"{name} hides some of its rows"
            await app.push_screen(WatchOrderScreen(_anime(9, "The Show")))
            await _settle(app, pilot)


@pytest.mark.parametrize("where", ["grid", "compact", "list", "mylist"])
async def test_an_arrow_key_does_not_lay_the_screen_out_again(where, library, monkeypatch):  # noqa: F811
    """The lag on a long show. Laying out is the cost that grows with the number
    of episodes, so it must not be part of moving the cursor by one."""
    monkeypatch.setattr(DetailScreen, "_configured_layout", staticmethod(lambda: where))
    entries = [ListEntry(anime=_anime(n, f"Planned {n}"), status="PLANNING", progress=0)
               for n in range(1, 61)]
    async with _running(library, (120, 30), _Metadata()) as (app, pilot):
        if where == "mylist":
            app.services.tracker = FakeTracker(entries)
            await pilot.press("l")
        else:
            await app.push_screen(DetailScreen(_anime(9, "Long Runner", eps=400)))
        for _ in range(2):
            await _settle(app, pilot)
        await pilot.press("down")
        await _settle(app, pilot)
        laid_out = []
        reflow = Compositor.reflow
        monkeypatch.setattr(Compositor, "reflow", lambda *args: (
            laid_out.append(1), reflow(*args))[1])
        before = _cursor(app)
        for key in ("down", "down", "up", *["right", "left"] * (where != "mylist")):
            await pilot.press(key)
            await _settle(app, pilot)
        assert _cursor(app) is not before and _seen(app)
        assert not laid_out, f"{len(laid_out)} full layouts for five steps"
