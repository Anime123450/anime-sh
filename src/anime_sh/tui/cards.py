"""Poster cards and the horizontal shelves that hold them.

The composition this exists for: a cinematic hero over horizontal media
shelves, which is what a person means by "an anime app" before they have seen a
terminal one. The first redesign kept vertical lists and a side panel — tidier
than what came before, but structurally the same thing, and the same thing was
what it was asked to move away from.

A poster is the point. A row of text that happens to name a show is a database
listing; a wall of cover art is a library you browse. Terminals can draw cover
art — `render_cover` turns an image into sextant blocks — so the only real
question is how many cells a poster earns, and the answer is "enough to
recognise the show from across the desk".

Textual has no horizontal list widget, so `Shelf` carries its own cursor. That
is the one piece of machinery here; everything else is a render.
"""

from __future__ import annotations

from rich.console import Group
from rich.text import Text
from textual.binding import Binding
from textual.containers import HorizontalScroll
from textual.message import Message
from textual.reactive import reactive
from textual.widget import Widget
from textual.widgets import Static

from .coverart import (cover_rows, graphics_cover_widget,
                       graphics_protocol_active, render_cover)
from .format import card_titles, wrap_title
from .rows import fit

#: A poster's width in cells, and the rows that implies. `render_cover` keeps
#: the aspect itself — 13 cells comes back 9 rows tall — but the card has to
#: reserve the space *before* the image arrives or every shelf jumps downward
#: as covers land one by one.
#: 13, not 18: at 18 x 13 two shelves and a full-height hero did not fit a
#: maximised 1080p terminal (209x51), so one of them was always cut.
CARD_COLS = 13
CARD_ART_ROWS = cover_rows(CARD_COLS)
#: Art, the selection rule, the title (two lines) and one line of state — the whole card,
#: so a shelf knows its height without measuring a child. `app.tcss` sets the
#: same number on `PosterCard`; `test_cards` fails if the two disagree, because
#: a card one row taller than its box silently loses its caption.
CARD_ROWS = CARD_ART_ROWS + 4
#: Lines a card gives its title. One line cut most titles to "A R…Special S2".
TITLE_LINES = 2


def placeholder(cols: int = CARD_COLS, rows: int = CARD_ART_ROWS) -> Text:
    """What fills a card until its cover arrives.

    Deliberately not a spinner and not blank. A blank card reads as a broken
    card, and a spinner per card turns a shelf into a slot machine — twelve of
    them animating is the "RGB gamer UI" the brief ruled out. A flat plate in the
    panel tone reads as "a poster goes here", which is true, and it is the exact
    size the poster will be, so nothing moves when it lands.
    """
    body = Text()
    for i in range(rows):
        # `grey` rather than `$panel`: this is a Rich renderable (see
        # `PosterCard._colour`), and a Textual variable in a Rich style resolves
        # to nothing at all.
        body.append("╱" * cols, style="grey27")
        if i < rows - 1:
            body.append("\n")
    return body


