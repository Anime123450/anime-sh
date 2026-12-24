"""Small list-item widgets that carry domain objects alongside their label."""

from __future__ import annotations

from dataclasses import replace

from rich.segment import Segment
from textual import events
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.content import Content
from textual.geometry import Region, Size
from textual.message import Message
from textual.reactive import reactive
from textual.screen import Screen
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual.style import Style
from textual.visual import Visual
from textual.widget import Widget
from textual.widgets import Label, ListItem, ListView, Static

from ..domain.models import Anime
from .format import DISABLED, MUTED, progress_bar
from .rows import Columns, Row, _lit, fit, render


class AnimeItem(ListItem):
    """A grid row that remembers which Anime (and optional resume episode) it is.

    The row is stored as semantic cells rather than a finished string so it can
    be re-laid-out when the terminal is resized, and its countdown ticked in
    place, without rebuilding the list — rebuilding would throw away the user's
    selection every minute.
    """

    def __init__(
        self,
        anime: Anime,
        row: Row,
        cols: Columns,
        *,
        resume_episode: float | None = None,
        fraction: float = 0.0,
    ) -> None:
        self.anime = anime
        self.resume_episode = resume_episode
        # How far into `resume_episode` you are, 0–1. Carried on the row so the
        # context rail can draw it for whichever row the cursor lands on: the
        # rendered Row keeps a *bar*, which cannot be measured back into a
        # number, and re-reading progress from the database on every keypress
        # would put a query behind the arrow keys.
        self.fraction = fraction
        self._row = row
        self._cols = cols
        self._label = Label(render(row, cols))
        super().__init__(self._label)

    def relayout(self, cols: Columns) -> None:
        """Re-render at new column widths after a terminal resize."""
        self._cols = cols
        self._label.update(render(self._row, cols))

    def set_status(self, status: str, status_cells: int | None = None) -> None:
        """Update only the status cell — used to tick airing countdowns without
        rebuilding (and so disrupting selection in) the list."""
        self._row = replace(self._row, status=status, status_cells=status_cells)
        self._label.update(render(self._row, self._cols))


class Page(VerticalScroll, can_focus=False, inherit_bindings=False):
    """The part of a screen that scrolls.

    It never takes the keyboard. It has no cursor to show for it: a click on a
    heading used to leave the arrow keys with nothing selected to move.
    """


def page_from(tops: list[int], here: int, step: int, room: int) -> int:
    """Which row is a windowful up or down from ``here``.

    ``tops`` is where each row starts, from the top. It is always another row if
    there is one, and the row you left stays in the window when it can.
    """
    last = len(tops) - 1 if step > 0 else 0
    there = here
    while there != last and (
        there == here or abs(tops[there + step] - tops[here]) < room
    ):
        there += step
    return there


#: Keys that move the cursor by more than a step. Textual's own scroll the page out
#: from under it.
_PAGE_KEYS = [
    Binding("pagedown", "cursor_page(1)", show=False),
    Binding("pageup", "cursor_page(-1)", show=False),
    Binding("home,g", "cursor_edge(0)", show=False),
    Binding("end,G", "cursor_edge(-1)", show=False),
]


def scroll_on(inside: Widget, step: int, *, edge: bool = False) -> None:
    """Scroll whatever is nearest around ``inside`` and still can."""
    for box in inside.ancestors_with_self:
        if isinstance(box, Widget) and box.allow_vertical_scroll and (
            box.scroll_y < box.max_scroll_y if step > 0 else box.scroll_y > 0
        ):
            far = box.max_scroll_y if edge else box.size.height
            box.scroll_relative(y=step * far, animate=False)
            return


