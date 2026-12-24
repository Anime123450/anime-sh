"""Small list-item widgets that carry domain objects alongside their label."""

from __future__ import annotations

from dataclasses import replace

from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.screen import Screen
from textual.widget import Widget
from textual.widgets import Label, ListItem, ListView, Static

from ..domain.models import Anime
from .format import progress_bar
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
        Binding("pagedown", "cursor_page(1)", show=False),
        Binding("pageup", "cursor_page(-1)", show=False),
        Binding("home,g", "cursor_edge(0)", show=False),
        Binding("end,G", "cursor_edge(-1)", show=False),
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
        for box in self.ancestors_with_self:
            if isinstance(box, Widget) and box.allow_vertical_scroll and (
                box.scroll_y < box.max_scroll_y if step > 0 else box.scroll_y > 0
            ):
                far = box.max_scroll_y if edge else box.size.height
                box.scroll_relative(y=step * far, animate=False)
                return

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


class EpisodeGrid(CursorList):
    """A list laid out as a grid, whose cursor moves like one.

    A ListView cursor is linear, so Down goes to the next *item* — which, once
    the items are tiled into columns, reads as moving one cell to the right.

    `columns` is set by whoever sizes the grid; 1 keeps this behaving exactly
    like an ordinary list until then.
    """

    columns = 1

    def in_line(self) -> list[ListItem]:
        cells = list(self.children)
        if not cells or self.index is None:
            return cells
        line = cells[self.index % self.columns::self.columns]
        # The last row is often short. Down lands on its last episode.
        return line if (len(cells) - 1) // self.columns < len(line) else [*line, cells[-1]]


class EpisodeItem(ListItem):
    """A ListItem for a single episode, styled by state: watched (✓, dim),
    in-progress (▸ + a mini progress bar), up-next (▶, highlighted), plain
    unwatched (○), or not-yet-available (dim, with an air countdown)."""

    def __init__(self, number: float, *, watched: bool = False, resume_s: int = 0,
                 available: bool = True, progress_pct: int | None = None,
                 air_label: str | None = None, is_next: bool = False,
                 width: int = 4, downloaded: bool = False,
                 layout: str = "grid") -> None:
        self.number = number
        self.available = available
        self.watched = watched
        self.progress_pct = progress_pct
        self.is_next = is_next
        self.downloaded = downloaded
        # The full sentence — "Episode 5 · not on this source", the progress bar,
        # the air countdown — is kept, but it no longer lives in the cell. A
        # variable-length label cannot tile into a grid, and a one-per-line list
        # of 1175 ONE PIECE episodes is not something anyone can use. The cell
        # carries state and number; the screen shows this line for whichever
        # episode the cursor is on.
        self.detail = self._label(
            number, watched, resume_s, available, progress_pct, air_label, is_next
        )
        if downloaded:
            self.detail += "  [dim]· on disk[/dim]"
        # Both renderings already existed — the tiled cell, and the sentence
        # under the grid. The `list` layout is that sentence promoted back into
        # the row it came from, which is what the screen looked like before the
        # grid and what some people would rather have: every episode's state
        # spelled out, at the cost of one line each.
        self.layout_name = layout
        super().__init__(Label(
            self.detail if layout == "list" else self._cell(
                number, watched, resume_s, available, progress_pct, is_next,
                width, downloaded,
            )
        ))

    @staticmethod
    def _cell(number, watched, resume_s, available, progress_pct, is_next, width,
              downloaded=False):
        """One uniform grid cell: a state glyph, the episode number, and a slot
        saying whether it is on disk.

        Right-aligned to a common width so the columns line up whatever the
        series length — 9 and 1175 sit in the same grid without ragging it.

        "On disk" is a second, independent fact about an episode: it can be
        watched *and* downloaded, or unwatched and downloaded. It cannot share
        the glyph, which already carries watch state, so it gets a trailing slot
        of its own — a space when absent, so every cell stays the same width and
        the grid keeps its columns.
        """
        n = f"{number:g}".rjust(width)
        disk = "[dim]⤓[/dim]" if downloaded else " "
        if not available:
            return f"[$text-disabled]· {n}[/]{disk}"
        if watched:
            return f"[$success]✓[/] [$text-muted]{n}[/]{disk}"
        if progress_pct or resume_s:
            return f"[b $accent]▸ {n}[/]{disk}"
        if is_next:
            return f"[b $primary]▶ {n}[/]{disk}"
        return f"[$text-muted]○[/] {n}{disk}"

    @staticmethod
    def _label(number, watched, resume_s, available, progress_pct, air_label, is_next):
        n = f"{number:g}"
        if not available:
            # Why it can't be played. "Hasn't aired" and "this source doesn't
            # carry it" are different things, and calling both "not aired yet"
            # made a season that finished airing in 2025 claim its later episodes
            # were unreleased — when really the chosen source only had four.
            tail = air_label or "not on this source"
            return f"[$text-disabled]·  Episode {n}  · {tail}[/]"
        if watched:
            return f"[$success]✓[/]  [$text-muted]Episode {n}[/]"
        if progress_pct or resume_s:
            pct = progress_pct or 0
            bar = progress_bar(pct / 100, 10, color="$accent")
            return f"[b $accent]▸  Episode {n}[/]   {bar}  [$accent]{pct}%[/]"
        if is_next:
            return f"[b $primary]▶  Episode {n}[/]  [$text-muted]· up next[/]"
        return f"[$text-muted]○[/]  Episode {n}"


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