class PosterCard(Widget):
    """One show: its cover, its title, and the one fact that matters here.

    The fact is chosen by the shelf that built the card, not by the card —
    Continue Watching wants a resume percentage, This Season wants a countdown,
    and a card that tried to decide for itself would need to know which shelf it
    was on, which is exactly the coupling that makes widgets unreusable.

    Two children, art over text. The art used to be part of one Rich render, so
    it could only ever be sextant blocks: on a terminal that draws Sixel the hero
    above was a sharp picture and every card under it a mosaic of the same
    poster. As its own child the art can be a real bitmap when the terminal can
    draw one, and the blocks when it cannot.
    """

    #: Selection is drawn, not implied by scroll position: with eleven cards
    #: visible there is no "the middle one is selected" convention to lean on.
    selected: reactive[bool] = reactive(False)

    def __init__(self, anime, caption: str = "", *,
                 resume_episode: float | None = None,
                 fraction: float = 0.0, **kwargs) -> None:
        self.anime = anime
        self.caption = caption
        self.resume_episode = resume_episode
        self.fraction = fraction
        #: What the card prints as its title when that differs from the show's
        #: own — `format.shelf_titles` cuts siblings head…tail so a franchise
        #: stays distinguishable. None means "the title, plainly".
        self.display_title: str | None = None
        self._art: Text | None = None
        self._cover: bytes | None = None
        self._bitmap = False
        super().__init__(**kwargs)

    def compose(self):
        yield Static(placeholder(), classes="card-art")
        yield Static("", classes="card-meta")

    def on_mount(self) -> None:
        self._paint_meta()
        if self._cover is not None:
            self._paint_art()
        # Theme colours are baked into the text as literals (see `_colour`),
        # so a theme switch has to repaint it.
        self.watch(self.app, "theme", lambda _: self._paint_meta(), init=False)

    def set_caption(self, caption: str) -> None:
        """Re-cut the state line. Used by the minute tick for countdowns."""
        if caption != self.caption:
            self.caption = caption
            self._paint_meta()

    def set_display_title(self, title: str | None) -> None:
        """Replace the printed title (see `display_title`)."""
        if title != self.display_title:
            self.display_title = title
            self._paint_meta()

    def set_cover(self, data: bytes | None) -> None:
        """Hand the card its cover bytes. Safe to call with None."""
        if not data or data == self._cover:
            return
        self._cover = data
        if self.is_mounted:
            self._paint_art()

    def _paint_art(self) -> None:
        data = self._cover
        if not data:
            return
        old = self.query(".card-art")
        if graphics_protocol_active():
            widget = graphics_cover_widget(data, CARD_COLS)
            if widget is not None:
                widget.styles.height = CARD_ART_ROWS
                widget.add_class("card-art")
                old.remove()
                self.mount(widget, before=0)
                self._bitmap = True
                return
        art = render_cover(data, cols=CARD_COLS)
        if art is None:
            return
        self._art = art
        if self._bitmap or not old:
            old.remove()
            self.mount(Static(art, classes="card-art"), before=0)
            self._bitmap = False
        else:
            old.first().update(art)

    def watch_selected(self, value: bool) -> None:
        self.set_class(value, "-on")
        self._paint_meta()

    def _colour(self, name: str, fallback: str) -> str:
        """A theme colour as a literal, for the parts drawn with Rich.

        Rich does not know what `$accent` is. It does not complain either: the
        style parses, resolves to nothing, and the accent rule comes out in the
        ordinary foreground, which is the one colour it must not be.
        """
        try:
            return self.app.get_css_variables().get(name) or fallback
        except Exception:
            return fallback

    def _paint_meta(self) -> None:
        # No `is_mounted` guard: Textual sets it only after `on_mount` returns,
        # so the first paint from `on_mount` was skipped and every card but the
        # selected one (repainted on selection) kept an empty caption. The
        # query below is the real guard: no children yet, nothing to paint.
        try:
            meta = self.query_one(".card-meta", Static)
        except Exception:
            return
        meta.update(self._meta())

    @property
    def _shelf_focused(self) -> bool:
        parent = self.parent
        return bool(getattr(parent, "has_focus", True))

    def _meta(self):
        title = "\n".join(wrap_title(self.display_title or self.anime.title.preferred,
                                      CARD_COLS, TITLE_LINES))
        accent = self._colour("accent", "yellow")
        if self.selected and not self._shelf_focused:
            # The remembered card of a shelf the keyboard has left: the place
            # is kept, but nothing gold — two gold cards at once meant nobody
            # could tell which row Enter would act on.
            rule = Text("─" * CARD_COLS, style=f"dim {self._colour('primary', 'magenta')}")
            name = Text(title)
            caption = Text(fit(self.caption, CARD_COLS).rstrip(),
                           style=self._colour("primary", "magenta"))
        elif self.selected:
            # The poster sits on a gold bar and its caption becomes a chip: the
            # one card on the shelf that Enter will open is unmistakable.
            rule = Text("━" * CARD_COLS, style=accent)
            name = Text(title, style="bold")
            cap = fit(self.caption, CARD_COLS).rstrip()
            bg = self._colour("background", "black")
            # Padded into a chip only when the padding fits: a 13-cell
            # countdown must stay whole, and a chip is decoration.
            caption = Text(f" {cap} " if cap and len(cap) <= CARD_COLS - 2 else cap,
                           style=f"bold {bg} on {accent}")
        else:
            rule = Text(" " * CARD_COLS)
            name = Text(title, style="dim")
            caption = Text(fit(self.caption, CARD_COLS).rstrip(),
                           style=self._colour("primary", "magenta"))
        return Group(rule, name, caption)


