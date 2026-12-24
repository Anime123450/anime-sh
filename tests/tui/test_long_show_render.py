"""A thousand-episode show opens like a twelve-episode one.

Every episode used to be two widgets. Textual lays out every widget there is when
one of them changes, so ONE PIECE froze the app for seconds on the way in, again
when the sources answered, and again at each mark.

Timing is not asserted: it is the reason for the grid drawing its own cells, not
something a test should race on. What is asserted is what the time went on.
"""

from __future__ import annotations

from anime_sh.tui.screens.detail import DetailScreen
from anime_sh.tui.widgets import EpisodeGrid, EpisodeItem

from .test_app import _anime, _make_app
from .workers import wait_for_workers


async def _open(app, pilot, **kwargs) -> DetailScreen:
    detail = DetailScreen(**kwargs)
    await app.push_screen(detail)
    await pilot.pause()
    await wait_for_workers(app)
    await pilot.pause()
    return detail


async def test_a_long_show_is_no_more_widgets_than_a_short_one():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        short = await _open(app, pilot, anime=_anime(1, "Frieren", eps=12))
        few = len(short.query("*"))
        long = await _open(app, pilot, anime=_anime(1, "ONE PIECE", eps=1175))
        assert len(long.query_one(EpisodeGrid).items) == 1175
        # Its episodes want a scrollbar, and nothing else.
        assert len(long.query("*")) <= few + 1


async def test_only_the_episodes_in_the_window_are_drawn(monkeypatch):
    drawn = set()
    cell = EpisodeItem.cell.fget
    monkeypatch.setattr(EpisodeItem, "cell", property(lambda self: (
        drawn.add(self.number), cell(self))[1]))
    app, _ = _make_app()
    async with app.run_test(size=(80, 24)) as pilot:
        detail = await _open(app, pilot, anime=_anime(1, "ONE PIECE", eps=1175))
        grid = detail.query_one(EpisodeGrid)
        assert 0 < len(drawn) <= grid.columns * grid.size.height


async def test_the_cursor_lands_on_the_next_episode_far_into_a_long_show():
    app, _ = _make_app()
    async with app.run_test() as pilot:
        detail = await _open(app, pilot, anime=_anime(1, "ONE PIECE", eps=1175),
                             resume_episode=1090.0)
        grid = detail.query_one(EpisodeGrid)
        assert grid.current.number == 1090
        assert grid.cursor_region in grid.region, "it is not in the window"
