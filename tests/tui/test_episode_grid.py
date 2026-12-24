"""Episodes are a grid, and the cursor moves like one.

The episode list rendered one episode per line: 28 stacked rows for Frieren on a
150-column terminal, and 1175 for ONE PIECE. A list of numbers is the one thing
that genuinely wants to tile, and tiling it is the difference between three rows
and a thousand.

Tiling forced two consequences worth pinning down. A grid cell has to be a fixed
width, so the sentence that used to sit in the row — "· not on this source", the
countdown, the progress bar — moved to a detail line under the grid. And the
cursor has to move by rows as well as by episodes.
"""

from __future__ import annotations

import contextlib

from textual.app import App, ComposeResult

from anime_sh.tui.widgets import EpisodeGrid, EpisodeItem


class _GridApp(App):
    def __init__(self) -> None:
        super().__init__()
        self.described: list[str] = []
        self.chosen: list[float] = []

    def compose(self) -> ComposeResult:
        yield EpisodeGrid()

    def on_episode_grid_highlighted(self, event: EpisodeGrid.Highlighted) -> None:
        self.described.append(event.item.detail)

    def on_episode_grid_selected(self, event: EpisodeGrid.Selected) -> None:
        self.chosen.append(event.item.number)


def _episodes(count: int, **state) -> list[EpisodeItem]:
    return [EpisodeItem(float(n), **state) for n in range(1, count + 1)]


@contextlib.asynccontextmanager
async def _grid(count: int, columns: int, *, at: int = 0, size=(110, 24)):
    app = _GridApp()
    async with app.run_test(size=size) as pilot:
        grid = app.query_one(EpisodeGrid)
        grid.arrange(columns, cell=9)
        grid.fill(_episodes(count), at)
        grid.focus()
        await pilot.pause()
        yield grid, pilot


def test_a_cell_carries_only_state_and_number():
    """Uniform width is what makes tiling possible at all."""
    cell = EpisodeItem(5.0).cell.plain
    assert "Episode" not in cell
    assert "5" in cell


def test_numbers_are_right_aligned_to_a_common_width():
    """9 and 1175 have to sit in the same grid without ragging the columns."""
    assert EpisodeItem(9.0).cell.cell_length == EpisodeItem(1175.0).cell.cell_length


def test_the_sentence_survives_on_the_item_even_though_the_cell_drops_it():
    """"not on this source" and "hasn't aired yet" are different facts, and the
    screen still has to be able to say which. The detail line is where they go —
    losing them to make room for a grid would be a bad trade."""
    unavailable = EpisodeItem(7.0, available=False, air_label="airs in 2d")
    assert "airs in 2d" in unavailable.detail
    assert "Episode 7" in unavailable.detail

    missing = EpisodeItem(8.0, available=False)
    assert "not on this source" in missing.detail


async def test_down_moves_a_whole_row():
    async with _grid(28, columns=12) as (grid, pilot):
        await pilot.press("down")
        assert grid.index == 12

        await pilot.press("up")
        assert grid.index == 0


async def test_right_and_left_move_one_episode_and_run_on_into_the_next_row():
    async with _grid(28, columns=12, at=11) as (grid, pilot):
        await pilot.press("right")
        assert grid.index == 12

        await pilot.press("left")
        assert grid.index == 11


async def test_the_cursor_clamps_rather_than_wrapping():
    """Wrapping in a grid throws the cursor corner to corner instead of moving it
    a step — disorienting in a way it never is in a flat list."""
    async with _grid(28, columns=12) as (grid, pilot):
        await pilot.press("up", "left")
        assert grid.index == 0, "moved above the first episode"

        await pilot.press("end")
        assert grid.index == 27
        await pilot.press("down", "right")
        assert grid.index == 27, "moved past the last episode"


async def test_a_partial_last_row_does_not_overshoot():
    """28 episodes in rows of 12 leaves a row of four. Stepping down from the
    middle of the second row must land on the last episode, not off the end."""
    # second row, ninth column: no episode beneath it
    async with _grid(28, columns=12, at=20) as (grid, pilot):
        await pilot.press("down")
        assert grid.index == 27


async def test_a_single_column_behaves_like_an_ordinary_list():
    async with _grid(5, columns=1) as (grid, pilot):
        await pilot.press("down")
        assert grid.index == 1


async def test_a_click_chooses_the_episode_under_the_mouse_however_far_down():
    async with _grid(1175, columns=12, at=600) as (grid, pilot):
        assert grid.scroll_offset.y
        # The third cell of the second row in the window.
        await pilot.click(grid, offset=(2 * 9 + 4, 1))
        await pilot.pause()
        number = (grid.scroll_offset.y + 1) * 12 + 3
        assert pilot.app.chosen == [number] and grid.current.number == number


async def test_a_click_beside_the_episodes_chooses_nothing():
    async with _grid(14, columns=12) as (grid, pilot):
        await pilot.click(grid, offset=(5 * 9, 1))  # the second row has two
        await pilot.click(grid, offset=(12 * 9 + 1, 0))  # past the last column
        await pilot.pause()
        assert pilot.app.chosen == [] and grid.index == 0


async def test_new_marks_are_drawn_and_described_without_moving_the_cursor():
    """What the grid keeps of a drawn cell must not outlive the episode's state."""
    async with _grid(12, columns=12, at=4) as (grid, pilot):
        assert "✓" not in grid.render_line(0).text
        grid.fill(_episodes(12, watched=True), 4)
        await pilot.pause()
        assert grid.render_line(0).text.count("✓") == 12
        assert "✓" in pilot.app.described[-1] and "Episode 5" in pilot.app.described[-1]


async def test_another_theme_recolours_the_episodes_already_drawn():
    def colours(grid):
        return {str(segment.style.bgcolor) for segment in grid.render_line(1)}

    async with _grid(28, columns=12) as (grid, pilot):
        before = colours(grid)
        pilot.app.theme = "catppuccin-latte"
        await pilot.pause()
        assert colours(grid).isdisjoint(before)


def test_a_downloaded_episode_is_marked_without_ragging_the_grid():
    """"On disk" is a second, independent fact: an episode can be watched *and*
    downloaded, or unwatched and downloaded, so it cannot share the glyph that
    already carries watch state. It gets a trailing slot — a space when absent,
    so every cell stays the same width and the columns stay columns.
    """
    plain = EpisodeItem(1.0).cell.plain
    on_disk = EpisodeItem(1.0, downloaded=True).cell.plain

    assert len(plain) == len(on_disk), "the marker changed the cell width"
    assert on_disk != plain, "a downloaded episode looks identical to one that isn't"


def test_every_episode_state_can_also_be_marked_on_disk():
    """Watched, in-progress, up-next and unavailable are all states an episode
    can be in while still sitting on disk. A marker that only works for one of
    them would be worse than none, because its absence would mean nothing."""
    states = {
        "watched": {"watched": True},
        "in progress": {"progress_pct": 40},
        "up next": {"is_next": True},
        "unavailable": {"available": False},
        "plain": {},
    }
    for name, state in states.items():
        bare = EpisodeItem(3.0, **state).cell.plain
        marked = EpisodeItem(3.0, **state, downloaded=True).cell.plain
        assert marked != bare, f"no on-disk marker for {name}"
        assert len(marked) == len(bare), f"width changed for {name}"


def test_the_detail_line_says_it_in_words():
    """The marker is a glyph in a 5-cell box; the line underneath is where it
    gets said in a way that needs no legend."""
    assert "on disk" in EpisodeItem(1.0, downloaded=True).detail
    assert "on disk" not in EpisodeItem(1.0).detail
