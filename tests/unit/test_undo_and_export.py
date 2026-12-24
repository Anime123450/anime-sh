"""Changing your mind, and taking your library with you.

Both exist so that nothing in anime-sh has to be done carefully, which means
these tests are about what must *not* be lost.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from anime_sh.app.library import LibraryService
from anime_sh.domain.errors import AnimeShError
from anime_sh.domain.models import Anime, AnimeId, Title, WatchProgress
from anime_sh.infra.db.database import Database
from anime_sh.infra.db.library import SqliteLibrary

from .test_cli_titles import FRIEREN, ONE_PIECE, world  # noqa: F401  (a fixture)

SHOW = Anime(id=AnimeId(anilist=1), title=Title(romaji="Show"), episode_count=12)
OTHER = Anime(id=AnimeId(anilist=2), title=Title(romaji="Other"), episode_count=12)
LAST_YEAR = datetime.now(timezone.utc) - timedelta(days=365)


@pytest.fixture
async def service(tmp_path):
    db = Database(tmp_path / "user.db", "migrations")
    yield LibraryService(SqliteLibrary(db))
    await db.close()


def _watched(episode, *, at=LAST_YEAR, position=1400, done=True, show=SHOW):
    return WatchProgress(show.id, float(episode), position, 1400, at, completed=done)


async def _rows(service, show=SHOW):
    return {p.episode: p for p in await service.progress_for(show.id)}


# -- undo ------------------------------------------------------------------- #

async def test_undoing_a_mark_puts_back_exactly_what_was_there(service):
    """Including the place you had reached in an episode, which a mark replaces."""
    before = [_watched(1), _watched(2, position=700, done=False)]
    for p in before:
        await service._library.save_progress(p)
    await service.mark_watched(SHOW, 12)
    assert len(await _rows(service)) == 12

    undone = await service.undo()

    assert undone == ("mark Show 2–12", ""), "episode 1 was watched already"
    assert list((await _rows(service)).values()) == before
    assert await service.undo() is None


async def test_an_episode_watched_after_the_mark_survives_undoing_it(service):
    await service.mark_watched(SHOW, 4)
    later = _watched(5, at=datetime.now(timezone.utc) + timedelta(minutes=1))
    await service._library.save_progress(later)

    await service.undo()

    assert list((await _rows(service)).values()) == [later]


async def test_undoing_one_show_leaves_the_others_alone(service):
    await service.mark_watched(OTHER, 3)
    await service.mark_watched(SHOW, 3)
    await service.undo()
    assert await _rows(service) == {}
    assert len(await _rows(service, OTHER)) == 3


async def test_changes_are_undone_newest_first(service):
    await service.mark_watched(SHOW, 3)
    await service.set_favorite(SHOW, True)
    await service.unmark(SHOW)
    labels = [(await service.undo())[0] for _ in range(3)]
    assert labels == ["clear progress in Show", "favorite Show", "mark Show 1–3"]
    assert await _rows(service) == {} and await service.favorites() == []


async def test_a_mark_reports_and_undoes_only_what_it_changed(service):
    await service.mark_watched(SHOW, 4)
    assert await service.mark_watched(SHOW, 6) == [5, 6]
    assert await service.mark_watched(SHOW, 6) == []
    assert await service.undo() == ("mark Show 5–6", "")
    assert len(await _rows(service)) == 4


async def test_undo_waits_for_the_change_before_it(service):
    """Pressed right after a mark, it did not find that mark yet and took back
    the change before it."""
    await service.set_favorite(OTHER, True)
    _, undone = await asyncio.gather(service.mark_watched(SHOW, 3), service.undo())
    assert undone == ("mark Show 1–3", "")
    assert [f.anime.id for f in await service.favorites()] == [OTHER.id]


async def test_pressing_favourite_twice_is_on_and_off(service):
    presses = [service.toggle_favorite(SHOW) for _ in range(2)]
    assert await asyncio.gather(*presses) == [True, False]
    assert await service.favorites() == []


async def test_a_mark_keeps_the_day_you_watched_an_episode(service):
    await service._library.save_progress(_watched(1))
    await service.mark_watched(SHOW, 3)
    assert (await _rows(service))[1.0].updated_at == LAST_YEAR


async def test_a_change_that_fails_half_way_changes_nothing(service):
    await service._library.save_progress(_watched(1))
    broken = WatchProgress(SHOW.id, 2.0, "x", {}, LAST_YEAR, True)  # not storable
    with pytest.raises(Exception):  # noqa: B017  whatever SQLite calls it
        await service._library.edit(SHOW.id, "x", clear=True, save=[broken])
    assert list(await _rows(service)) == [1.0]
    assert await service.undo() is None


# -- export and import ------------------------------------------------------ #

@pytest.fixture
async def another(tmp_path):
    db = Database(tmp_path / "another.db", "migrations")
    yield LibraryService(SqliteLibrary(db))
    await db.close()


async def _fill(service):
    await service.mark_watched(SHOW, 3)
    await service.set_favorite(OTHER, True)
    await service._library.add_history(SHOW.id, 3.0, provider="p", seconds_watched=60)


async def test_a_library_survives_the_trip_to_another_machine(service, another):
    await _fill(service)
    data = json.loads(json.dumps(await service.export()))

    added = await another.import_(data)

    assert {t: added[t] for t in ("progress", "history", "favorites")} == {
        "progress": 3, "history": 1, "favorites": 1}
    assert await _rows(another) == await _rows(service)
    assert [f.anime.title.romaji for f in await another.favorites()] == ["Other"]
    assert (await another.history())[0].anime.title.romaji == "Show", "titles come too"


async def test_importing_twice_adds_nothing_the_second_time(service, another):
    await _fill(service)
    data = await service.export()
    await another.import_(data)
    assert set((await another.import_(data)).values()) == {0}
    assert len(await another.history()) == 1


async def test_the_newer_of_two_versions_of_an_episode_wins(service, another):
    old = _watched(1, position=100, done=False)
    new = _watched(1, at=LAST_YEAR + timedelta(days=1))
    await service._library.save_progress(old)
    await another._library.save_progress(new)

    await another.import_(await service.export())
    assert (await _rows(another))[1.0] == new, "an old copy replaced a newer one"

    await service.import_(await another.export())
    assert (await _rows(service))[1.0] == new


@pytest.mark.parametrize("damage, says", [
    (lambda d: d.update(format="something else"), "not a library exported by anime-sh"),
    (lambda d: d.update(version=99), "newer anime-sh"),
    (lambda d: d["progress"][2].update(updated_at="yesterday"), "row 3 of 'progress'"),
    (lambda d: d["progress"][0].update(updated_at="2026-01-01T00:00:00"), "no time zone"),
    (lambda d: d["history"][0].pop("anilist_id"), "row 1 of 'history'"),
    (lambda d: d["favorites"].append("x"), "row 2 of 'favorites'"),
])
async def test_a_damaged_file_changes_nothing(service, another, damage, says):
    await _fill(service)
    data = await service.export()
    damage(data)
    with pytest.raises(AnimeShError, match=says):
        await another.import_(data)
    assert await another._library.all_progress_rows() == []


# -- the commands ----------------------------------------------------------- #

def test_undo_from_the_command_line(world):  # noqa: F811
    world.watched(FRIEREN, 4)
    assert "`anime undo` brings it back" in world.run("unmark", "frieren").out
    assert "Undone: clear progress in Frieren" in world.run("undo").out
    world.run("play", "frieren")
    assert world.played == [(3, 5)]
    assert world.run("undo").code == 1


class _AniListAccount:
    """What AniList says, and what it was told."""

    name = "anilist"

    def __init__(self, progress):
        self.progress = progress

    async def pull(self):
        now = datetime.now(timezone.utc)
        return [WatchProgress(FRIEREN.id, float(self.progress), 0, 0, now, True)
                ] if self.progress else []

    async def push(self, progress, *, total=None, lower=False):
        if progress.episode < self.progress and not lower:
            return False
        self.progress = int(progress.episode)
        return True


def test_undoing_a_mark_takes_it_back_from_anilist_too(world):  # noqa: F811
    world.tracker = _AniListAccount(5)
    world.run("mark", "frieren", "12")
    assert world.tracker.progress == 12
    assert "AniList is back at episode 5" in world.run("undo").out
    assert world.tracker.progress == 5


def test_repeating_a_mark_says_so_and_is_not_a_change_to_undo(world):  # noqa: F811
    world.tracker = _AniListAccount(5)
    world.run("mark", "frieren", "12")
    assert "You have already watched Frieren" in world.run("mark", "frieren", "12").out
    assert "AniList is back at episode 5" in world.run("undo").out


def test_a_show_that_was_not_on_anilist_is_mentioned(world):  # noqa: F811
    world.tracker = _AniListAccount(0)
    world.run("mark", "frieren", "12")
    assert "remove it there" in world.run("undo").out


def test_export_and_import_from_the_command_line(world, tmp_path):  # noqa: F811
    world.watched(ONE_PIECE, 1100)
    file = tmp_path / "mine.json"
    assert "Saved 1 episode, 0 plays" in world.run("export", str(file)).out
    assert json.loads(world.run("export").raw)["format"] == "anime-sh library"
    world.run("unmark", "one", "piece")
    assert "Added 1 episode," in world.run("import", str(file)).out
    assert "already has all of that" in world.run("import", str(file)).out


def test_importing_the_wrong_file_is_explained(world, tmp_path):  # noqa: F811
    file = tmp_path / "x.json"
    file.write_text("hello")
    from typer.testing import CliRunner

    from anime_sh.cli.main import app
    result = CliRunner().invoke(app, ["import", str(file)])
    assert isinstance(result.exception, AnimeShError)
    assert "x.json is not a JSON file" in str(result.exception)