class CursorList(ListView):
    """A list where every key that moves you moves the cursor.

    Textual's own moves it with the arrows, and lets Page Up, Page Down, Home
    and End scroll the page out from under it. Enter then opened a row you could
    not see, and the next arrow threw the page back to where you had been.

    With nowhere left for the cursor to go, the key does move the page. That is
    the way to whatever is above the first row or below the last: on the page of
    a show, the rest of a synopsis the window is too short for.
    """

    BINDINGS = [
        Binding("j", "cursor_down", show=False),
        Binding("k", "cursor_up", show=False),
        *_PAGE_KEYS,
    ]

    _seat: tuple[ListItem, int, int] | None = None

    def on_mount(self) -> None:
        self.screen.screen_layout_refresh_signal.subscribe(self, self._stay_in_window)

    def on_focus(self) -> None:
        self._stay_in_window()

    def window(self) -> Widget:
        """Whichever it is that scrolls.

        A long list does it itself. A group on My List grows to its full length
        and leaves it to the page.
        """
        return next((w for w in self.ancestors_with_self
                     if isinstance(w, Widget) and w.max_scroll_y), self)

    def _stay_in_window(self, _screen: Screen | None = None) -> None:
        """A smaller window, or fewer columns, keeps the row under the cursor.

        Only those. The mouse wheel is for looking: on a show's page it must not
        change which episode Enter plays.
        """
        row, window = self.highlighted_child, self.window()
        if row is None or not (window is self or self.screen.focused is self):
            return
        was, self._seat = self._seat, (
            row, window.size.height,
            row.virtual_region.y + (0 if window is self else self.virtual_region.y))
        if was is not None and was[0] is row and was != self._seat:
            window.scroll_to_widget(row, animate=False, immediate=True)

    def rows(self) -> list[ListItem]:
        """Every row the cursor can be on, from the top."""
        return [row for row in self.children if not row.disabled]

    def in_line(self) -> list[ListItem]:
        """The rows Up and Down pass through from here."""
        return self.rows()

    def here(self) -> ListItem | None:
        """The row under the cursor."""
        return self.highlighted_child

    def go_to(self, row: ListItem) -> None:
        there = row.parent
        there.index = there.children.index(row)
        self.screen.set_focus(there, scroll_visible=False)
        if row is self.rows()[0]:
            # What is above it comes back too. The row goes last, so in a window
            # too short for both it is the row you get.
            self.window().scroll_to(y=0, animate=False, immediate=True)
        row.scroll_visible(animate=False, immediate=True)

    def _move(self, rows: list[ListItem], to: int, step: int, edge: bool = False) -> None:
        """The cursor to ``rows[to]``, or the page along if it is there already."""
        if rows:
            row, seen = rows[to], self.window().region
            # There already, but the mouse wheel has gone past it: back to it.
            passed = (row.region.y < seen.y if step < 0
                      else row.region.bottom > seen.bottom)
            if passed or row is not self.here():
                self.go_to(row)
                return
        scroll_on(self, step, edge=edge)

    def action_cursor_down(self) -> None:
        self._along(1)

    def action_cursor_up(self) -> None:
        self._along(-1)

    def _along(self, step: int) -> None:
        # Clamped, not wrapped: wrapping throws the cursor from one end of a long
        # show to the other instead of moving it a step.
        rows, here = self.in_line(), self.here()
        to = rows.index(here) + step if here in rows else 0
        self._move(rows, max(0, min(to, len(rows) - 1)), step)

    def action_cursor_edge(self, end: int) -> None:
        self._move(self.rows(), end, 1 if end else -1, edge=True)

    def action_cursor_page(self, step: int) -> None:
        rows, here = self.in_line(), self.here()
        to = page_from([row.region.y for row in rows], rows.index(here), step,
                       self.window().size.height) if here in rows else 0
        self._move(rows, to, step)


