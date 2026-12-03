"""Small list-item widgets that carry domain objects alongside their label."""

from __future__ import annotations

from dataclasses import replace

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


class EpisodeGrid(ListView):
    """A ListView laid out as a grid, whose cursor moves like one.

    A ListView cursor is linear, so Down goes to the next *item* — which, once
    the items are tiled into columns, reads as moving one cell to the right.
    Overriding the cursor actions here rather than binding Up/Down on the screen
    is what actually works: the focused widget's own bindings are consulted
    before the screen's, so a screen-level Down never fires while the list has
    focus. (Verified the hard way — the screen binding moved the cursor by one.)

    `columns` is set by whoever sizes the grid; 1 keeps this behaving exactly
    like an ordinary list until then.
    """

    columns = 1

    def _step(self, delta: int) -> None:
        count = len(self.children)
        if not count or self.index is None:
            return
        # Clamped, not wrapped: in a grid, wrapping throws the cursor corner to
        # corner instead of moving it a step.
        self.index = max(0, min(count - 1, self.index + delta))

    def action_cursor_down(self) -> None:
        self._step(self.columns)

    def action_cursor_up(self) -> None:
        self._step(-self.columns)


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