class Shelf(HorizontalScroll):
    """A row of poster cards with a cursor of its own.

    Textual's list widgets are vertical, so this keeps its own index. It is a
    thin thing deliberately: it owns which card is current, keeps that card in
    view, and says when one is chosen. Everything about *what* the cards say
    belongs to whoever built them.
    """

    BINDINGS = [
        Binding("left", "cursor_left", "Previous", show=False),
        Binding("right", "cursor_right", "Next", show=False),
        Binding("home", "cursor_first", "First", show=False),
        Binding("end", "cursor_last", "Last", show=False),
        Binding("enter", "choose", "Open", show=False),
        # Up and down are bound here, not only on the screen. `HorizontalScroll`
        # inherits bindings for them from `ScrollableContainer` and would
        # consume both to scroll vertically — in a container exactly one card
        # tall, so the key did nothing at all and never reached the screen.
        Binding("up", "vertical(-1)", "Previous shelf", show=False),
        Binding("down", "vertical(1)", "Next shelf", show=False),
        Binding("k", "vertical(-1)", "Previous shelf", show=False),
        Binding("j", "vertical(1)", "Next shelf", show=False),
        # `h` only. `l` opens My List app-wide, and a shelf that stole it would
        # make one key mean two things depending on where the cursor was.
        Binding("h", "cursor_left", "Previous", show=False),
    ]

    can_focus = True
    #: `on_click` does it, once it knows what was clicked. Taking the keyboard on
    #: the way down made every first click look like one on the selected card.
    FOCUS_ON_CLICK = False
    index: reactive[int] = reactive(0)
    #: Cards per row when the shelf wraps into a grid (search results), or None
    #: for the ordinary single sideways-scrolling row. Set by the screen from
    #: the width it has; the shelf itself only does the cursor arithmetic.
    columns: int | None = None

    class Chosen(Message):
        """Enter, or a click, on a card."""

        def __init__(self, shelf: "Shelf", card: PosterCard) -> None:
            self.shelf = shelf
            self.card = card
            super().__init__()

    class Exited(Message):
        """Up or down: the cursor is leaving this shelf.

        A message rather than the shelf reaching for the screen, so `Shelf`
        stays a widget that knows about cards and nothing about what is above or
        below it.
        """

        def __init__(self, shelf: "Shelf", delta: int) -> None:
            self.shelf = shelf
            self.delta = delta
            super().__init__()

    class Moved(Message):
        """The cursor landed on a different card.

        ``by_mouse`` when it went to something already in front of you, so there
        is nothing to scroll to.
        """

        def __init__(self, shelf: "Shelf", card: PosterCard, *,
                     by_mouse: bool = False) -> None:
            self.shelf = shelf
            self.card = card
            self.by_mouse = by_mouse
            super().__init__()

    @property
    def all_cards(self) -> list[PosterCard]:
        """Every card on the shelf, shown or not.

        Only for whoever is deciding what to show: This Season hides the shows
        already in Continue Watching, and reading the filtered list to make that
        decision would mean a card could never be un-hidden again.
        """
        return [c for c in self.children if isinstance(c, PosterCard)]

    @property
    def cards(self) -> list[PosterCard]:
        """The cards the cursor can reach.

        Filtered, because `display = False` takes a card out of the layout but
        not out of `children` — so a cursor indexing the children could stop on
        a card nobody can see, and then the arrow key appeared to do nothing
        while the hero changed to a show that was not on screen.
        """
        return [c for c in self.all_cards if c.display]

    def set_grid(self, columns: int | None) -> None:
        """Wrap the shelf into ``columns`` cards per row, or back to one row.

        A grid rather than a row for search results because a franchise search
        returns a dozen siblings you want to compare side by side, and a single
        sideways row both hides most of them off-screen and leaves the rest of
        the terminal empty. The cursor still walks the cards in data order —
        left/right step one card through row ends — and up/down move a row.
        """
        columns = columns if columns and columns > 1 else None
        self.columns = columns
        self.set_class(columns is not None, "-grid")
        self.set_card_gap(self.card_gap)
        if columns:
            self.styles.grid_size_columns = columns
            self._size_grid()
        else:
            self.styles.height = None

    def _size_grid(self) -> None:
        if not self.columns:
            return
        n = len(self.all_cards)
        rows = max(1, -(-n // self.columns))
        # +1 for the shelf's top padding (app.tcss); explicit because a grid
        # container with `height: auto` is measured before its cards are.
        self.styles.height = rows * CARD_ROWS + 1

    #: A card's full width: 14 cells of art plus a gutter cell either side
    #: (`PosterCard` in app.tcss).
    CARD_STRIDE = CARD_COLS + 2

    #: The most extra space spread between neighbouring cards. Beyond this the
    #: row reads as scattered rather than spaced, so the rest goes to the edge.
    MAX_CARD_GAP = 3

    @classmethod
    def row_fit(cls, avail: int) -> tuple[int, int, int]:
        """(cards, extra gap per card, cells left over) for a strip ``avail`` wide.

        The leftover is always fewer cells than there are cards; the home screen
        turns it into page margin so the strip itself has none.
        """
        inner = max(0, avail - 2)
        fit = max(1, inner // cls.CARD_STRIDE)
        gap = min(cls.MAX_CARD_GAP, max(0, inner - fit * cls.CARD_STRIDE) // fit)
        return fit, gap, max(0, inner - fit * (cls.CARD_STRIDE + gap))

    #: Extra cells after each card, decided by the screen from `row_fit`.
    card_gap: int = 0
    #: (leftover cells, cards per row) from `row_fit`, spread one cell at a
    #: time between the cards.
    card_spread: tuple[int, int] = (0, 1)

    def set_card_gap(self, gap: int, spread: tuple[int, int] | None = None) -> None:
        """Space the cards ``gap`` extra cells apart (search grids: none).

        The screen decides the gap from the page width (`row_fit`) and moves the
        leftover into its own margins, so a strip is always exactly a whole
        number of cards wide. Two of Ani's bugs meet here: a fixed-stride strip
        showed a sliver of the next poster at its right edge (the half-drawn
        "Pokémon"), and sizing the strip down instead ended every shelf's tint
        short of the hero, with the leftover as a dead gap. Textual does not
        clip a scroll container's children at its padding, so the leftover
        cannot simply be padding.

        The leftover also stopped being margin: thirteen cards at 209 columns
        left seven cells, six empty columns one side of the page and eight the
        other. ``spread`` hands them out one each to evenly spaced cards in
        every run of a row's worth, so any row's worth of cards is the same
        width wherever the shelf is scrolled to.
        """
        if spread is not None:
            self.card_spread = spread
        self.card_gap = 0 if self.columns else gap
        rest, fit = (0, 1) if self.columns else self.card_spread
        fit = max(1, fit)
        shown = iter(range(len(self.all_cards)))
        for card in self.all_cards:
            extra = 0
            if card.display and rest:
                p = next(shown) % fit
                extra = (p + 1) * rest // fit - p * rest // fit
            card.styles.margin = (0, self.card_gap + extra, 0, 0)

    def on_mount(self) -> None:
        # Not `on_focus`/`on_blur`: those can run before `has_focus` has
        # flipped, and the selected card then paints for the wrong state.
        self.watch(self, "has_focus", lambda _: self._repaint_selected(),
                   init=False)

    def _repaint_selected(self) -> None:
        for card in self.cards:
            if card.selected:
                card._paint_meta()

    def retitle(self) -> None:
        """Cut every card's printed title against its siblings on this shelf."""
        cards = self.all_cards
        cut = card_titles([c.anime.title.preferred for c in cards],
                          CARD_COLS, TITLE_LINES)
        for card, title in zip(cards, cut):
            card.set_display_title(title)

    def reselect(self) -> None:
        """Re-run the selection pass after cards have been shown or hidden.

        Assigning the same index back would not do it: `index` is a reactive and
        a write of the value it already holds does not call the watcher, which is
        where the selection actually moves.
        """
        cards = self.cards
        if not cards:
            return
        i = max(0, min(len(cards) - 1, self.index))
        if i != self.index:
            self.index = i
            return
        for n, card in enumerate(cards):
            card.selected = n == i

    def watch_index(self, value: int) -> None:
        cards = self.cards
        if not cards:
            return
        value = max(0, min(len(cards) - 1, value))
        for i, card in enumerate(cards):
            card.selected = i == value
        # Keep the cursor on screen. `immediate` because a shelf that eases to
        # the next card makes held-down arrow keys feel like wading.
        self.scroll_to_widget(cards[value], animate=False, immediate=True)
        self.post_message(self.Moved(self, cards[value]))

    @property
    def current(self) -> PosterCard | None:
        """The card under the cursor."""
        cards = self.cards
        return cards[min(self.index, len(cards) - 1)] if cards else None

    @property
    def row(self) -> int:
        """Which row of a grid the cursor is on. An ordinary shelf has one."""
        return self.index // self.columns if self.columns else 0

    def point_at(self, i: int) -> None:
        """Put the cursor on a card the mouse picked out."""
        with self.prevent(self.Moved):
            self.index = i
        self.post_message(self.Moved(self, self.cards[i], by_mouse=True))

    def _step(self, delta: int) -> None:
        cards = self.cards
        if not cards:
            return
        # Clamped, not wrapped: jumping from the last poster back to the first
        # throws the eye the whole width of the screen for one keypress.
        self.index = max(0, min(len(cards) - 1, self.index + delta))

    def action_cursor_left(self) -> None:
        self._step(-1)

    def action_cursor_right(self) -> None:
        self._step(1)

    def action_cursor_first(self) -> None:
        self.index = 0

    def action_cursor_last(self) -> None:
        self.index = max(0, len(self.cards) - 1)

    def action_leave(self, delta: int) -> None:
        self.post_message(self.Exited(self, delta))

    def action_vertical(self, delta: int) -> None:
        """Up/down: a row within a grid, otherwise to the neighbouring shelf."""
        cols = self.columns
        cards = self.cards
        if not cols or not cards:
            self.action_leave(delta)
            return
        target = self.index + delta * cols
        if 0 <= target < len(cards):
            self.index = target
        elif delta > 0 and self.index // cols < (len(cards) - 1) // cols:
            # A short last row: land on its last card rather than leaving.
            self.index = len(cards) - 1
        else:
            self.action_leave(delta)

    def action_choose(self) -> None:
        cards = self.cards
        if cards:
            self.post_message(self.Chosen(self, cards[min(self.index, len(cards) - 1)]))

    def on_click(self, event) -> None:
        """Clicking a card selects it; clicking the selected card opens it.

        Two-step rather than open-on-first-click, because a poster wall is
        something you point at to *look* at — the hero above updates as you
        move — and a single stray click launching a video player is a worse
        mistake than one extra click.
        """
        card = event.widget
        while card is not None and not isinstance(card, PosterCard):
            card = card.parent
        if card is None:
            return
        cards = self.cards
        if card not in cards:
            return
        i = cards.index(card)
        if self.has_focus and i == self.index:
            self.post_message(self.Chosen(self, card))
            return
        self.point_at(i)
        self.focus(scroll_visible=False)