class EpisodeItem:
    """One episode, styled by state: watched (✓, dim), in-progress (▸ + a mini
    progress bar), up-next (▶, highlighted), plain unwatched (○), or
    not-yet-available (dim, with an air countdown)."""

    def __init__(self, number: float, *, watched: bool = False, resume_s: int = 0,
                 available: bool = True, progress_pct: int | None = None,
                 air_label: str | None = None, is_next: bool = False,
                 width: int = 4, downloaded: bool = False) -> None:
        self.number = number
        self.available = available
        self.watched = watched
        self.resume_s = resume_s
        self.progress_pct = progress_pct
        self.air_label = air_label
        self.is_next = is_next
        self.downloaded = downloaded
        self.width = width

    @property
    def cell(self) -> Content:
        """A glyph for its state, its number, and a slot for whether it is on disk.

        The same width for every episode of a show, 9 and 1175 alike, which is
        what lets them tile: 1175 to a line is not something anyone can use.

        "On disk" is a second, independent fact about an episode: it can be
        watched *and* downloaded, or unwatched and downloaded. It cannot share
        the glyph, which already carries watch state, so it gets a trailing slot
        of its own, a space when absent.
        """
        n = f"{self.number:g}".rjust(self.width)
        disk = ("⤓", "dim") if self.downloaded else " "
        if not self.available:
            return Content.assemble((f"· {n}", DISABLED), disk)
        if self.watched:
            return Content.assemble(("✓", "$success"), " ", (n, MUTED), disk)
        if self.progress_pct or self.resume_s:
            return Content.assemble((f"▸ {n}", "bold $accent"), disk)
        if self.is_next:
            return Content.assemble((f"▶ {n}", "bold $primary"), disk)
        return Content.assemble(("○", MUTED), f" {n}", disk)

    @property
    def detail(self) -> str:
        """The whole sentence: "Episode 5 · not on this source", the progress bar,
        the air countdown. The `list` layout has it in the row, and the others
        have it under the grid for the episode the cursor is on."""
        return self._sentence() + ("  [dim]· on disk[/dim]" if self.downloaded else "")

    def _sentence(self) -> str:
        n = f"{self.number:g}"
        if not self.available:
            # Why it can't be played. "Hasn't aired" and "this source doesn't
            # carry it" are different things, and calling both "not aired yet"
            # made a season that finished airing in 2025 claim its later episodes
            # were unreleased — when really the chosen source only had four.
            tail = self.air_label or "not on this source"
            return f"[{DISABLED}]·  Episode {n}  · {tail}[/]"
        if self.watched:
            return f"[$success]✓[/]  [{MUTED}]Episode {n}[/]"
        if self.progress_pct or self.resume_s:
            pct = self.progress_pct or 0
            bar = progress_bar(pct / 100, 10, color="$accent")
            return f"[b $accent]▸  Episode {n}[/]   {bar}  [$accent]{pct}%[/]"
        if self.is_next:
            return f"[b $primary]▶  Episode {n}[/]  [{MUTED}]· up next[/]"
        return f"[{MUTED}]○[/]  Episode {n}"


