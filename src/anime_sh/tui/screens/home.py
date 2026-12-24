"""Home screen: a cinematic hero over horizontal shelves of cover art.

The composition, and why it is this one. The first redesign of this screen
produced three tall stacked lists with an information panel down the right-hand
side — tidier than what came before, and structurally the same thing, which was
the one arrangement the brief asked it to move away from. Rows are an efficient
way to present a database. Anime is not a database; the poster *is* the
metadata, and a person recognises a show from a thumbnail faster than from its
name set in a column.

So: one show is large, at the top, with everything known about it (`preview`
draws that block). Everything else is a poster on a shelf you walk sideways,
and the hero follows the cursor — so the detail is on screen for exactly one
show, the one you are pointing at, and never for all of them at once.

What that costs, stated plainly because it is a real cost: a shelf of posters is
thirteen rows where a list of rows was one. At 190×50 this is the hero and two
and a half shelves; the old screen fitted four lists in the same space. Fewer
things, bigger, is the trade.

Everything below the composition is data loading, and is the same as it was:
five independent workers (continue, favourites, seasonal, trending, search),
each degrading to an empty shelf and a notice rather than taking the app down.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import date, datetime, timedelta, timezone
from typing import NamedTuple

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal
from textual.screen import Screen
from textual.widgets import Input, Label, Static

from ...domain.models import Season, Status
from ..cards import CARD_COLS, CARD_ROWS, PosterCard, Shelf
from ..coverart import (
    COVER_RETRY_S,
    BoundedCache,
    cached_cover,
    cover_client,
    cover_known_missing,
    cover_rows,
    faded_banner,
    fetch_cover,
    graphics_cover_widget,
    graphics_protocol_active,
    render_cover,
)
from ..format import (
    FACTS_WIDTH,
    airing_caption,
    card_caption,
    hero_facts,
    hero_facts_markup,
    search_caption,
)
from ..guard import guarded
from ..preview import render as preview_render
from ..shell import (
    SECTIONS,
    ActionBar,
    Section,
    TopBar,
    band,
    empty_state,
    spaced,
)
from ..widgets import Page, page_from
from .detail import DetailScreen

#: Search results are a shelf like any other for layout purposes, but they are
#: not a *destination* — there is no numbered key for them, because you get
#: there by typing rather than by choosing.
_RESULTS_SECTION = Section("Results", "#results", "#sec-results")


def _schedule_is_stale(anime, now: datetime) -> bool:
    """Whether ``anime``'s cached airing schedule could have changed since it was
    stored, and so is worth a network round trip.

    Skips only what is *positively known* to be settled. ``Status`` defaults to
    ``UNKNOWN``, and a row saved bare — on playback, say — carries that default;
    reading it as "finished, nothing can change" would pin the card to a
    schedule it never had and offer an unreleased episode as though it were
    waiting for you, which is the bug the cached schedule exists to prevent.
    """
    if anime.is_airing:
        # A cached next episode still in the future is everything the card
        # needs: the countdown ticks locally, so there is nothing to fetch.
        return anime.next_airing_at is None or anime.next_airing_at <= now
    if anime.status in (Status.FINISHED, Status.CANCELLED):
        return False  # the schedule is final and will not change again
    return True  # UNKNOWN, NOT_YET_RELEASED, HIATUS — we genuinely do not know


def _readiness(built) -> int:
    """Sort key for the Continue Watching shelf: how ready a card is to be acted
    on. The episode you are part-way through first, then episodes waiting
    unwatched, then the shows you are caught up on and cannot act on at all.

    Reading order is the whole argument for this shelf. Ordering by recency
    instead put a half-watched episode below three shows that merely had a new
    episode out.

    Reads the caption rather than recomputing the state from the anime, so the
    order can never disagree with the words printed under the poster.
    """
    _, caption, _, fraction = built
    if fraction > 0:
        return 0
    return 1 if "ready" in caption else 2


def _cells(markup: str) -> int:
    """Widest line of ``markup``, in cells, as Textual will draw it."""
    from textual.content import Content

    return max((Content.from_markup(line).cell_length
                for line in markup.splitlines()), default=0)


class _Seat(NamedTuple):
    """Where the card under the cursor was, the last time anybody looked."""

    row: tuple[str | None, int]  #: which shelf, and which row of it
    y: int  #: down the page
    window: int  #: rows of the page there is room for
    scroll: float


class HomeScreen(Screen):
    #: Nothing has the keyboard until a shelf arrives to take it. Left to itself
    #: Textual gives it to the first thing that accepts it, the hidden search
    #: box, and until something loaded every key vanished into that. With no
    #: connection nothing ever loaded, and `q` did not quit.
    AUTO_FOCUS = ""

    BINDINGS = [
        # Escape is bound app-wide to "go back", which on the base screen has
        # nothing to pop and so did nothing at all — leaving no way out of a
        # search except selecting the box and deleting it by hand.
        Binding("escape", "clear_search", show=False),
        # Tab is documented — in the README and on the `?` sheet — as "next
        # shelf", and Textual's default focus chain does not do that. Left to
        # itself it walks every focusable widget, which here includes `#body`:
        # a scroll container that takes focus, shows no cursor, and turns the
        # arrow keys into panel scrolling.
        Binding("tab", "next_section", show=False),
        Binding("shift+tab", "previous_section", show=False),
        # `v` for view, matching the detail screen's `v`. Same idea on both —
        # "change how this screen is laid out" — so it is one key to learn
        # rather than two, and it means something on whichever screen you are.
        Binding("v", "cycle_density", "Denser or roomier shelves"),
        Binding("f", "favorite", "Add to favourites, or remove"),
        Binding("r", "reload", "Reload this page"),
        Binding("g", "first_section", show=False),
        Binding("G", "last_section", show=False),
        Binding("pagedown", "page(1)", show=False),
        Binding("pageup", "page(-1)", show=False),
        *(Binding(str(n), f"jump({n})", show=False) for n in range(1, len(SECTIONS) + 1)),
    ]

    #: A poster's width in the hero, by band. The hero's art is the one image on
    #: the screen meant to be *looked* at rather than recognised, so it gets as
    #: many cells as the band can spare — and `render_cover` turns that width
    #: into a height, which is what sets `_HERO_ROWS` below.
    _HERO_COLS = {"compact": 0, "standard": 16, "expanded": 20, "wide": 24}

    #: Rows the hero's text block spends on everything that is not the synopsis:
    #: the title over two lines, the facts, the tags, the status, the progress
    #: bar, the action, and the blank line before each of them.
    _HERO_CHROME = 10

    #: Below this the hero is not shown at all. At 24 rows it would leave six
    #: for the shelves, which is less than one card — so the screen would be a
    #: hero and nothing else, which is a detail screen with extra steps.
    _HERO_MIN_HEIGHT = 30

    #: The least the hero may be, whatever the poster measures, where the
    #: window is tall enough not to care. Its text block needs ten rows before
    #: a word of synopsis.
    _HERO_MIN_ROWS = 12

    #: The rows one whole shelf needs below the hero: the label's top margin
    #: (gone in compact), the label, the shelf's top padding and a card. The
    #: shelf's last row is spare, so it is not counted. Anything the hero takes
    #: beyond what this leaves pushes the first shelf's captions under the
    #: action bar, which is what 110x32 used to do.
    _SHELF_NEED = 1 + 1 + 1 + CARD_ROWS

    #: The fewest rows the hero is worth drawing in: its padding, the title,
    #: facts, status and the action. Less than that and the shelves get the
    #: screen to themselves.
    _HERO_FLOOR = 7

    #: How many covers to have in flight at once. AniList's CDN is not the
    #: rate-limited part, but a shelf is a dozen images and four shelves is
    #: fifty: ungated, the first paint competes with itself for the connection
    #: pool and the posters arrive in no useful order.
    _COVER_GATE = 6

    # ------------------------------------------------------------------ #
    # composition
    # ------------------------------------------------------------------ #
    def compose(self) -> ComposeResult:
        # The shell, not a Header and a Footer. Textual's Header spends a row on
        # a centred app title and a clock — the clock is the terminal's job, and
        # the one thing the old bar never said was which section you were in.
        yield TopBar(id="topbar")
        # Hidden until `/` asks for it. An always-on box spent rows to show a
        # placeholder naming the key that opens it; the top bar says `/ search`,
        # which is the same information for free.
        yield Input(placeholder="Search anime…  (esc to close)", id="search")
        # The hero sits *outside* the scroll container on purpose. It is the
        # focal point and it describes what the cursor is on, so scrolling it
        # away would leave the shelves annotating something off-screen.
        with Horizontal(id="hero"):
            yield Container(id="hero-art")
            yield Static("", id="hero-text")
            yield Static("", id="hero-facts")
            yield Container(id="hero-banner")
        with Page(id="body"):
            for sec in (*SECTIONS, _RESULTS_SECTION):
                yield Label(spaced(sec.label), classes="shelf-label",
                            id=sec.head_id.lstrip("#"))
                yield Shelf(id=sec.list_id.lstrip("#"))
            # Searching hides the browse shelves, so a query that matches
            # nothing left the whole screen blank under a "Results" heading with
            # no indication of what had happened. This is what fills that space.
            yield Label("", id="results-empty")
        yield ActionBar(id="actionbar")

    def on_mount(self) -> None:
        self._density = self._configured_density()
        self._apply_density()
        self._debounce = None
        self._continue_ids: set[int] = set()
        #: Cover bytes by AniList id, so moving the cursor back along a shelf
        #: never re-reads the disk and never re-fetches. The disk cache in
        #: `coverart` is what makes the *first* paint cheap; this is what makes
        #: the hundredth free.
        #: Bounded, and holding only real answers: bytes, or b"" for a cover
        #: the server said it doesn't have (404). A failed *attempt* is not an
        #: answer -- see `_cover_retry` (TUI-13).
        self._covers: BoundedCache = BoundedCache(256)
        #: AniList id (or ("banner", id)) -> when a transient failure may be retried.
        self._cover_retry: BoundedCache = BoundedCache(256)
        #: Watch progress by AniList id, for re-cutting a caption when a
        #: countdown ticks. The card carries the caption; the numbers behind it
        #: live here.
        self._progress: dict = {}
        self._hero_id: int | None = None
        self._hero_anime = None
        #: Label text by heading id: (base, count) — kept so the label can show
        #: the cursor's position ("3/20") without re-deriving what it counts.
        self._labels: dict[str, tuple[str, int]] = {}
        self._unavailable: set[str] = set()
        self._focus_claimed: str | None = None
        #: Which card the cursor was put on there. Anywhere else, someone moved it.
        self._claimed_index = 0
        self._page = self.query_one("#body", Page)
        self._seat: _Seat | None = None
        self.screen_layout_refresh_signal.subscribe(self, self._keep_place)
        #: The shelves from top to bottom.
        self._order = SECTIONS
        #: Nothing on the go, which includes everyone's first look.
        self._new_here = False
        self.query_one("#search", Input).display = False
        self._toggle_results(False)
        self._size_hero()
        self._paint_shell()
        self.action_reload()
        # Only if it takes long enough to wonder: a returning user's shelves come
        # from disk, and a word that flashes past is worse than none.
        self.set_timer(0.6, self._say_where_things_stand)
        # If AniList is linked, pull remote progress so Continue Watching
        # reflects what you watched on another device (phone, web).
        self._auto_sync()
        # Tick the airing countdowns in place every minute (no network).
        self.set_interval(60, self._tick_countdowns)

    # ------------------------------------------------------------------ #
    # layout
    # ------------------------------------------------------------------ #
    @staticmethod
    def _configured_density() -> str:
        """The home density from config, or the default if it cannot be read."""
        from ...layout_names import DEFAULT_DENSITY, DENSITIES

        try:
            from ...config import load_config

            value = load_config().ui.density
        except Exception:
            return DEFAULT_DENSITY
        return value if value in DENSITIES else DEFAULT_DENSITY

    def _apply_density(self) -> None:
        self.set_class(self._density == "compact", "-dense")

    def apply_setting(self, key: str, value) -> None:
        """Settings saved a value; show it here without waiting for a restart."""
        if key == "ui.density":
            self._density = str(value)
            self._apply_density()
            self.relayout_hero()

    def action_cycle_density(self) -> None:
        """Swap the home screen between comfortable and compact, and remember it.

        Compact buys two rows a shelf — the gap above the label and the gap
        under the cards — which is a whole extra shelf on a laptop terminal.
        It matters more now than it did over rows, not less: a poster is
        thirteen rows, so a 34-row window fits one shelf and a sliver, and the
        sliver is what this key turns into a second shelf.
        """
        from ...layout_names import DENSITIES

        self._density = DENSITIES[
            (DENSITIES.index(self._density) + 1) % len(DENSITIES)
        ]
        self._apply_density()
        self.relayout_hero()
        try:
            from ...config import set_config_value

            set_config_value("ui.density", self._density)
        except Exception as e:
            self.notify(f"Couldn't save the density: {e}", severity="warning")
        self.notify(f"Density: {self._density}")

    def _band_cols(self) -> int:
        return self._HERO_COLS[band(self.size.width or 100)]

    def _hero_room(self) -> int:
        """Rows the hero may take, all of it, padding included: the screen less
        the bars, the search box when it is open, and one whole shelf."""
        bars = 2  # top bar and action bar, one row each in app.tcss
        with contextlib.suppress(Exception):
            box = self.query_one("#search", Input)
            if box.display:
                # Read off its style, not its region: this runs the moment the
                # box is shown, before a layout has measured it. Its top margin
                # is a row too.
                margin = box.styles.margin
                bars += int(box.styles.height.value) + margin.top + margin.bottom
        dense = self._density == "compact" if hasattr(self, "_density") else False
        return (self.size.height or 40) - bars - self._SHELF_NEED + (1 if dense else 0)

    def _shelf_stride(self) -> int:
        """Rows from one shelf's label to the next one's: the label with its
        margins, then the shelf with its own. Read off the styles, which
        density changes, rather than kept as a second copy of app.tcss."""
        try:
            label = next(w for w in self.query(".shelf-label"))
            shelf = next(w for w in self.query(Shelf))
        except StopIteration:
            return 22
        lm, sm = label.styles.margin, shelf.styles.margin
        height = shelf.styles.height
        rows = int(height.value) if height is not None and height.unit.name == "CELLS" else 19
        # Textual collapses the shelf's bottom margin into the next label's top
        # one, so the gap between them is the larger of the two, not the sum.
        return 1 + max(lm.top, sm.bottom) + lm.bottom + rows + sm.top

    def _hero_budget(self) -> int:
        """All the rows the hero may take, padding included.

        Two whole shelves where the hero can keep its floor beside them, one
        where it can't. A maximised 1080p terminal is 51 rows: the hero took
        eighteen and the second shelf's posters ran under the action bar.
        """
        room = self._hero_room()
        two = room - self._shelf_stride()
        return two if two >= self._HERO_FLOOR else room

    def _hero_rows(self) -> int:
        """Rows the hero's poster gets: what it measures, unless the window is
        too short to give it that and still show the shelves.

        Derived rather than fixed. Pinned to the widest band's seventeen rows,
        a 120-column terminal reserved seventeen for a fourteen-row poster and
        left three blank between the hero and the first shelf — three rows is a
        quarter of a card, taken off the shelves to pad a gap.
        """
        natural = max(self._HERO_MIN_ROWS, cover_rows(self._band_cols()))
        # -1: the hero is its poster plus one row of padding (`_size_hero`).
        return max(1, min(natural, self._hero_budget() - 1))

    def _hero_cols(self) -> int:
        """The poster's width: the band's, or narrower to fit a shrunk hero.
        Narrowed, not cropped, so it stays the whole cover at a smaller size."""
        cols, rows = self._band_cols(), self._hero_rows()
        while cols > 1 and cover_rows(cols) > rows:
            cols -= 1
        return cols if self._band_cols() else 0

    def _hero_text_rows(self) -> int:
        """Lines the hero's text block may print: its height less its padding."""
        return self._hero_rows() - 1

    def _hero_showing(self) -> bool:
        """Whether there is room for the hero at all.

        Asked of the size rather than of the widget's `display`, because the
        first shelf can finish loading before `_size_hero` has run, and a
        `display` of False would then be read as "no hero" on a screen that is
        about to have one.
        """
        return ((self.size.height or 40) >= self._HERO_MIN_HEIGHT
                and self._band_cols() > 0
                and self._hero_room() >= self._HERO_FLOOR)

    def relayout_hero(self) -> None:
        """Re-fit the hero after something took or gave back rows: the search
        box opening or closing, or the density changing."""
        self._size_hero()
        self._paint_hero()

    def _size_hero(self) -> None:
        with contextlib.suppress(Exception):
            hero = self.query_one("#hero")
            hero.display = self._hero_showing()
            if not hero.display:
                return
            # +1 for the hero's own top padding, which lives in `app.tcss`.
            # Without it the poster is exactly one row taller than the box it is
            # in and loses its bottom row — the one that is mostly the foot of
            # the image, so it reads as a slightly wrong crop rather than as
            # clipping, which is why it survived a look.
            hero.styles.height = self._hero_rows() + 1
            self.query_one("#hero-art").styles.width = self._hero_cols()

    def _hero_text_width(self) -> int:
        """Cells the hero's prose gets: the screen, less the poster and padding.

        A fixed measure where the facts or banner share the row, so the prose
        wraps the same way for every card; the column is then cut to what it
        printed (`_size_banner`).
        """
        facts_on, banner_on = self._hero_shows()
        if banner_on:
            return self.HERO_TEXT_MIN
        facts = ((self._facts_cells or FACTS_WIDTH) + self._GUTTER) if facts_on else 0
        return max(24, self._hero_avail() - self._GUTTER - facts)

    def _synopsis_lines(self) -> int:
        """How much of the description the hero has room for.

        Floored at two: a one-line synopsis is a fragment, and a hero that shows
        a fragment of the plot has spent the top of the screen to say less than
        the caption under the poster did.
        """
        return max(2, self._hero_rows() - self._HERO_CHROME)

    #: A card plus its gutter (`PosterCard` in app.tcss), and what the page and
    #: the shelf's own padding take off the sides.
    _CARD_CELL = CARD_COLS + 2
    _GRID_SIDE = 4

    def _grid_columns(self) -> int | None:
        """Cards per row for the results grid, or None to keep one row.

        Only where there is height for more than one row: at 80x24 the hero is
        hidden and a single row of posters is already all that fits, so a grid
        there is a scrolling column of one-card-high rows for no gain.
        """
        if (self.size.height or 40) < self._HERO_MIN_HEIGHT:
            return None
        cols = ((self.size.width or 100) - self._GRID_SIDE) // self._CARD_CELL
        return cols if cols > 1 else None

    def _relayout_results(self) -> None:
        with contextlib.suppress(Exception):
            shelf = self.query_one("#results", Shelf)
            if shelf.cards:
                shelf.set_grid(self._grid_columns())
                shelf.set_card_gap(self._card_gap, getattr(self, "_card_spread", None))
                shelf.scroll_to_widget(shelf.cards[shelf.index], animate=False)

    #: The prose wraps at this many cells when the facts or banner share the
    #: row; on its own it takes the whole width.
    HERO_TEXT_MIN = 64
    #: Narrower than this, a banner is a smear rather than a picture.
    HERO_BANNER_MIN = 36
    #: The gutter each text column keeps on its left (`padding` in app.tcss).
    _GUTTER = 3

    #: Cells the hero's prose and facts actually print, measured after each
    #: paint. Until then, the widest they may be.
    _text_cells: int | None = None
    _facts_cells: int | None = None

    def _hero_avail(self) -> int:
        """Cells right of the poster inside the hero: the screen less the page
        margins `_centre_page` set, the hero's padding and the poster."""
        width = self.size.width or 0
        # hero = screen - body padding/scrollbar (5) - centring rest - padding (4)
        return width - 5 - getattr(self, "_page_rest", 0) - 4 - self._hero_cols()

    def _hero_shows(self) -> tuple[bool, bool]:
        """(facts, banner): which of the two fit beside full-width prose."""
        if not self._hero_cols():
            return False, False
        avail = self._hero_avail() - self._GUTTER - self.HERO_TEXT_MIN
        facts = avail - (FACTS_WIDTH + self._GUTTER) >= 0
        if facts:
            avail -= FACTS_WIDTH + self._GUTTER
        # The banner also needs the show in the hero to have one.
        banner = self._banner_cache().get(getattr(self, "_hero_id", None))
        return facts, bool(facts and banner and avail >= self.HERO_BANNER_MIN)

    def _hero_columns(self) -> tuple[int, int]:
        """(facts, banner) cells for the hero at this width; 0 = not shown.

        The prose and facts are as wide as what they print, and the banner
        takes every cell they leave. Sized to their budgets instead, the
        columns left two empty strips across the top of a wide screen: 68
        cells for 53 of text, 30 for 19 of facts, and a banner capped at 72.
        """
        facts_on, banner_on = self._hero_shows()
        if not facts_on:
            return 0, 0
        facts = (self._facts_cells or FACTS_WIDTH) + self._GUTTER
        if not banner_on:
            return facts, 0
        text = min(self._text_cells or self.HERO_TEXT_MIN, self.HERO_TEXT_MIN) + self._GUTTER
        return facts, self._hero_avail() - text - facts

    def _banner_cols(self) -> int:
        return self._hero_columns()[1]

    def _size_banner(self) -> None:
        facts, banner = self._hero_columns()
        with contextlib.suppress(Exception):
            text = self.query_one("#hero-text", Static)
            text.styles.width = (
                min(self._text_cells or self.HERO_TEXT_MIN, self.HERO_TEXT_MIN) + self._GUTTER
                if banner else "1fr"
            )
        with contextlib.suppress(Exception):
            box = self.query_one("#hero-facts", Static)
            box.styles.width = facts
            box.display = facts > 0
        with contextlib.suppress(Exception):
            box = self.query_one("#hero-banner", Container)
            box.styles.width = banner
            box.display = banner > 0
            if not banner:
                box.remove_children()
                self._banner_key = None

    def on_resize(self) -> None:
        self._size_banner()
        self._centre_page()
        self._relayout_results()

    _card_gap = 0

    def _centre_page(self) -> None:
        """Lay the page's bands on the same columns.

        The shelves space their cards out to fill the row (`Shelf.row_fit`),
        what doesn't divide evenly included, so the hero, the bars and the
        shelves all span the body's full width and start and end together.
        """
        width = self.size.width
        if not width:
            return
        # Shelf width = screen - body padding (2+2) - body scrollbar (1).
        fit, gap, rest = Shelf.row_fit(width - 5)
        # The leftover goes between the cards (`Shelf.set_card_gap`), so the
        # page keeps no margin of its own.
        left = right = 0
        self._card_gap = gap
        self._card_spread = (rest, fit)
        self._page_rest = 0
        for shelf in self.query(Shelf):
            shelf.set_card_gap(gap, self._card_spread)
        with contextlib.suppress(Exception):
            self.query_one("#body").styles.padding = (0, 2 + right, 0, 2 + left)
        with contextlib.suppress(Exception):
            self.query_one("#hero").styles.margin = (0, 3 + right, 0, 2 + left)
        # The bars sit on the same columns as the hero and shelves, not
        # full-bleed past them.
        for bar in ("#topbar", "#actionbar"):
            with contextlib.suppress(Exception):
                self.query_one(bar).styles.margin = (0, 3 + right, 0, 2 + left)
        self._size_hero()
        self._paint_shell()
        self._paint_hero()

    # ------------------------------------------------------------------ #
    # the hero
    # ------------------------------------------------------------------ #
    def _focused_shelf(self) -> Shelf | None:
        node = self.focused
        while node is not None:
            if isinstance(node, Shelf):
                return node
            node = node.parent
        return None

    def _current_card(self) -> PosterCard | None:
        shelf = self._focused_shelf()
        return shelf.current if shelf else None

    def on_shelf_moved(self, event: Shelf.Moved) -> None:
        """The cursor landed on a card: the hero becomes that show."""
        if event.by_mouse:
            # The page holds still under the mouse. It used to jump to the shelf
            # you pressed on, and the click landed on whatever came past.
            self._seat = self._seat_of(event.shelf)
        elif event.shelf is self._focused_shelf():
            self._show_card(event.shelf)
        self._paint_hero(event.card)
        self._paint_shell()
        self._relabel(event.shelf)

    def on_shelf_chosen(self, event: Shelf.Chosen) -> None:
        # Straight to the detail page: no provider is asked anything until the
        # user asks for a source (`s` there). The picker used to sit in between
        # and put a provider lookup, sometimes with unrelated shows, ahead of a
        # page that already knew everything it needed to open.
        card = event.card
        self.app.push_screen(
            DetailScreen(card.anime, resume_episode=card.resume_episode)
        )

    def _paint_hero(self, card: PosterCard | None = None) -> None:
        """Draw the hero for ``card``, or repaint whatever it already has.

        The text goes up immediately — every field it needs is on the `Anime`
        the card was built from. Only the image has to be fetched, and it
        arrives separately, so the hero never waits on the network to say what
        it already knows.
        """
        if not self._hero_showing():
            return
        card = card or self._current_card()
        if card is None:
            return
        anime = card.anime
        self._hero_id = anime.id.anilist
        self._hero_anime = anime
        markup = preview_render(
            anime, self._hero_text_width(),
            resume_episode=card.resume_episode,
            fraction=card.fraction,
            completed=self._user_completed(anime),
            synopsis_lines=self._synopsis_lines(),
            max_lines=self._hero_text_rows(),
            facts_beside=self._hero_shows()[0],
        )
        self._text_cells = _cells(markup)
        with contextlib.suppress(Exception):
            self.query_one("#hero-text", Static).update(markup)
        self._paint_facts(anime)
        self._paint_hero_art(anime)

    def _paint_facts(self, anime) -> None:
        """Fill the facts column, from the fullest record we have of the show.

        Library rows lack score, studio and members; the record fetched for
        the banner has them, and repaints this when it lands.
        """
        full = self.__dict__.setdefault("_full", {}).get(anime.id.anilist, anime)
        markup = hero_facts_markup(hero_facts(full, self._progress.get(anime.id.anilist)))
        self._facts_cells = _cells(markup)
        with contextlib.suppress(Exception):
            self.query_one("#hero-facts", Static).update(markup)
        # The two text columns just changed width; the banner takes the rest.
        self._size_banner()

    def _user_completed(self, anime) -> bool:
        """Whether *this user* has finished the show — the only thing a tick in
        the hero may claim. A show that has finished airing says so in words."""
        progress = self._progress.get(anime.id.anilist)
        total = anime.episode_count
        return bool(progress is not None and progress.completed and total
                    and progress.episode >= total)

    #: How long the cursor must rest before the hero's poster follows it.
    #: The text follows at once; the art, the expensive half, is skipped for
    #: every card a held arrow key only passes over.
    HERO_ART_DELAY = 0.06

    def _paint_hero_art(self, anime) -> None:
        """Show the hero's poster at hero size, or leave the space reserved.

        Decoration only: every failure here leaves a textual hero rather than
        costing the screen. Rendered from the same bytes the card is drawn from,
        at the larger width.

        This used to remove and re-mount the art widget on every cursor move,
        which forced a full-screen reflow plus a fresh render each time
        (~300-500 ms per arrow press on a real library). Now the art is
        deferred briefly, skipped when it would be identical, and updated in
        place inside one long-lived widget.
        """
        timer = getattr(self, "_hero_art_timer", None)
        if timer is not None:
            timer.stop()
        self._hero_art_timer = self.set_timer(
            self.HERO_ART_DELAY, lambda: self._mount_hero_art(anime))

    def _clear_hero_art(self) -> None:
        self._hero_art_key = None
        self._banner_key = None
        with contextlib.suppress(Exception):
            self.query_one("#hero-banner", Container).remove_children()
        with contextlib.suppress(Exception):
            self.query_one("#hero-art", Container).remove_children()

    #: The banner is the costliest thing on the page (100+ columns of art), so
    #: it waits until the cursor has properly settled, and builds off-thread.
    HERO_BANNER_DELAY = 0.25

    def _mount_hero_art(self, anime) -> None:
        self._hero_art_timer = None
        timer = getattr(self, "_banner_timer", None)
        if timer is not None:
            timer.stop()
        self._banner_timer = self.set_timer(
            self.HERO_BANNER_DELAY, lambda: self._paint_banner(anime))
        try:
            container = self.query_one("#hero-art", Container)
        except Exception:
            return
        cols = self._hero_cols()
        data = self._cover_bytes(anime)
        key = (anime.id.anilist, cols, hash(data) if data else None)
        if key == getattr(self, "_hero_art_key", None) and container.children:
            return
        if not data or cols <= 0:
            self._clear_hero_art()
            return
        current = container.children[0] if len(container.children) == 1 else None
        if graphics_protocol_active():
            pil = self._decoded_cover(data)
            if pil is not None and current is not None and hasattr(current, "image")                     and current.styles.width is not None                     and current.styles.width.value == cols:
                with contextlib.suppress(Exception):
                    current.image = pil
                    self._hero_art_key = key
                    return
            widget = graphics_cover_widget(data, cols)
            if widget is not None:
                with contextlib.suppress(Exception):
                    container.remove_children()
                    container.mount(widget)
                    self._hero_art_key = key
                    return
        art = render_cover(data, cols=cols)
        if art is None:
            self._clear_hero_art()
            return
        with contextlib.suppress(Exception):
            if isinstance(current, Static):
                current.update(art)
            else:
                container.remove_children()
                container.mount(Static(art))
            self._hero_art_key = key

    def _paint_banner(self, anime) -> None:
        """Fill the hero's right side with the show's banner, faded in.

        Library rows don't store a banner URL, so a show without one is looked
        up once (AniList answers from the metadata cache after the first time).
        A show with no banner gets no backdrop: the stand-in used to be its
        poster cropped to a wide strip, a zoomed slice of the picture already
        drawn a few cells to the left. The prose takes that room instead.
        """
        if self._hero_columns() == (0, 0) and not self._hero_shows()[0]:
            return
        banners = self._banner_cache()
        aid = anime.id.anilist
        if aid in banners:
            self._show_banner(aid, banners[aid] or None)
            return
        url = getattr(anime, "banner_url", None)
        data = cached_cover(url) if url else None
        if data and anime.average_score:
            banners[aid] = data
            self._show_banner(aid, data)
            return
        self._fetch_banner(anime)

    def _banner_cache(self) -> BoundedCache:
        return self.__dict__.setdefault("_banners", BoundedCache(64))

    @work(group="banner", exclusive=True)
    @guarded("decoration", toast=False)
    async def _fetch_banner(self, anime) -> None:
        banners = self._banner_cache()
        aid = anime.id.anilist
        url = getattr(anime, "banner_url", None)
        if not url or not anime.average_score:
            get = getattr(self.app.services.metadata, "get", None)
            if get is not None:
                with contextlib.suppress(Exception):
                    full = await get(anime.id) or anime
                    self.__dict__.setdefault("_full", {})[aid] = full
                    url = url or full.banner_url
                    if self._hero_id == aid:
                        self._paint_facts(anime)
        if self._cover_cooling(("banner", aid)):
            return
        data = await fetch_cover(url) if url else None
        if data:
            banners[aid] = data
        elif not url or cover_known_missing(url):
            banners[aid] = b""  # no banner exists: remembered
        else:
            self._cover_failed(("banner", aid))  # transient: retry later
        if self._hero_id == aid:
            # Whether there is a banner decides the prose's width, so the
            # whole hero is re-laid, not just the backdrop.
            self._paint_hero()

    @work(group="banner-draw", exclusive=True)
    @guarded("decoration", toast=False)
    async def _show_banner(self, aid: int, data: bytes | None) -> None:
        """Draw the banner for show ``aid`` if it is still the one in the hero.

        The crop, fade and (text mode) cell render run in a thread; only the
        swap into the widget tree happens on the UI thread.
        """
        try:
            box = self.query_one("#hero-banner", Container)
            hero = self.query_one("#hero")
        except Exception:
            return
        cols, rows = self._banner_cols(), self._hero_rows()
        if not data or not cols:
            box.remove_children()
            self._banner_key = None
            return
        bg = hero.background_colors[1].rgb
        key = (hash(data), cols, rows, bg)
        if key == getattr(self, "_banner_key", None) and box.children:
            return
        bitmap = graphics_protocol_active()

        def build():
            png = faded_banner(data, cols, rows, bg)
            if png is None or bitmap:
                return png, None
            return png, render_cover(png, cols=cols)

        png, art = await asyncio.to_thread(build)
        if png is None or self._hero_id != aid:
            return
        widget = graphics_cover_widget(png, cols) if bitmap else None
        if widget is None:
            if art is None:
                return
            current = box.children[0] if len(box.children) == 1 else None
            if isinstance(current, Static):
                current.update(art)
                self._banner_key = key
                return
            widget = Static(art)
        box.remove_children()
        box.mount(widget)
        self._banner_key = key

    def _decoded_cover(self, data: bytes):
        """The cover decoded once per show; re-decoding a JPEG on each cursor
        move was half of what the bitmap hero cost."""
        cache = self.__dict__.setdefault("_pil_cache", {})
        k = hash(data)
        if k not in cache:
            try:
                import io

                from PIL import Image as PILImage
                cache[k] = PILImage.open(io.BytesIO(data)).convert("RGB")
            except Exception:
                cache[k] = None
            if len(cache) > 48:
                cache.pop(next(iter(cache)))
        return cache[k]

    # ------------------------------------------------------------------ #
    # covers
    # ------------------------------------------------------------------ #
    def _cover_bytes(self, anime) -> bytes | None:
        """This show's cover if it is already to hand, remembered in memory.

        A plain file read, so it is cheap enough to call while building a shelf
        — which is the point: on every launch after the first, a wall of twelve
        posters paints complete in the first frame instead of filling in one
        HTTPS round trip at a time.
        """
        anilist = anime.id.anilist
        if anilist in self._covers:
            return self._covers[anilist] or None
        if not anime.cover_url:
            return None
        if (data := cached_cover(anime.cover_url)) is not None:
            self._covers[anilist] = data
            return data
        return None

    def _fill_covers(self, cards: list[PosterCard]) -> None:
        """Give every card the cover it can have now, and fetch the rest.

        The split matters. Cards that can be filled from disk are filled
        *synchronously*, before the shelf is painted, so they do not flicker in
        one at a time on a second launch. Only genuine misses go to the network,
        and they land in space the card has already reserved — see
        `cards.placeholder`.
        """
        missing = []
        for card in cards:
            if (data := self._cover_bytes(card.anime)) is not None:
                card.set_cover(data)
            elif card.anime.cover_url:
                missing.append((card.anime.id.anilist, card.anime.cover_url))
        if missing:
            self._fetch_covers(missing)

    @work(group="covers")
    @guarded("decoration", toast=False)
    async def _fetch_covers(self, wanted: list[tuple[int, str]]) -> None:
        """Fetch the covers not yet on disk, a few at a time."""
        gate = asyncio.Semaphore(self._COVER_GATE)

        async def one(anilist: int, url: str) -> None:
            async with gate:
                if anilist in self._covers:
                    return  # another shelf wanted the same show and got there
                if self._cover_cooling(anilist):
                    return  # failed a moment ago; not once per shelf
                data = await fetch_cover(url, client)
                if data:
                    self._covers[anilist] = data
                    self._apply_cover(anilist, data)
                elif cover_known_missing(url):
                    # A real 404: remembered, so it isn't asked again. An empty
                    # entry paints nothing, which is what a missing poster
                    # should do anyway.
                    self._covers[anilist] = b""
                else:
                    # Offline / timeout / 5xx: says nothing about the image.
                    # Don't brand it missing for the rest of the session.
                    self._cover_failed(anilist)

        async with cover_client() as client:
            await asyncio.gather(*(one(a, u) for a, u in wanted))

    def _cover_cooling(self, key) -> bool:
        until = self._cover_retry.get(key)
        return until is not None and time.monotonic() < until

    def _cover_failed(self, key) -> None:
        self._cover_retry[key] = time.monotonic() + COVER_RETRY_S

    def _apply_cover(self, anilist: int, data: bytes) -> None:
        """Hand freshly-arrived bytes to every card showing that show.

        Every card, not the first: a show can be on two shelves at once —
        trending and this season overlap most weeks — and filling only one of
        them left the same poster blank beside itself.
        """
        for card in self.query(PosterCard):
            if card.anime.id.anilist == anilist:
                card.set_cover(data)
        # Not the card under the cursor: during a search there is none, and the
        # panel is describing the first result.
        if self._hero_id == anilist and self._hero_anime is not None:
            self._paint_hero_art(self._hero_anime)

    # ------------------------------------------------------------------ #
    # navigation
    # ------------------------------------------------------------------ #
    def _shelves(self) -> list[Shelf]:
        """The shelves currently on screen, in the order Tab walks them.

        Only the ones *showing*: Continue Watching and Favourites hide
        themselves when empty, and a Tab that stopped on an invisible shelf left
        the screen with no cursor anywhere and no way to tell why.
        """
        out = []
        for sec in (*self._order, _RESULTS_SECTION):
            with contextlib.suppress(Exception):
                shelf = self.query_one(sec.list_id, Shelf)
                if shelf.display and shelf.cards:
                    out.append(shelf)
        return out

    # One rule for all of it: the card under the cursor is in the window. Move the
    # cursor and the page comes along; scroll the page and the cursor does. The
    # panel at the top describes that card, so with the cursor out of sight it
    # described nothing you could see, and the next key acted on it.

    def _go_to(self, shelf: Shelf) -> None:
        """Put the cursor on a shelf, and the shelf at the top under its name.

        Its name, not just the shelf: scrolling to the shelf alone puts its
        heading one row above the window, so the shelf you have just jumped to
        is the one shelf on screen that does not say what it is.
        """
        self.set_focus(shelf, scroll_visible=False)
        self._scroll_to(self._heading(shelf), top=True)
        self._show_card(shelf)

    def _heading(self, shelf: Shelf) -> Label:
        return self.query_one(next(s.head_id for s in (*SECTIONS, _RESULTS_SECTION)
                                   if s.list_id == f"#{shelf.id}"), Label)

    def _scroll_to(self, widget, *, top: bool = False) -> bool:
        # Now, not after the next refresh. Textual measures a scroll when it is
        # asked for, so of two that are waiting, the second is measured from a
        # page the first has yet to move.
        return self._page.scroll_to_widget(widget, animate=False, top=top, immediate=True)

    def _show_card(self, shelf: Shelf) -> None:
        """Move the page just far enough to show the card under the cursor."""
        card = shelf.current
        if card is None:
            return
        if self._scroll_to(card) and shelf.row == 0:
            # Back at the top of a shelf, its name comes back too. The card goes
            # last, so in a window too short for both it is the card you get.
            self._scroll_to(self._heading(shelf))
            self._scroll_to(card)
        self._seat = self._seat_of(shelf)

    def _down_the_page(self, shelf: Shelf, card: PosterCard) -> int:
        return shelf.virtual_region.y + card.virtual_region.y

    def _seat_of(self, shelf: Shelf) -> _Seat | None:
        """Where the card under the cursor is, or None before it has a place."""
        card = shelf.current
        if card is None or not card.virtual_region:
            return None
        return _Seat((shelf.id, shelf.row), self._down_the_page(shelf, card),
                     self._page.size.height, self._page.scroll_y)

    def _keep_place(self, _screen=None) -> None:
        """Hold the card under the cursor in the window, whatever has moved."""
        shelf = self._focused_shelf()
        was, now = self._seat, self._seat_of(shelf) if shelf else None
        if now is None or now == was:
            return
        if was is None or was.row != now.row:
            self._show_card(shelf)
        elif (was.y, was.window) != (now.y, now.window):
            # The page changed around it. Your first favourite puts a shelf
            # above, your last takes one away: the card stays where you are
            # looking and the rest moves. `f` on This Season used to push This
            # Season off the bottom of the window.
            self._page.scroll_to(y=was.scroll + now.y - was.y,
                                 animate=False, immediate=True)
            self._show_card(shelf)
        else:
            self._follow_page(shelf)

    def _stops(self) -> list[tuple[Shelf, int]]:
        """Every row up and down can reach, from the top, and the card there."""
        stops: list[tuple[Shelf, int]] = []
        for shelf in self._shelves():
            last = len(shelf.cards) - 1
            at = min(shelf.index, last)
            if cols := shelf.columns:
                stops += [(shelf, min(i, last))
                          for i in range(at % cols, (last // cols + 1) * cols, cols)]
            else:
                stops.append((shelf, at))
        return stops

    def _follow_page(self, shelf: Shelf) -> None:
        """The page was scrolled by hand: the cursor goes with it.

        Once most of its card is gone, and to the nearest row that shows best.
        """
        window = self._page.region
        stops = self._stops()

        def showing(n: int) -> int:
            row, i = stops[n]
            return row.cards[i].region.intersection(window).height

        here = next((n for n, (row, i) in enumerate(stops)
                     if row is shelf and row.cards[i] is shelf.current), None)
        if here is not None and showing(here) * 2 < shelf.current.region.height:
            best = max(range(len(stops)), key=lambda n: (showing(n), -abs(n - here)))
            shelf, i = stops[best]
            self.set_focus(shelf, scroll_visible=False)
            shelf.point_at(i)
        self._seat = self._seat_of(shelf)

    def action_page(self, step: int) -> None:
        """Page Up and Page Down: the next windowful, with the cursor in it."""
        shelf, stops = self._focused_shelf(), self._stops()
        here = next((n for n, (row, i) in enumerate(stops)
                     if row is shelf and row.cards[i] is shelf.current), None)
        if here is None:
            self._cycle_section(step)
            return
        tops = [self._down_the_page(row, row.cards[i]) for row, i in stops]
        there = page_from(tops, here, step, self._page.size.height)
        row, i = stops[there]
        if row is not shelf:
            self._go_to(row)
            return
        self._page.scroll_to(y=self._page.scroll_y + tops[there] - tops[here],
                             animate=False, immediate=True)
        shelf.index = i

    def _cycle_section(self, step: int) -> None:
        shelves = self._shelves()
        if not shelves:
            return
        current = self._focused_shelf()
        if current not in shelves:
            self._go_to(shelves[0])
            return
        self._go_to(shelves[(shelves.index(current) + step) % len(shelves)])

    def action_next_section(self) -> None:
        self._cycle_section(1)

    def action_previous_section(self) -> None:
        self._cycle_section(-1)

    def action_first_section(self) -> None:
        if shelves := self._shelves():
            self._go_to(shelves[0])

    def action_last_section(self) -> None:
        if shelves := self._shelves():
            self._go_to(shelves[-1])

    def action_jump(self, number: int) -> None:
        """Go to a shelf by its place on the page, counting from the top.

        As you see them, because nothing on the page numbers them. Each shelf
        used to own a digit, and an empty shelf is hidden: on a first launch
        `1` and `3` did nothing, and `2` went to the bottom row.
        """
        shelves = self._shelves()
        if number <= len(shelves):
            self._go_to(shelves[number - 1])

    def on_shelf_exited(self, event: Shelf.Exited) -> None:
        """Up and down leave a shelf for its neighbour."""
        self._cycle_section(event.delta)

    def on_descendant_focus(self, event) -> None:
        if self._focused_shelf() is not None:
            self._keep_place()
            self._paint_hero()
        self._paint_shell()

    def _adopt_focus(self) -> None:
        """Put the cursor on the first shelf that has cards, once.

        Deliberately not done at mount, which is what the previous version got
        wrong: at mount every shelf is empty, focusing an empty container does
        not stick, and the cards arrive later from workers. The failure was
        silent, so the app launched with focus on the search box, where the
        arrow keys did nothing and no card was ever selected.
        """
        if self._searching():
            return
        shelves = self._shelves()
        if not shelves:
            return
        if self._focus_claimed:
            # Shelves arrive in whatever order their data does: This Season,
            # from cache, often lands seconds before Continue Watching, took
            # the cursor, and the app opened on a seasonal show with your own
            # list above it. While the cursor is still where it was put (that
            # shelf, its first card), it moves up to the first shelf. Once you
            # have moved anywhere, it is yours and stays.
            focused = self.app.focused
            untouched = (isinstance(focused, Shelf)
                         and focused.id == self._focus_claimed
                         and focused.index == self._claimed_index)
            if not untouched or shelves[0] is focused:
                return
        self._focus_claimed = shelves[0].id
        self._claimed_index = shelves[0].index
        self._go_to(shelves[0])
        # After the refresh, not now: focus lands before Textual has laid the
        # cards out, so the hero would be drawn from a shelf that does not yet
        # report a cursor.
        self.call_after_refresh(self._paint_hero)

    # ------------------------------------------------------------------ #
    # the shell
    # ------------------------------------------------------------------ #
    def _searching(self) -> bool:
        try:
            return bool(self.query_one("#search", Input).value.strip())
        except Exception:
            return False

    def _section_label(self) -> str:
        """What the top bar calls where you are."""
        if self._searching():
            return "Search"
        shelf = self._focused_shelf()
        if shelf is None:
            return "Home"
        return next((s.label for s in (*SECTIONS, _RESULTS_SECTION)
                     if s.list_id == f"#{shelf.id}"), "Home")

    def _paint_shell(self) -> None:
        # The bars' width, now that `_centre_page` gives them the page margins.
        width = (self.size.width or 100) - 5 - getattr(self, "_page_rest", 0)
        card = self._current_card()
        with contextlib.suppress(Exception):
            self.query_one("#topbar", TopBar).render_bar(
                self._section_label(), width,
                hint=("esc close   ? help" if self._searching() else
                      "↵ opens a show, ↵ again plays it   / search   ? help"
                      if self._new_here and card is not None and width >= 100 else ""),
            )
        # What the card under the cursor can do, named in the words the key
        # press deserves. The bar's whole reason for existing is that the one
        # row guaranteed to be visible should describe the selection rather than
        # list the same six global commands on every screen.
        contextual: list[tuple[str, str]] = []
        if card is not None:
            contextual.append(
                ("↵", "resume" if card.resume_episode is not None else "open")
            )
        if self._searching():
            # The way out, on the one row guaranteed to be visible. Searching
            # hides every browse shelf, so without this the screen offers no
            # clue that the home screen is still there behind the results.
            contextual.append(("esc", "back"))
        else:
            if card is not None:
                contextual.append(("f", "favourite"))
            # Only once AniList is linked. Before that the key has nothing to
            # open, and a newcomer's first row of keys had one that only errs.
            if self.app.services.tracker is not None:
                contextual.append(("l", "my list"))
        with contextlib.suppress(Exception):
            # `zoom=False`: there is nothing left to expand. A shelf scrolls and
            # holds every card it was given, so the key that used to unfold a
            # capped list has no job — and a bar advertising a key the screen
            # ignores is worse than a shorter bar.
            self.query_one("#actionbar", ActionBar).render_actions(
                width, contextual=tuple(contextual), zoom=False
            )

    # ------------------------------------------------------------------ #
    # building shelves
    # ------------------------------------------------------------------ #
    async def _fill_shelf(self, sec: Section, built: list, count: int | None = None,
                          *, label: str | None = None) -> None:
        """Replace a shelf's cards, or hide it when there are none.

        ``built`` is ``(anime, caption, resume_episode, fraction)`` — the shelf
        decides what its cards say, not the card, because Continue Watching
        wants a resume percentage where This Season wants a countdown, and a
        card that chose for itself would have to know which shelf it was on.
        """
        try:
            shelf = self.query_one(sec.list_id, Shelf)
            head = self.query_one(sec.head_id, Label)
        except Exception:
            return
        # The card under the cursor, so a refill keeps it. Continue Watching is
        # filled up to four times on launch (cached rows, fresh schedules, then
        # both again after the AniList sync), and each refill used to put the
        # cursor back on the first card, under whoever had already moved it.
        # Only a cursor someone has moved follows its show. At launch the
        # AniList sync refills Continue watching in a new order, and following
        # the untouched first card opened the app on the eighth.
        keep = None
        with contextlib.suppress(Exception):
            if shelf.cards and shelf.index > 0:
                keep = shelf.cards[max(0, min(len(shelf.cards) - 1, shelf.index))].anime.id.anilist
        if not built and shelf is self._focused_shelf():
            # Before it goes. Left to Textual, the next shelf is centred in the
            # window, which on a short one cuts off its heading.
            self._cycle_section(1)
        await shelf.remove_children()
        if not built:
            head.display = False
            shelf.display = False
            return
        # A browse shelf stays hidden while a search is showing, and the results
        # shelf is the one that appears.
        showing = (sec is _RESULTS_SECTION) == self._searching()
        head.display = showing
        shelf.display = showing
        cards = [
            PosterCard(anime, caption, resume_episode=resume, fraction=fraction)
            for anime, caption, resume, fraction in built
        ]
        await shelf.mount_all(cards)
        if sec is _RESULTS_SECTION:
            shelf.set_grid(self._grid_columns())
        shelf.set_card_gap(self._card_gap, getattr(self, "_card_spread", None))
        shelf.retitle()
        start = next((i for i, c in enumerate(cards) if c.anime.id.anilist == keep), 0)
        shelf.index = start
        cards[start].selected = True
        self._fill_covers(cards)
        self._set_section(sec.head_id, label or sec.label,
                          count if count is not None else len(built))
        self._adopt_focus()
        # A refill under the cursor has to repaint the hero itself. Focus can
        # land while the shelf is empty between the two mounts, and a cursor
        # that ends on the index it started on moves nothing, so neither path
        # paints: the app opened on a blank hero until an arrow key.
        if self._focused_shelf() is shelf:
            self._paint_hero(cards[start])
            self._paint_shell()

    def _set_section(self, sec_id: str, base: str, count: int) -> None:
        """Draw a shelf label: letterspaced caps and the count.

        Letterspacing is what lets a label read as structure without a rule
        under it. The previous design drew `Continue Watching ───────── 18` —
        forty cells of line art carrying one integer, four times down the page.

        No "6 of 18" and no expand affordance any more: a shelf holds every card
        it was given and scrolls sideways, so there is nothing hidden for a
        second number to be honest about.
        """
        if sec_id in self._unavailable:
            return  # the shelf could not load; do not relabel it as empty
        self._labels[sec_id] = (base, count)
        self._paint_label(sec_id)

    def _paint_label(self, sec_id: str, position: int | None = None) -> None:
        base, count = self._labels.get(sec_id, ("", 0))
        with contextlib.suppress(Exception):
            label = self.query_one(sec_id, Label)
            if count and position:
                tail = f"[dim]{min(position, count)}/{count}[/dim]"
            else:
                tail = f"[dim]{count}[/dim]" if count else ""
            label.update(f"[b]{spaced(base)}[/b]   {tail}".rstrip())

    def _relabel(self, shelf: Shelf) -> None:
        """Show the cursor's place in a shelf now that the scrollbar is gone."""
        head = next((s.head_id for s in (*SECTIONS, _RESULTS_SECTION)
                     if s.list_id == f"#{shelf.id}"), None)
        if head and shelf.cards:
            self._paint_label(head, shelf.index + 1)

    def _mark_section_unavailable(self, sec: Section, error: str = "") -> None:
        """Say a shelf could not be loaded, instead of leaving it blank.

        The failure was already announced — once, in a toast, which is gone by
        the time anyone looks. What was left behind was a heading with no count
        over empty space, and an empty "Trending" does not read as "we could not
        reach AniList", it reads as "nothing is trending".

        Learned the day AniList disabled its own public API: two shelves went
        silently empty and the app looked broken rather than blocked.
        """
        if error and sec.head_id not in self._unavailable:  # said once, not per retry
            self.notify(error, severity="warning")
        self._unavailable.add(sec.head_id)
        with contextlib.suppress(Exception):
            head = self.query_one(sec.head_id, Label)
            head.update(
                f"[b]{spaced(sec.label)}[/b]   [$warning]unavailable[/$warning]"
                "   [dim]r tries again[/dim]"
            )
            head.display = not self._searching()
            self.query_one(sec.list_id).display = False
        self._say_where_things_stand()

    def _clear_section_unavailable(self, sec: Section) -> None:
        self._unavailable.discard(sec.head_id)

    # ------------------------------------------------------------------ #
    # AniList sync
    # ------------------------------------------------------------------ #
    @work(exclusive=True, group="autosync")
    @guarded("Auto-sync failed")
    async def _auto_sync(self) -> None:
        """Pull the linked AniList list on launch so Continue Watching reflects
        progress made on other devices. Best-effort: no linked account, or any
        failure, leaves the local rows exactly as they were — never an error."""
        services = self.app.services
        sync = getattr(services, "sync", None)
        if sync is None or getattr(services, "tracker", None) is None:
            return
        try:
            result = await sync.pull()
        except Exception:
            return
        if result.pulled:
            self.notify(f"Synced {result.pulled} from AniList", timeout=3)
            self._load_continue()
            self._load_favorites()

    # ------------------------------------------------------------------ #
    # home data
    # ------------------------------------------------------------------ #
    @work(exclusive=True, group="continue")
    async def _load_continue(self) -> None:
        try:
            await self._continue_worker()
        except Exception as e:
            # An unhandled worker error takes the whole TUI down with a
            # traceback. A momentarily busy or damaged database must degrade to
            # an empty shelf and a message, never a crash on launch.
            self.notify(f"Couldn't load Continue Watching: {e}", severity="warning")

    async def _continue_worker(self) -> None:
        items = await self.app.services.library.continue_watching(limit=20)
        if not items:
            self._lead_with_discovery()
        # First paint from the cached rows — a local DB read, so it is instant.
        # This is what stops Continue Watching sitting blank on launch while a
        # dozen metadata fetches run.
        await self._render_continue(items, {})
        # Then enrich with fresh airing schedules in the background and repaint:
        # that is how a caught-up airing show gets its countdown and a
        # finished-and-fully-watched show drops off.
        if items:
            fresh = await self._fresh_airing(items)
            await self._render_continue(items, fresh)

    def _lead_with_discovery(self) -> None:
        """Arrange the page for someone with nothing on the go.

        Airing today comes second for people who follow a season. With nothing
        above it, it came first: a row of unknown names in order of air time, and
        the first show anime-sh presented to a newcomer was a three-minute
        children's short. Shows you like, then shows people have heard of.
        """
        self._new_here = True
        first, airing, favorites, seasonal, trending = SECTIONS
        self._order = (first, favorites, trending, seasonal, airing)
        body, above = self.query_one("#body"), self.query_one(first.list_id)
        for sec in self._order[1:]:
            for selector in (sec.head_id, sec.list_id):
                widget = self.query_one(selector)
                body.move_child(widget, after=above)
                above = widget
        self._paint_shell()
        self._adopt_focus()

    async def _render_continue(self, items, fresh: dict) -> None:
        now = datetime.now(timezone.utc)
        built = []
        # Shows you are caught up on, waiting for their next episode to air,
        # keyed to when it airs.
        waiting: dict[int, float] = {}
        for it in items:
            anime = fresh.get(it.anime.id.anilist) or it.anime
            progress = it.progress
            if not self._continuable(anime, progress):
                continue  # finished and fully watched — nothing to continue
            self._progress[anime.id.anilist] = progress
            if (not progress.resumable and anime.is_airing
                    and (anime.aired_through(now) or 0) <= progress.episode):
                at = anime.next_airing_at
                waiting[anime.id.anilist] = at.timestamp() if at else float("inf")
            # Only a part-watched episode has a meaningful fraction. A card that
            # is merely "ready" sits at zero and must not draw a progress bar in
            # the hero as though it had been started.
            built.append((
                anime,
                card_caption(anime, progress, now),
                progress.next_episode,
                progress.fraction if progress.resumable else 0.0,
            ))
        # The library returns the show you played most recently first. That one
        # leads, whatever its state: finishing an episode made it "ready", which
        # sorted it behind every show paused part-way, however long ago, and a
        # show watched ten minutes earlier sat sixth with a stale 1% one as the
        # hero. Everything after it keeps the readiness order.
        #
        # Except a show you are caught up on: there is nothing to press play
        # on, so even the one you just finished goes to the back, soonest
        # next episode first. Once that episode airs its caption turns
        # "ready", it is no longer waiting, and it rejoins the front.
        latest = items[0].anime.id.anilist if items else None

        def order(b):
            aid = b[0].id.anilist
            if aid in waiting:
                return (1, waiting[aid])
            return (0, aid != latest, _readiness(b))

        built.sort(key=order)
        await self._fill_shelf(SECTIONS[0], built, label="Continue watching")
        # A show you are already watching does not need advertising again
        # further down the page: This Season listed four of these twice, with
        # different metadata each time, which read as two different shows.
        self._continue_ids = {b[0].id.anilist for b in built}
        self._hide_seasonal_duplicates()

    @staticmethod
    def _continuable(anime, progress) -> bool:
        """Whether there is anything left to continue to.

        A *completed* episode is exactly what keeps a still-airing show in
        Continue Watching once you have finished its latest one, so "completed"
        on its own is not grounds for dropping the card — which is the mistake
        that once had `anime resume` replaying the episode just finished.
        """
        if not progress.completed:
            return True  # stopped part-way through: this is the episode to open
        if anime.is_airing:
            return True
        total = anime.episode_count
        return bool(total) and progress.episode < total

    def _hide_seasonal_duplicates(self) -> None:
        """Hide This Season cards for shows already in Continue Watching.

        Deliberately hides rather than rebuilds: both shelves are filled by
        independent workers, and clearing one from the other's worker is a
        check-then-act across an await. Setting ``display`` touches nothing the
        other worker owns.
        """
        try:
            shelf = self.query_one("#seasonal", Shelf)
        except Exception:
            return
        shown = 0
        for card in shelf.all_cards:
            card.display = card.anime.id.anilist not in self._continue_ids
            shown += card.display
        # The cursor may have been sitting on a card that has just been hidden,
        # or on an index past the end of what is left.
        shelf.reselect()
        self._set_section("#sec-seasonal", "This season", shown)

    async def _fresh_airing(self, items) -> dict:
        """Map anilist id → freshly-fetched Anime for the shows whose airing
        schedule could actually have changed.

        This used to fetch *every* Continue-Watching row at once — twenty
        concurrent AniList queries on launch, on top of seasonal, trending and
        the AniList sync. AniList rate-limits well below that, so a normal
        launch earned a 429, and because the limiter is shared the next thing
        you typed failed too: "Search failed: rate limited — try again in about
        41s".

        Almost none of those requests could return anything new:

        * a show that has finished airing has no schedule left to change;
        * a show whose cached next episode is still in the future already has
          everything the card needs — the countdown ticks locally, no network.

        What remains is the handful whose next episode has aired since the row
        was cached, and those go out a few at a time rather than all at once.
        """
        get = getattr(self.app.services.metadata, "get", None)
        if get is None:
            return {}

        now = datetime.now(timezone.utc)
        stale = [it.anime for it in items if _schedule_is_stale(it.anime, now)]
        if not stale:
            return {}

        # AniList's budget is shared with seasonal, trending and sync, all of
        # which are in flight right now. A small gate keeps this from being the
        # thing that exhausts it.
        gate = asyncio.Semaphore(4)

        async def one(anime):
            async with gate:
                try:
                    return await get(anime.id)
                except Exception:
                    return None

        results = await asyncio.gather(*(one(a) for a in stale))
        return {a.id.anilist: a for a in results if a is not None}

    @work(exclusive=True, group="favorites")
    @guarded("Couldn't load favorites")
    async def _load_favorites(self) -> None:
        try:
            items = await self.app.services.library.favorites()
        except Exception:
            items = []
        built = [(fav.anime, card_caption(fav.anime), None, 0.0) for fav in items]
        await self._fill_shelf(SECTIONS[2], built)

    @work(exclusive=True, group="airing")
    @guarded("Couldn't load the airing schedule")
    async def _load_airing(self) -> None:
        """Every episode airing on the user's calendar day, in air-time order.

        One AniList query (cached), so it costs nothing on a relaunch. A show
        airing twice today appears once, at its first slot. Adult titles are
        left to AniList's own filter, as on the other browse shelves.
        """
        sec = SECTIONS[1]
        get = getattr(self.app.services.metadata, "airing_schedule", None)
        if get is None:
            return
        today = date.today()
        try:
            events = await get(today, today + timedelta(days=1))
        except Exception:
            self._mark_section_unavailable(sec)
            return
        self._clear_section_unavailable(sec)
        seen: set[int] = set()
        built = []
        for ev in sorted(events, key=lambda e: e.airing_at):
            if ev.anime.id.anilist in seen:
                continue
            seen.add(ev.anime.id.anilist)
            built.append((ev.anime, airing_caption(ev.episode, ev.airing_at), None, 0.0))
        self._airing = {ev.anime.id.anilist: ev for ev in events}
        await self._fill_shelf(sec, built)
        # Start on the next episode still to come, not on this morning's.
        now = datetime.now(timezone.utc)
        upcoming = next((i for i, (a, *_r) in enumerate(built)
                         if self._airing[a.id.anilist].airing_at > now), None)
        with contextlib.suppress(Exception):
            shelf = self.query_one(sec.list_id, Shelf)
            if upcoming is not None and shelf.cards and not shelf.has_focus_within:
                shelf.cards[shelf.index].selected = False
                shelf.index = upcoming
                shelf.cards[upcoming].selected = True
                shelf.scroll_to_widget(shelf.cards[upcoming], animate=False)
                if self._focus_claimed == shelf.id:
                    self._claimed_index = upcoming  # moved by us, not by them

    @work(exclusive=True, group="seasonal")
    @guarded("Couldn't load this season")
    async def _load_seasonal(self) -> None:
        season, year = Season.on(date.today())
        sec = SECTIONS[3]
        try:
            animes = await self.app.services.metadata.seasonal(season, year)
        except Exception as e:
            self._mark_section_unavailable(sec, f"Couldn't load this season: {e}")
            return
        self._clear_section_unavailable(sec)
        # Soonest-airing first, so the next release to drop leads the shelf.
        far = datetime.max.replace(tzinfo=timezone.utc)
        animes = sorted(animes, key=lambda a: a.next_airing_at or far)
        built = [(a, card_caption(a), None, 0.0) for a in animes[:20]]
        await self._fill_shelf(sec, built)
        # Counts the cards that survive de-duplication, not the fetch limit.
        self._hide_seasonal_duplicates()

    @work(exclusive=True, group="trending")
    @guarded("Couldn't load trending")
    async def _load_trending(self) -> None:
        sec = SECTIONS[4]
        try:
            animes = await self.app.services.metadata.trending(limit=20)
        except Exception as e:
            self._mark_section_unavailable(sec, f"Couldn't load trending: {e}")
            return
        self._clear_section_unavailable(sec)
        built = [(a, card_caption(a), None, 0.0) for a in animes]
        await self._fill_shelf(sec, built)

    def _tick_countdowns(self) -> None:
        """Re-cut the captions that contain a clock, and try whatever failed to
        load again: a laptop that has just woken up should not need telling."""
        if self._unavailable:
            self.action_reload()
        now = datetime.now(timezone.utc)
        for card in self.query(PosterCard):
            if card.anime.is_airing and card.parent is not None \
                    and card.parent.id != "results":
                card.set_caption(card_caption(
                    card.anime, self._progress.get(card.anime.id.anilist), now
                ))

    # ------------------------------------------------------------------ #
    # search
    # ------------------------------------------------------------------ #
    def action_clear_search(self) -> None:
        box = self.query_one("#search", Input)
        if not box.display and not box.value:
            return
        box.value = ""
        box.display = False
        self.relayout_hero()
        self.workers.cancel_group(self, "search")
        self._toggle_results(False)
        self._paint_shell()
        if shelves := self._shelves():
            self._go_to(shelves[0])

    def on_input_changed(self, event: Input.Changed) -> None:
        if self._debounce is not None:
            self._debounce.stop()
        query = event.value.strip()
        # Before the debounce, not after it: the bar said "Home" for the third
        # of a second you were typing into the search box, which is the whole
        # time the screen had nothing else to say.
        self._paint_shell()
        if not query:
            # Cancel any search already in flight too — otherwise a request for
            # a half-typed query lands *after* the box is cleared and slams
            # stale results back over the home screen.
            self.workers.cancel_group(self, "search")
            self._toggle_results(False)
            return
        self._debounce = self.set_timer(0.3, lambda: self._run_search(query))

    @work(exclusive=True, group="search")
    @guarded("Search failed")
    async def _run_search(self, query: str) -> None:
        try:
            results = await self.app.services.search.search(query, limit=25)
        except Exception as e:
            self.notify(f"Search failed: {e}", severity="error")
            return
        # The box may have been cleared or edited while this request was in
        # flight; if it no longer matches, drop the result rather than flashing
        # stale matches over whatever the user is looking at now.
        if self.query_one("#search", Input).value.strip() != query:
            return
        built = [(r.anime, search_caption(r.anime), None, 0.0) for r in results]
        self._toggle_results(True)
        await self._fill_shelf(_RESULTS_SECTION, built)
        self._show_no_matches(None if results else query)
        if results:
            # The keyboard stays in the box, so nothing else would move the panel
            # off the show it described before. It went on showing that one, in
            # full, above results for something else.
            shelf = self.query_one("#results", Shelf)
            self._paint_hero(shelf.cards[min(shelf.index, len(shelf.cards) - 1)])
        # No focus change here. Results land a debounce after you stop typing,
        # which is often mid-title; taking the keyboard then sent the rest of
        # the title to the results shelf. Enter or down moves you there.

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "search":
            self._enter_results()

    def on_key(self, event) -> None:
        if event.key == "down" and isinstance(self.focused, Input) \
                and self.focused.id == "search":
            event.stop()
            self._enter_results()

    def _enter_results(self) -> None:
        with contextlib.suppress(Exception):
            results = self.query_one("#results", Shelf)
            if results.display and results.cards:
                self._go_to(results)

    def _toggle_results(self, on: bool) -> None:
        """Swap the browse shelves for the results shelf, or back.

        A shelf that hid itself for being empty stays hidden either way: a
        search closing is not news about whether you have any favourites.
        """
        for sec in SECTIONS:
            with contextlib.suppress(Exception):
                shelf = self.query_one(sec.list_id, Shelf)
                showing = (not on) and bool(shelf.cards)
                shelf.display = showing
                self.query_one(sec.head_id).display = showing
        with contextlib.suppress(Exception):
            results = self.query_one("#results", Shelf)
            showing = on and bool(results.cards)
            results.display = showing
            self.query_one("#sec-results").display = showing
        if not on:
            # Clearing the box brings the browse shelves back; the no-matches
            # notice must not outlive the search that produced it.
            self._show_no_matches(None)
        self._paint_shell()

    def _show_no_matches(self, query: str | None) -> None:
        """Say so when a search found nothing, instead of showing bare space.

        AniList's search is strict about word boundaries, so a near-miss really
        does come back empty — and since searching hides the browse shelves, the
        result was an empty screen under a "Results" heading that gave no clue
        whether it was still loading, broken, or simply had no answer.
        """
        label = self.query_one("#results-empty", Label)
        if query is None:
            label.display = False
            return
        shown = query if len(query) <= 40 else query[:39] + "…"
        # Broken into short lines by hand rather than left to wrap. The hint was
        # one long sentence and came out clipped mid-word — "partial titles like
        # fri w" — which is worse than no hint at all, because the reader cannot
        # tell whether the advice ended there or the screen gave up.
        label.update(
            # Dim rather than italic: italic is not one of the four text
            # treatments this UI uses, and a fair number of terminals render it
            # as reverse video or drop it entirely.
            f"  [b]No matches for[/][dim] {shown}[/dim]\n"
            f"\n"
            f"  [dim]Try fewer words, or a different spelling.[/dim]\n"
            f"  [dim]Partial titles work — [/][$accent]fri[/][dim] finds Frieren.[/dim]\n"
            f"  [dim]Press [/][$accent]esc[/][dim] to clear the search.[/dim]"
        )
        label.display = True
        with contextlib.suppress(Exception):
            # A heading over nothing. "Results" above an empty plate above a
            # notice saying there are none is the same fact three times, and the
            # notice is the only one of the three that says anything useful.
            self.query_one("#sec-results").display = False
            self.query_one("#results").display = False
        # The hero was still describing whichever card the cursor sat on before
        # the search — a show that is, by definition, not among the results. A
        # hero confidently detailing something the shelves do not contain is
        # worse than an empty one.
        self._clear_hero_art()
        with contextlib.suppress(Exception):
            self.query_one("#hero-text", Static).update(
                empty_state("Nothing to show",
                            "Pick a result to see it here.",
                            self._hero_text_width())
            )
            self._hero_id = None

    # ------------------------------------------------------------------ #
    # lifecycle
    # ------------------------------------------------------------------ #
    def action_reload(self) -> None:
        self.library_changed()
        self._load_airing()
        self._load_seasonal()
        self._load_trending()

    def _say_where_things_stand(self) -> None:
        """Use the panel for a word on what is happening, while there is no show
        to describe in it."""
        if self._hero_id is not None or self._searching():
            return
        title, hint = (
            ("Can't reach AniList", "Check your connection. r tries again now; "
                                    "otherwise it will in a minute.")
            if self._unavailable else ("Loading…", "Asking AniList what's on.")
        )
        with contextlib.suppress(Exception):
            self.query_one("#hero-text", Static).update(
                empty_state(title, hint, self._hero_text_width()))

    def library_changed(self) -> None:
        self._load_continue()
        self._load_favorites()

    def action_favorite(self) -> None:
        if (card := self._current_card()) is not None:
            self.app.toggle_favorite(card.anime)

    def on_screen_suspend(self) -> None:
        # A screen (detail, sources, …) was pushed over Home.
        self._was_suspended = True

    def on_screen_resume(self) -> None:
        # Only refresh after Home was actually suspended and revealed again —
        # i.e. you went into a show and came back. Whatever you watched changed
        # the library, so rebuild the library-backed shelves. Guarding on the
        # suspend avoids re-loading on the initial show (which `on_mount`
        # already did) — that double-load churned the exclusive workers.
        if getattr(self, "_was_suspended", False):
            self._was_suspended = False
            self.library_changed()
