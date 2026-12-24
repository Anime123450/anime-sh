"""My List screen: the user's AniList list, grouped by status.

Fetched live from the tracker on mount. Selecting an entry goes through the same
source picker as everywhere else, so playing from your list is one keystroke.
"""

from __future__ import annotations

import contextlib
import logging
from dataclasses import replace

from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import Label, ListItem, ListView, LoadingIndicator

from ..guard import guarded
from ..rows import GAP, Row, columns_for, title_target
from ..shell import ActionBar, TopBar, spaced
from ..widgets import AnimeItem, CursorList, Page
from .detail import DetailScreen

log = logging.getLogger(__name__)

# Friendly status → display order + label.
_ORDER = ["CURRENT", "REPEATING", "PAUSED", "PLANNING", "COMPLETED", "DROPPED"]
_LABEL = {
    "CURRENT": "Watching", "REPEATING": "Rewatching", "PAUSED": "Paused",
    "PLANNING": "Planning", "COMPLETED": "Completed", "DROPPED": "Dropped",
}


class _Group(CursorList):
    """One status group. Every key runs off its ends into the next group.

    Each group was its own ten-row box with its own scrollbar, and the cursor
    stopped dead at the bottom of one: reaching Planning meant knowing to press
    Tab. Now the groups grow to their full length, the page is the only thing
    that scrolls, and the cursor walks straight through: one list, one cursor.
    """

    BINDINGS = [
        Binding("tab", "next_group(1)", show=False),
        Binding("shift+tab", "next_group(-1)", show=False),
    ]

    def __init__(self, heading: Label) -> None:
        super().__init__()
        self.heading = heading

    def _groups(self) -> list[_Group]:
        return [w for w in self.parent.children if isinstance(w, _Group)]

    def rows(self) -> list[ListItem]:
        return [row for group in self._groups() for row in group.children]

    def here(self) -> ListItem | None:
        return next((row for group in self._groups()
                     if (row := group.highlighted_child)), None)

    def watch_index(self, old_index: int | None, new_index: int | None) -> None:
        super().watch_index(old_index, new_index)
        if new_index is not None:
            for group in self._groups():
                if group is not self:
                    group.index = None

    def go_to(self, row: ListItem, *, top: bool = False) -> None:
        super().go_to(row)
        group = row.parent
        if row is group.children[0]:
            # The first row brings the group's name with it. The row goes last,
            # so in a window too short for both it is the row you get.
            group.heading.scroll_visible(animate=False, top=top, immediate=True)
            row.scroll_visible(animate=False, immediate=True)

    def action_next_group(self, step: int) -> None:
        groups = self._groups()
        there = groups[(groups.index(self) + step) % len(groups)]
        self.go_to(there.children[0], top=True)


class MyListScreen(Screen):
    BINDINGS = [("escape", "app.pop_screen", "Back")]

    DEFAULT_CSS = """
    MyListScreen #mylist-body { padding: 0 2; }
    """

    def compose(self) -> ComposeResult:
        yield TopBar(id="topbar")
        with Page(id="mylist-body"):
            yield LoadingIndicator(id="mylist-loading")
        yield ActionBar(id="actionbar")

    def on_mount(self) -> None:
        self.title = "My List"
        with contextlib.suppress(Exception):
            width = self.size.width or 100
            # The screen's one heading was a Label reading "My List" directly
            # under a header that also read "My List". The bar says it now, and
            # the status groups below are the headings worth having.
            self.query_one("#topbar", TopBar).render_bar(
                "My List", width, hint="from AniList")
            self.query_one("#actionbar", ActionBar).render_actions(
                width, zoom=False, contextual=(("↵", "play"), ("esc", "back")))
        self._load()

    @work(exclusive=True, group="mylist")
    @guarded("Couldn't load your list")
    async def _load(self) -> None:
        try:
            entries = await self.app.services.tracker.fetch_list()
        except Exception as e:
            self.notify(f"Couldn't load your list: {e}", severity="error")
            entries = []
        try:
            self.query_one("#mylist-loading").remove()
        except Exception as e:
            log.debug("could not remove My List loading indicator: %s", e)
        body = self.query_one("#mylist-body", Page)
        if not entries:
            await body.mount(Label("[dim]Your list is empty.[/dim]"))
            return
        groups: dict[str, list] = {}
        for e in entries:
            groups.setdefault(e.status, []).append(e)
        order = [s for s in _ORDER if s in groups] + [
            s for s in groups if s not in _ORDER
        ]
        for status in order:
            rows = groups[status]
            heading = Label(
                f"{spaced(_LABEL.get(status, status.title()))}  {len(rows)}",
                # `shelf-label`, not the renamed-away `section`: these came
                # out as unstyled body text, indistinguishable from the rows
                # they were meant to be grouping.
                classes="shelf-label",
            )
            lv = _Group(heading)
            await body.mount(heading, lv)
            built = []
            for e in rows:
                total = e.anime.episode_count
                prog = f"{e.progress}/{total}" if total else f"{e.progress}"
                built.append((e, Row(
                    title=e.anime.title.preferred,
                    position=prog,
                    status=f"[$warning]★ {e.score:g}[/]" if e.score else "",
                    status_cells=len(f"★ {e.score:g}") if e.score else 0,
                )))
            # Sized to the titles this group actually holds, like every other
            # list on the home screen. Without it a group of short names reserved
            # the whole measure and left the score column marooned to the right.
            target = title_target([r for _, r in built])
            cols = columns_for(self.size.width or 100, target)
            if cols.status and not any(e.score for e, _ in built):
                # Nothing in this group is scored, so the score column was 16
                # empty cells while titles were cut short beside it. Give them
                # the room.
                cols = replace(cols, status=0, title=max(
                    cols.title, min(cols.title + GAP + cols.status, target or 0)))
            for e, row in built:
                lv.append(AnimeItem(
                    e.anime,
                    row,
                    cols,
                ))

        # The page used to open with focus on the scroll container, so Enter
        # did nothing until Tab found a list.
        with contextlib.suppress(Exception):
            first = self.query(_Group).first()
            first.go_to(first.children[0])

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        item = event.item
        if isinstance(item, AnimeItem):
            self.app.push_screen(DetailScreen(item.anime))
