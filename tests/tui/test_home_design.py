"""The home screen's visual structure, asserted against a mounted screen.

These are the properties of the *rendered* composition — the ones no unit test
can see, and which stayed green through the whole of the previous redesign
being wrong. A hero over horizontal shelves of cover art lives or dies on three
of them:

* the shelves sit on a plate above the background, so they read as surfaces;
* a card reserves its full size before its cover lands, so nothing reflows;
* Tab walks shelves and nothing else, because the containers accept focus too.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from anime_sh.domain.models import (
    Anime,
    AnimeId,
    Format,
    Title,
    WatchProgress,
)
from anime_sh.tui import AnimeShApp, TuiServices
from anime_sh.tui.cards import CARD_COLS, CARD_ROWS, PosterCard, Shelf

from .test_app import FakePlayback, FakeSearch, ResumeItem, _noop
from .workers import wait_for_workers


def _anime(anilist: int, title: str, eps: int = 12) -> Anime:
    # A cover URL on every show: the shelves fetch one per card, and a fixture
    # without one would make the reserved-space tests pass by having nothing to
    # reserve space for.
    return Anime(id=AnimeId(anilist=anilist), title=Title(romaji=title),
                 format=Format.TV, episode_count=eps, year=2023,
                 cover_url=f"https://example.invalid/{anilist}.jpg")


# Deliberately lopsided: Continue Watching holds the long titles and This Season
# the short ones. Under a card a title is cut to fourteen cells either way, which
# is exactly the case where a layout that sizes itself to its content drifts.
_LONG = [
    "Rich Girl Caretaker: I'm Secretly the Caregiver of the Most Popular Girl",
    "The Duke's Son Claims He Won't Love Me Yet Showers Me with Adoration",
    "That Time I Got Reincarnated as a Slime Season 4",
    "Skeleton Knight in Another World Season 2",
]
_SHORT = ["BLACK TORCH", "Goodbye, Lara", "Sparks of Tomorrow", "Victoria"]


class _Library:
    async def continue_watching(self, *, limit=20):
        out = []
        for i, name in enumerate(_LONG, start=1):
            prog = WatchProgress(AnimeId(anilist=i), 3.0, 300, 1400,
                                 datetime.now(timezone.utc))
            out.append(ResumeItem(anime=_anime(i, name), progress=prog))
        return out

    async def progress_for(self, anime_id):
        return []

    async def favorites(self):
        return []


class _Metadata:
    name = "fake"

    async def trending(self, *, limit=20):
        return [_anime(90 + i, n) for i, n in enumerate(_SHORT)]

    async def seasonal(self, season, year):
        return [_anime(50 + i, n) for i, n in enumerate(_SHORT)]

    async def sequel(self, anime_id):
        return None


def _app() -> AnimeShApp:
    services = TuiServices(search=FakeSearch(), metadata=_Metadata(),
                           library=_Library(), playback=FakePlayback(),
                           aclose=_noop)
    return AnimeShApp(services, theme="tokyo-night")


async def _settle(app, pilot) -> None:
    """Let the screen finish. Covers arrive from a worker and the hero repaints
    one refresh behind focus, so a single pause reads a screen still moving."""
    await pilot.pause()
    await wait_for_workers(app)
    for _ in range(4):
        await pilot.pause()


async def test_the_shelves_sit_on_a_plate_above_the_background():
    """Depth comes from background tiers, not from boxes — a border costs two
    terminal rows per shelf to say what a shade already says.

    The stylesheet once set `Screen` to `$surface`, the *middle* tier, which
    left nowhere to go up: shelves and background were one colour and the screen
    read as a flat wall. Asserted as "these differ", not as a hex value, so a
    theme change cannot break it.
    """
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        base = app.screen.styles.background
        plate = app.screen.query_one("#continue", Shelf).styles.background

        assert plate != base, "the shelves sit on the same colour as the background"
        assert plate.a, "a transparent plate is no plate at all"


async def test_every_card_is_the_same_size():
    """A shelf is a grid, and a grid with one odd cell in it is not one.

    A card's size is fixed rather than derived from its content for exactly this
    reason: the titles differ in length by a factor of five, and a card that
    sized itself would make each shelf a ragged row of differently-shaped
    rectangles.
    """
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        sizes = {
            (c.content_region.width, c.content_region.height)
            for c in app.screen.query(PosterCard)
            if c.display and c.content_region.width
        }
        assert sizes, "test premise: no card was laid out"
        assert len(sizes) == 1, f"cards came out at different sizes: {sizes}"
        width, height = sizes.pop()
        assert width == CARD_COLS, f"a card is {width} cells, not {CARD_COLS}"
        assert height == CARD_ROWS, (
            f"a card has {height} rows to draw {CARD_ROWS} in — the bottom one "
            f"is its state caption, and it is being clipped"
        )


async def test_a_card_reserves_its_full_height_before_its_cover_arrives():
    """Nothing may move when a poster lands.

    Covers arrive one HTTPS round trip at a time, so a card that grew to fit its
    art would shunt every shelf below it down the screen a dozen times on
    launch. The placeholder is the exact size the art will be — which is the
    whole reason it exists rather than the card simply being left blank.
    """
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        card = next(c for c in app.screen.query(PosterCard) if c.display)
        before = card.content_region.height

        card.set_cover(None)  # a cover that failed: must change nothing
        await pilot.pause()
        assert card.content_region.height == before

        # And a real one. Rendering is Pillow's job and may be unavailable; what
        # is asserted is the height, which must hold either way.
        card.set_cover(_PNG)
        await pilot.pause()
        assert card.content_region.height == before, (
            "the card changed height when its cover landed"
        )


#: The smallest valid PNG: 1x1, black. Enough for `render_cover` to accept.
_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000a49444154789c6300010000050001"
    "0d0a2db40000000049454e44ae426082"
)


async def test_the_selected_card_is_the_only_one_marked():
    """With eleven posters visible there is no "the middle one is selected"
    convention to lean on, so selection is drawn — and drawn once."""
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        shelf = app.screen.query_one("#continue", Shelf)
        marked = [c for c in shelf.cards if c.selected]
        assert len(marked) == 1, f"{len(marked)} cards claim to be selected"
        assert marked[0] is shelf.cards[shelf.index]


async def test_the_hero_describes_the_card_under_the_cursor():
    """The whole argument for a hero: detail for one show, the one you point at.

    Without this the screen is a wall of posters with a permanently stale panel
    over it, which is worse than no panel.
    """
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        shelf = app.screen.query_one("#continue", Shelf)
        assert len(shelf.cards) > 1, "test premise: one card cannot show movement"

        await pilot.press("right")
        await pilot.pause()
        wanted = shelf.cards[shelf.index].anime
        hero = str(app.screen.query_one("#hero-text").render())
        # The first word of the title, because the hero wraps and cuts it.
        head = wanted.title.preferred.split()[0]
        assert head in hero, (
            f"the hero does not mention {head!r}; it is still on another show"
        )


async def test_tab_moves_between_shelves_and_nowhere_else():
    """Both the README and the `?` sheet say Tab means "next shelf", and
    Textual's default focus chain does not do that.

    Left alone it walks every focusable widget, which on this screen includes
    `#body` — a scroll container that accepts focus, draws no cursor, and turns
    the arrow keys into panel scrolling.
    """
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)

        seen = []
        for _ in range(6):
            await pilot.press("tab")
            await pilot.pause()
            seen.append(app.focused)

        assert all(isinstance(w, Shelf) for w in seen), (
            "Tab landed on something that is not a shelf: "
            + ", ".join(f"#{w.id}" if w is not None else "nothing" for w in seen)
        )
        assert "body" not in [w.id for w in seen], "Tab reached the scroll container"


async def test_tab_wraps_round_rather_than_stopping():
    """A cycle that dead-ends at the last shelf makes the key feel broken."""
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        first = app.focused.id
        seen = set()
        for _ in range(8):
            await pilot.press("tab")
            await pilot.pause()
            seen.add(app.focused.id)
        assert first in seen, "Tab never came back round to where it started"


async def test_shift_tab_goes_the_other_way():
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        start = app.focused.id
        await pilot.press("tab")
        await pilot.pause()
        await pilot.press("shift+tab")
        await pilot.pause()
        assert app.focused.id == start


async def test_down_and_up_move_between_shelves():
    """`HorizontalScroll` inherits bindings for both and would swallow them to
    scroll vertically — in a container exactly one card tall, so the key did
    nothing at all and never reached the screen."""
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        start = app.focused.id
        await pilot.press("down")
        await pilot.pause()
        assert app.focused.id != start, "down did not leave the shelf"
        await pilot.press("up")
        await pilot.pause()
        assert app.focused.id == start, "up did not come back"


async def test_tab_skips_a_shelf_with_nothing_in_it():
    """Favourites stays empty until you star something, and searching hides the
    browse shelves. Landing on either is landing nowhere."""
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        empty = [s.id for s in app.screen.query(Shelf)
                 if not s.cards or not s.display]
        assert empty, "test premise: no empty or hidden shelf to skip"

        for _ in range(6):
            await pilot.press("tab")
            await pilot.pause()
            assert app.focused.id not in empty, (
                f"Tab stopped on #{app.focused.id}, which has no cards"
            )


async def test_a_toast_does_not_land_where_a_shelf_is_heading():
    """Textual docks notifications bottom-*right*, which is the end of a shelf
    you are scrolling towards — a shelf runs left to right, so the right-hand
    edge is where the next posters appear from. A toast is 60 cells wide and sits
    there for five seconds.

    Asserted on the computed style rather than by screenshotting a toast:
    notifications are not mounted at all in headless mode, so a rendered check
    here would pass whether or not the rule applied.
    """
    from textual.widgets._toast import ToastRack

    from .test_app import _make_app

    app, _ = _make_app()
    async with app.run_test(size=(190, 50)) as pilot:
        await pilot.pause()
        rack = ToastRack()
        await app.screen.mount(rack)
        await pilot.pause()
        assert rack.styles.align_horizontal == "left", (
            "toasts are back on the right, over the end of a shelf"
        )
        assert rack.styles.align_vertical == "bottom"


async def test_a_shelf_that_could_not_load_says_so_instead_of_going_blank():
    """The day AniList disabled its own public API, This Season and Trending
    went empty: a heading with no count above blank space. The failure *was*
    announced — once, in a toast, which is gone by the time anyone looks — and
    an empty "Trending" reads as "nothing is trending", not as "we could not
    reach AniList".
    """
    from textual.widgets import Label

    from .test_app import _make_app

    class _Down:
        name = "down"
        async def trending(self, *, limit=30):
            raise RuntimeError("The AniList API has been temporarily disabled")
        async def seasonal(self, season, year):
            raise RuntimeError("The AniList API has been temporarily disabled")
        async def get(self, *a, **k):
            return None

    app, _ = _make_app()
    app.services.metadata = _Down()
    async with app.run_test(size=(150, 40)) as pilot:
        await pilot.pause()
        await wait_for_workers(app)
        await pilot.pause()

        for sec, lst in (("#sec-trending", "#trending"),
                         ("#sec-seasonal", "#seasonal")):
            heading = str(app.screen.query_one(sec, Label).content)
            assert "unavailable" in heading, f"{sec} is silently blank: {heading!r}"
            assert app.screen.query_one(lst).display is False, (
                f"{lst} left an empty plate on screen"
            )


async def test_every_card_has_its_title_not_only_the_selected_one():
    """Each card paints its caption on mount; selection must not be what draws it."""
    app = _app()
    async with app.run_test(size=(200, 50)) as pilot:
        await _settle(app, pilot)
        cards = [c for c in app.screen.query(PosterCard) if c.display and not c.selected]
        assert cards, "test premise: no unselected card"
        for c in cards:
            meta = c.query_one(".card-meta")
            text = "".join(line.text for line in meta.render_lines(meta.region.reset_offset))
            assert c.anime.title.preferred[:4] in text, f"card {c.anime.title.preferred!r} has no title"


SIZES = [(80, 24), (100, 30), (110, 32), (120, 30), (120, 34), (130, 36),
         (150, 42), (190, 50), (230, 60)]


@pytest.mark.parametrize("dense", [False, True], ids=["comfortable", "compact"])
@pytest.mark.parametrize("size", SIZES, ids=[f"{w}x{h}" for w, h in SIZES])
async def test_a_short_window_shrinks_the_hero_before_it_hides_a_card(size, dense):
    """The first shelf is always whole on screen, captions included.

    The hero was sized from its poster alone, so at 110x32 (a little over a
    default Windows Terminal) it took fifteen rows and pushed the first
    shelf's titles and progress under the action bar. It now gets what one
    whole shelf leaves, its poster and text shrinking to match.
    """
    from anime_sh.tui.cards import PosterCard
    from anime_sh.tui.screens.home import HomeScreen

    app = _app()
    async with app.run_test(size=size) as pilot:
        await _settle(app, pilot)
        home = app.screen
        assert isinstance(home, HomeScreen)
        # Set either way: the screen reads the density from the real config.
        home.apply_setting("ui.density", "compact" if dense else "comfortable")
        # A move and back paints the hero for the card under the cursor.
        await pilot.press("right", "left")
        await _settle(app, pilot)
        body = home.query_one("#body")
        card = next(c for c in home.query(PosterCard) if c.display)
        assert card.region.bottom <= body.region.bottom, (size, card.region, body.region)

        hero = home.query_one("#hero")
        if hero.display:
            text = home.query_one("#hero-text")
            printed = str(text.render()).splitlines()
            assert printed and card.anime.title.preferred.split()[0] in printed[0], printed
            assert len(printed) <= hero.content_region.height, (size, printed, hero.content_region)
            art = home.query_one("#hero-art")
            assert art.region.bottom <= hero.region.bottom, (size, art.region, hero.region)
        if size[1] >= 30 and size[0] >= 100:
            # shrunk, not dropped: it is still the screen's focal point
            assert hero.display, size


async def test_opening_search_on_a_short_window_keeps_the_shelf_whole():
    """The search box takes a row; the hero gives it back rather than the shelf."""
    from anime_sh.tui.cards import PosterCard

    app = _app()
    async with app.run_test(size=(110, 32)) as pilot:
        await _settle(app, pilot)
        app.screen.apply_setting("ui.density", "comfortable")
        await _settle(app, pilot)
        before = app.screen.query_one("#hero").region.height
        await pilot.press("slash")
        await _settle(app, pilot)
        assert app.screen.query_one("#search").display
        assert app.screen.query_one("#hero").region.height < before
        body = app.screen.query_one("#body")
        card = next(c for c in app.screen.query(PosterCard) if c.display)
        assert card.region.bottom <= body.region.bottom, (card.region, body.region)
        await pilot.press("escape")
        await _settle(app, pilot)
        assert app.screen.query_one("#hero").region.height == before


def _png(w: int, h: int) -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 80, 120)).save(buf, "PNG")
    return buf.getvalue()


def _cells(markup: str) -> int:
    from textual.content import Content
    return max((Content.from_markup(line).cell_length
                for line in markup.splitlines()), default=0)


@pytest.mark.parametrize("size", [(180, 46), (209, 51), (250, 60)],
                         ids=["180x46", "209x51", "250x60"])
async def test_hero_columns_end_where_their_text_does(size):
    """No dead band between the hero's prose, its facts and its backdrop.

    At 209 columns the prose column was 68 cells for 53 cells of text and the
    facts column 30 for 19, and the backdrop stopped at a 72-cell cap: two
    empty strips across the top of the screen. Each text column is now as
    wide as what it prints, and the backdrop takes everything else.
    """
    app = _app()
    async with app.run_test(size=size) as pilot:
        await _settle(app, pilot)
        home = app.screen
        # The fakes have no banners; give the show in the hero one.
        home._paint_hero()
        home.__dict__.setdefault("_banners", {})[home._hero_id] = _png(400, 100)
        home._paint_hero()
        await _settle(app, pilot)
        hero, text = home.query_one("#hero"), home.query_one("#hero-text")
        facts, banner = home.query_one("#hero-facts"), home.query_one("#hero-banner")
        assert banner.display and facts.display, size
        assert text.content_region.width == _cells(str(text.content)), size
        assert facts.content_region.width == _cells(str(facts.content)), size
        assert banner.region.right == hero.content_region.right, (banner.region, hero.content_region)
        assert facts.region.right <= banner.region.x


@pytest.mark.parametrize("size", [(110, 32), (150, 42), (209, 51)],
                         ids=["110x32", "150x42", "209x51"])
async def test_top_and_action_bars_line_up_with_the_page(size):
    """The bars start and end on the same columns as the hero and shelves."""
    app = _app()
    async with app.run_test(size=size) as pilot:
        await _settle(app, pilot)
        home = app.screen
        hero = home.query_one("#hero")
        for bar in ("#topbar", "#actionbar"):
            r = home.query_one(bar).region
            assert (r.x, r.right) == (hero.region.x, hero.region.right), (bar, r, hero.region)


@pytest.mark.parametrize("dense", [False, True], ids=["comfortable", "compact"])
@pytest.mark.parametrize("size", [(209, 51), (190, 50), (250, 60)],
                         ids=["209x51", "190x50", "250x60"])
async def test_a_maximised_window_shows_two_whole_shelves(size, dense):
    """A maximised 1080p terminal (209x51) showed one shelf and a half: the
    hero took eighteen rows and the second shelf's posters ran under the
    action bar. Shrinking the hero to fit them read as cramped; the cards are
    smaller instead, so the hero keeps its full height beside two shelves."""
    from anime_sh.tui.cards import PosterCard, Shelf

    app = _app()
    async with app.run_test(size=size) as pilot:
        await _settle(app, pilot)
        home = app.screen
        home.apply_setting("ui.density", "compact" if dense else "comfortable")
        await pilot.press("right", "left")
        await _settle(app, pilot)
        body = home.query_one("#body")
        shelves = [s for s in home.query(Shelf) if s.display and s.cards][:2]
        assert len(shelves) == 2
        for shelf in shelves:
            card = next(c for c in shelf.query(PosterCard) if c.display)
            assert card.region.bottom <= body.region.bottom, (size, shelf.id, card.region, body.region)
        hero = home.query_one("#hero")
        assert hero.display
        if size == (209, 51):
            # The full-size hero in compact; comfortable spends two of its
            # rows on the blank lines between shelves.
            assert hero.region.height >= (18 if dense else 16), hero.region


async def test_a_show_without_a_banner_gets_no_stand_in():
    """No banner means no backdrop. The stand-in was the poster cropped to a
    wide strip, a zoomed-in slice of the same picture shown a few cells left;
    the prose takes the room instead."""
    app = _app()
    async with app.run_test(size=(209, 51)) as pilot:
        await _settle(app, pilot)
        home = app.screen
        home._paint_hero()
        home.__dict__.setdefault("_banners", {})[home._hero_id] = b""
        home._paint_hero()
        await _settle(app, pilot)
        assert not home.query_one("#hero-banner").display
        hero, facts = home.query_one("#hero"), home.query_one("#hero-facts")
        assert facts.region.right == hero.content_region.right


async def test_the_launch_cursor_stays_on_the_first_card_when_a_refill_reorders():
    """Continue watching fills twice at launch: from the local library, then
    again after the AniList sync, in a new order. The refill followed the
    show under the cursor to its new place, so the app opened on the eighth
    card. A cursor nobody has moved stays on the first card; one that has
    been moved still follows its show."""
    from anime_sh.tui.cards import Shelf
    from anime_sh.tui.shell import SECTIONS

    app = _app()
    async with app.run_test(size=(209, 51)) as pilot:
        await _settle(app, pilot)
        home = app.screen
        sec = next(s for s in SECTIONS if s.list_id == "#continue")
        shelf = home.query_one(sec.list_id, Shelf)
        built = [(c.anime, "x", None, 0.0) for c in shelf.cards]
        assert len(built) >= 3
        await home._fill_shelf(sec, built[1:] + built[:1])
        await _settle(app, pilot)
        assert shelf.index == 0
        shelf.index = 1
        moved = shelf.cards[1].anime.id.anilist
        await home._fill_shelf(sec, built[::-1])
        await _settle(app, pilot)
        assert shelf.cards[shelf.index].anime.id.anilist == moved


@pytest.mark.parametrize("size", [(209, 51), (190, 50), (150, 42), (120, 34)],
                         ids=["209x51", "190x50", "150x42", "120x34"])
async def test_the_page_has_even_margins(size):
    """At 209 columns 13 cards left seven cells over, which went into the
    page's margins: six empty columns on the left and eight on the right. The
    leftover is spread between the cards instead, one cell at a time, so both
    margins are the body's own."""
    from anime_sh.tui.cards import PosterCard, Shelf
    from anime_sh.tui.shell import SECTIONS

    app = _app()
    async with app.run_test(size=size) as pilot:
        await _settle(app, pilot)
        home = app.screen
        sec = next(s for s in SECTIONS if s.list_id == "#continue")
        shelf = home.query_one(sec.list_id, Shelf)
        # More cards than a row holds, so the row is full.
        built = [(c.anime, "x", None, 0.0) for c in shelf.cards] * 8
        await home._fill_shelf(sec, built)
        await _settle(app, pilot)
        cards = [c for c in shelf.query(PosterCard) if c.display]
        left = cards[0].region.x
        right = size[0] - max(c.region.right for c in cards
                              if c.region.right <= shelf.region.right)
        # Left: the body's padding and the strip's gutter. The right adds the
        # body's scrollbar and the last card's gap.
        assert left <= 3, (size, left, right)
        assert right - left <= 3, (size, left, right)
        hero = home.query_one("#hero")
        assert hero.region.x <= left
        # Any run of a row's worth of cards is the same width, so a scrolled
        # shelf never shows a sliver of the next poster.
        fit = sum(1 for c in cards if c.region.right <= shelf.region.right)
        stride = [c.region.width + c.styles.margin.right for c in shelf.cards]
        runs = {sum(stride[i:i + fit]) for i in range(len(stride) - fit + 1)}
        assert len(runs) == 1, (size, runs)


async def test_a_refill_repaints_the_hero_for_the_card_it_leaves_selected():
    """The hero is never left blank, or on a show the shelf no longer leads with.

    Continue Watching is refilled several times on launch. Focus could land
    while a refill had the shelf empty, so there was no card to paint; the
    refill then finished with the cursor still on index 0, which is no change,
    so nothing painted it either. The app opened on an empty band a third of
    the screen tall until an arrow key was pressed.
    """
    from anime_sh.tui.screens.home import SECTIONS

    app = _app()
    async with app.run_test(size=(120, 40)) as pilot:
        await _settle(app, pilot)
        home = app.screen
        shelf = home.query_one("#continue", Shelf)
        assert app.focused is shelf, "test premise: the cursor is on Continue Watching"
        assert shelf.index == 0

        sec = next(s for s in SECTIONS if s.list_id == "#continue")
        await home._fill_shelf(sec, [(_anime(700, "Zenshu"), "ep 1", 1.0, 0.1),
                                     (_anime(701, "Orb"), "ep 2", 2.0, 0.2)])
        await _settle(app, pilot)

        hero = str(home.query_one("#hero-text").render())
        assert "Zenshu" in hero, f"the hero was not repainted after the refill: {hero[:60]!r}"