class EpisodeGrid(ScrollView, can_focus=True, inherit_bindings=False):
    """A show's episodes, as many across as fit, and a cursor that moves like one.

    It draws them itself. As a ListView each episode was two widgets, and Textual
    lays out every widget there is when one of them changes: ONE PIECE froze the
    app for seconds on the way in, and again at each mark. Now a thousand episodes
    cost what the ones in the window do.
    """

    BINDINGS = [
        Binding("up", "cursor_rows(-1)", show=False),
        Binding("down", "cursor_rows(1)", show=False),
        Binding("left", "cursor_step(-1)", show=False),
        Binding("right", "cursor_step(1)", show=False),
        Binding("enter", "select_cursor", show=False),
        Binding("k", "cursor_rows(-1)", show=False),
        Binding("j", "cursor_rows(1)", show=False),
        *_PAGE_KEYS,
    ]
    ALLOW_SELECT = False
    COMPONENT_CLASSES = {"episodes--cursor", "episodes--marker"}
    DEFAULT_CSS = """
    EpisodeGrid { overflow-x: hidden; text-wrap: nowrap; }
    """

    #: Which episode the cursor is on. Putting it where it already is counts:
    #: the mouse wheel may have gone past, or the episode may have changed.
    index: reactive[int | None] = reactive(None, always_update=True, init=False)

    class Highlighted(Message):
        """The cursor is on this episode."""

        def __init__(self, item: EpisodeItem) -> None:
            self.item = item
            super().__init__()

    class Selected(Message):
        """Enter, or a click, on this episode."""

        def __init__(self, item: EpisodeItem) -> None:
            self.item = item
            super().__init__()

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.items: list[EpisodeItem] = []
        self.columns = 1
        self._cell: int | None = None
        self._indent = 1
        #: The lines drawn so far, without the cursor.
        self._drawn: dict[int, Strip] = {}

    @property
    def current(self) -> EpisodeItem | None:
        """The episode under the cursor."""
        return None if self.index is None else self.items[self.index]

    def fill(self, items: list[EpisodeItem], index: int) -> None:
        """Show these episodes, with the cursor on the one at ``index``."""
        self.items = items
        self._lay_out()
        self.index = index

    def arrange(self, columns: int, cell: int | None = None, indent: int = 1) -> None:
        """Put them ``columns`` across, each ``cell`` wide.

        Without a width an episode has the row to itself, and is spelled out in it.
        """
        if (columns, cell, indent) != (self.columns, self._cell, self._indent):
            self.columns, self._cell, self._indent = columns, cell, indent
            self._lay_out()
            self._show_row()

    def _lay_out(self) -> None:
        self._drawn.clear()
        self.virtual_size = Size(0, -(-len(self.items) // self.columns))
        self.refresh()

    # -- drawing ------------------------------------------------------------ #
    def render_line(self, y: int) -> Strip:
        row = y + self.scroll_offset.y
        if row not in self._drawn:
            start = row * self.columns
            self._drawn[row] = self._draw(
                self.items[start:start + self.columns], self.visual_style)
        line = self._drawn[row]
        if self.index is not None and row == self.index // self.columns:
            cell = self._draw([self.items[self.index]],
                              self.get_visual_style("episodes--cursor"))
            if self.has_focus:
                bar = self.get_visual_style("episodes--cursor", "episodes--marker")
                cell = Strip.join([Strip([Segment("█", bar.rich_style)], 1), cell.crop(1)])
            at = self.index % self.columns * cell.cell_length
            line = Strip.join([line.crop(0, at), cell, line.crop(at + cell.cell_length)])
        return line.adjust_cell_length(
            self.scrollable_content_region.width, self.visual_style.rich_style)

    def _draw(self, items: list[EpisodeItem], style: Style) -> Strip:
        """These side by side, each behind the column a row keeps for the marker."""
        width = self._cell or self.scrollable_content_region.width
        before = " " * (1 + self._indent)
        cells = [Content.assemble(before, Content.from_markup(item.detail)
                                  if self._cell is None else item.cell)
                 for item in items]
        line = Content("").join(
            [cell.truncate(width, ellipsis=True, pad=True) for cell in cells])
        strips = Visual.to_strips(self, line, width * len(items), 1, style)
        return strips[0] if strips else Strip.blank(0)

    def notify_style_update(self) -> None:
        self._drawn.clear()  # another theme
        super().notify_style_update()

    def on_resize(self) -> None:
        self._drawn.clear()  # a spelled-out episode is as wide as the row
        self._show_row()

    # -- the cursor --------------------------------------------------------- #
    def validate_index(self, index: int | None) -> int | None:
        if index is None or not self.items:
            return None
        return max(0, min(index, len(self.items) - 1))

    def watch_index(self, old: int | None, new: int | None) -> None:
        for i in {old, new} - {None}:
            self.refresh_line(i // self.columns)
        if new is not None:
            self._show_row()
            self.post_message(self.Highlighted(self.items[new]))

    @property
    def cursor_region(self) -> Region:
        """Where on the screen the cursor is, or would be if there were room."""
        x, y, width, _ = self.scrollable_content_region
        row, column = divmod(self.index or 0, self.columns)
        cell = self._cell or width
        return Region(x + column * cell, y + row - self.scroll_offset.y, cell, 1)

    def _seen(self) -> Region:
        """As much of the list as the page has in its window."""
        region = self.scrollable_content_region
        for box in self.ancestors:
            if isinstance(box, Widget):
                region = region.intersection(box.region)
        return region

    def _show_row(self) -> None:
        """Keep the cursor's row in the list's own window."""
        if self.index is not None and self.size:
            self.scroll_to_region(Region(0, self.index // self.columns, 1, 1),
                                  animate=False, force=True, immediate=True)

    def show_cursor(self) -> None:
        """Keep it in the page's window too, which can be shorter than the list."""
        if self.index is None:
            return
        self._show_row()
        page = next((box for box in self.ancestors
                     if isinstance(box, Widget) and box.max_scroll_y), None)
        if page is None:
            return
        down = 0  # the page, to the top of the list
        for box in self.ancestors_with_self:
            if box is page:
                break
            down += box.virtual_region.y
        row = self.index // self.columns
        if row == 0:
            # What is above it comes back too. The row goes last, so in a window
            # too short for both it is the row you get.
            page.scroll_to(y=0, animate=False, immediate=True)
        page.scroll_to_region(Region(0, down + row - self.scroll_offset.y, 1, 1),
                              animate=False, immediate=True)

    def _move(self, to: int, step: int, *, edge: bool = False) -> None:
        """The cursor to ``to``, or the page along if it is there already."""
        here, seen = self.cursor_region, self._seen()
        # There already, but the mouse wheel has gone past it: back to it.
        passed = here.y < seen.y if step < 0 else here.bottom > seen.bottom
        if self.items and (passed or to != self.index):
            self.index = to
            self.show_cursor()
        else:
            scroll_on(self, step, edge=edge)

    def action_cursor_rows(self, step: int) -> None:
        here, last = self.index or 0, len(self.items) - 1
        # No further than there are rows, so never from one end to the other. The
        # last row is often short: Down lands on its last episode.
        row = max(0, min(here // self.columns + step, last // self.columns))
        self._move(min(row * self.columns + here % self.columns, last), step)

    def action_cursor_page(self, step: int) -> None:
        # One row less than there is room for: the row you leave stays in sight.
        self.action_cursor_rows(step * max(1, self._seen().height - 1))

    def action_cursor_edge(self, end: int) -> None:
        self._move(len(self.items) - 1 if end else 0, 1 if end else -1, edge=True)

    def action_cursor_step(self, step: int) -> None:
        if self.index is not None:
            self.index += step
            self.show_cursor()

    def action_select_cursor(self) -> None:
        if self.current:
            self.post_message(self.Selected(self.current))

    def on_click(self, event: events.Click) -> None:
        at = event.get_content_offset(self)
        if at is None:
            return
        column = at.x // (self._cell or self.size.width)
        i = (at.y + self.scroll_offset.y) * self.columns + column
        if column < self.columns and i < len(self.items):
            self.index = i
            self.action_select_cursor()


# Fixed columns after the title: provider, episode count, audio. Fixed so the eye
# travels down a column instead of across rows of different lengths.
_SRC_PROVIDER_W = 12
_SRC_EPS_W = 8
_SRC_AUDIO_W = 4
_SRC_GAP = 2
_SRC_FIXED = _SRC_PROVIDER_W + _SRC_EPS_W + _SRC_AUDIO_W + 3 * _SRC_GAP


_SRC_HAS_W = 10


def source_columns(width: int, *, has_episode: bool = False) -> int:
    """Cells left for the title when a source row is ``width`` cells wide.

    ``has_episode`` reserves the extra "has episode N" column (TUI-08).
    """
    extra = _SRC_HAS_W + _SRC_GAP if has_episode else 0
    return max(16, width - _SRC_FIXED - extra - 3)  # 3: the row's marker gutter


def source_header(title_w: int, episode: float | None = None) -> str:
    """The column headings, aligned with `SourceItem`'s cells."""
    gap = " " * _SRC_GAP
    has = f"{gap}{fit(f'ep {episode:g}', _SRC_HAS_W)}" if episode is not None else ""
    return (f"[dim]{fit('title', title_w)}{gap}{fit('provider', _SRC_PROVIDER_W)}"
            f"{gap}{fit('eps', _SRC_EPS_W)}{gap}{fit('audio', _SRC_AUDIO_W)}{has}[/dim]")


class SourceItem(ListItem):
    """A ListItem for one provider entry in the source picker: one line, four
    fixed-width columns — title | provider | eps | sub/dub — and, when the
    picker was opened for a particular episode, a fifth saying whether this
    source lists it (``None`` = still checking)."""

    def __init__(self, source, title_w: int = 50, *, show_has: bool = False,
                 has_episode: bool | None = None) -> None:
        self.source = source
        self.show_has = show_has
        self.has_episode = has_episode
        self.quality_label: str | None = None  # "1080p · English subs", once measured
        self._static = Static(self._text(title_w))
        super().__init__(self._static)

    def _has_text(self) -> str:
        if self.has_episode is None:
            return "[dim]checking…[/dim]"
        return "[$success]has it[/]" if self.has_episode else "[$warning]not listed[/]"

    def _text(self, title_w: int) -> str:
        s = self.source
        gap = " " * _SRC_GAP
        eps = f"{s.episode_count} eps" if s.episode_count else "? eps"
        has = ""
        if self.show_has:
            plain = ("checking…" if self.has_episode is None
                     else "has it" if self.has_episode else "not listed")
            pad = " " * max(0, _SRC_HAS_W - len(plain))
            has = f"{gap}{self._has_text()}{pad}"
            if self.has_episode and self.quality_label:
                has += f"{gap}[$accent]{_lit(self.quality_label)}[/]"
        return (
            f"{_lit(fit(s.title, title_w))}{gap}"
            f"[$primary]{_lit(fit(s.provider, _SRC_PROVIDER_W))}[/]{gap}"
            f"[dim]{fit(eps, _SRC_EPS_W)}{gap}{fit(s.audio.value.lower(), _SRC_AUDIO_W)}[/dim]"
            f"{has}"
        )

    def set_has_episode(self, has: bool, title_w: int) -> None:
        self.has_episode = has
        self.relayout(title_w)

    def set_quality(self, label: str, title_w: int) -> None:
        """What this source measured at for the episode ("1080p · English subs")."""
        self.quality_label = label or None
        self.relayout(title_w)

    def relayout(self, title_w: int) -> None:
        self._static.update(self._text(title_w))
