"""Typing a show's name, end to end: the real commands over a real database.

Only the network and the player are stood in for, so what is tested is what a
person sees: which show, which episode, what was said about it, and what the
exit code tells a script.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import typer
import typer.main
from typer.testing import CliRunner

from anime_sh.app.library import LibraryService
from anime_sh.app.search import SearchService
from anime_sh.cli import main as cli_main
from anime_sh.config import Config
from anime_sh.domain.errors import MetadataError, NoStreamsFound
from anime_sh.domain.models import Anime, AnimeId, Status, Title, WatchProgress
from anime_sh.infra.db.database import Database
from anime_sh.infra.db.library import SqliteLibrary

NOW = datetime.now(timezone.utc)


def _show(aid, title, *, episodes=12, popularity=100_000, **kw):
    kw.setdefault("status", Status.FINISHED)
    return Anime(id=AnimeId(anilist=aid), title=Title(romaji=title, english=title),
                 episode_count=episodes, popularity=popularity, **kw)


AOT = _show(1, "Attack on Titan", episodes=25, popularity=900_000)
AOT2 = _show(2, "Attack on Titan Season 2", popularity=700_000)
FRIEREN = _show(3, "Frieren: Beyond Journey's End", episodes=28)
ONE_PIECE = _show(4, "One Piece", episodes=None, status=Status.RELEASING,
                  next_airing_episode=1181, next_airing_at=NOW + timedelta(days=11, hours=1))
MOB = _show(5, "Mob Psycho 100")
SEQUEL = _show(6, "Frieren: Beyond Journey's End Season 2", episodes=10,
               status=Status.NOT_YET_RELEASED, next_airing_episode=1,
               next_airing_at=NOW + timedelta(days=30, hours=1))


class _AniList:
    shows = (AOT, AOT2, FRIEREN, ONE_PIECE, MOB, SEQUEL)
    sequels = {1: AOT2, 3: SEQUEL}
    down = False

    def _check(self):
        if self.down:
            raise MetadataError("AniList is down")

    async def search(self, query, *, limit=20):
        self._check()
        words = query.lower().split()
        return [a for a in self.shows if all(w in a.title.english.lower() for w in words)]

    async def popular(self, *, limit=500):
        return []

    async def trending(self, *, limit=30):
        return []

    async def get(self, anime_id):
        self._check()
        return next(a for a in self.shows if a.id == anime_id)

    async def sequel(self, anime_id):
        self._check()
        return self.sequels.get(anime_id.anilist)


class _World:
    """A machine: its database, its network, and what got played on it."""

    def __init__(self, tmp_path):
        self.path = tmp_path / "user.db"
        self.anilist = _AniList()
        self.played: list[tuple[int, float]] = []
        self.listed = 0  # times every provider was asked for its episode list
        self.available: list[float] = []
        self.fails: Exception | None = None
        self.tracker = None

    def container(self, *a, **k):
        db = Database(self.path, "migrations")
        library = SqliteLibrary(db)

        async def play_and_track(anime, episode, audio=None):
            if self.fails:
                raise self.fails
            self.played.append((anime.id.anilist, episode))

        async def available_episodes(anime, audio=None):
            self.listed += 1
            return self.available

        return SimpleNamespace(
            library=library, library_service=LibraryService(library),
            metadata=self.anilist, search=SearchService(self.anilist),
            tracker=self.tracker,
            playback=SimpleNamespace(play_and_track=play_and_track,
                                     available_episodes=available_episodes,
                                     set_on_event=lambda cb: None),
            download=SimpleNamespace(local_path=lambda a, e: None),
            aclose=db.close,
        )

    def watched(self, show, episode, *, position=None, minutes_ago=0):
        async def save():
            c = self.container()
            await c.library.save_anime(show)
            at = NOW - timedelta(minutes=minutes_ago)
            done = position is None
            await c.library.save_progress(WatchProgress(
                show.id, float(episode), 1400 if done else position, 1400, at, completed=done))
            await c.aclose()

        asyncio.run(save())

    def run(self, *argv):
        result = CliRunner().invoke(cli_main.app, list(argv))
        assert result.exception is None or isinstance(result.exception, SystemExit), (
            repr(result.exception))
        return SimpleNamespace(code=result.exit_code, out=" ".join(result.output.split()),
                               raw=result.output)


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = _World(tmp_path)
    monkeypatch.setattr(cli_main, "build_container", w.container)
    monkeypatch.setattr(cli_main, "load_config", lambda *a, **k: Config())
    return w


@pytest.mark.parametrize("words, played", [
    (["frieren"], (3, 1)),
    (["one", "piece", "1100"], (4, 1100)),
    (["one piece", "-e", "1100"], (4, 1100)),
    (["mob", "psycho", "100"], (5, 1)),
    (["mob", "psycho", "100", "e3"], (5, 3)),
    (["attack", "on", "titan", "s2e5"], (2, 5)),
])
def test_a_title_needs_no_quotes_and_no_flags(world, words, played):
    assert world.run("play", *words).code == 0
    assert world.played == [played]


def test_a_show_carries_on_from_where_you_left_it(world):
    world.watched(FRIEREN, 4)
    result = world.run("play", "frieren")
    assert world.played == [(3, 5)]
    assert "Episode 5" in result.out and "you finished 4" in result.out


def test_an_episode_left_half_way_says_where_it_picks_up(world):
    world.watched(FRIEREN, 4, position=760)
    result = world.run("play", "frieren")
    assert world.played == [(3, 4)]
    assert "resuming at 12:40" in result.out


def test_the_season_you_are_in_is_the_one_that_plays(world):
    world.watched(AOT2, 4)
    world.run("play", "attack", "on", "titan")
    assert world.played == [(2, 5)]


def test_a_finished_season_leads_into_the_next(world):
    world.watched(AOT, 25)
    result = world.run("play", "attack on titan")
    assert world.played == [(2, 1)]
    assert "You have finished Attack on Titan." in result.out


def test_an_episode_that_has_not_aired_is_named_with_its_date(world):
    world.watched(ONE_PIECE, 1180)
    result = world.run("play", "one", "piece")
    assert (result.code, world.played) == (1, [])
    assert "episode 1181 airs in 11d" in result.out


def test_playing_does_not_wait_for_every_provider_to_list_its_episodes(world):
    """That took 5 to 10 seconds before each episode, and only to print them."""
    world.run("play", "frieren", "5")
    assert (world.played, world.listed) == ([(3, 5)], 0)


def test_an_episode_past_the_end_says_what_there_is(world):
    world.available = [1.0, 2.0, 3.0]
    result = world.run("play", "frieren", "40")
    assert (result.code, world.played) == (1, [])
    assert "Episode 40 is not out. You can watch 1–3." in result.out


def test_a_source_ahead_of_anilist_is_still_playable(world):
    world.available = [float(n) for n in range(1, 41)]
    world.run("play", "frieren", "40")
    assert world.played == [(3, 40)]


def test_when_nothing_plays_the_message_says_what_to_do(world):
    world.fails = NoStreamsFound("no source worked")
    world.available = [1.0, 2.0]
    assert "You can watch 1–2." in world.run("play", "frieren", "5").out
    world.available = [5.0]
    result = world.run("play", "frieren", "5")
    assert result.code == 2 and "try again in a minute" in result.out


def test_resume_skips_a_show_you_have_caught_up_on(world):
    """It used to pick One Piece 1181, eleven days early, because that was the
    show watched last."""
    world.watched(FRIEREN, 4, minutes_ago=60)
    world.watched(ONE_PIECE, 1180)
    world.run("resume")
    assert world.played == [(3, 5)]


def test_resume_with_everything_caught_up_says_what_is_next(world):
    world.watched(ONE_PIECE, 1180)
    result = world.run("resume")
    assert (result.code, world.played) == (1, [])
    assert "caught up" in result.out and "One Piece: episode 1181 airs in 11d" in result.out


def test_continue_says_ready_only_when_it_is(world):
    world.watched(FRIEREN, 4, minutes_ago=60)
    world.watched(ONE_PIECE, 1180)
    result = world.run("continue")
    assert result.out.index("Frieren") < result.out.index("One Piece"), "watchable first"
    assert "ready" in result.out and "airs in 11d" in result.out

    rows = {r["title"]: r for r in json.loads(world.run("continue", "--json").raw)}
    assert rows["One Piece"]["state"] == "waiting" and rows["One Piece"]["airs_at"]
    assert rows["Frieren: Beyond Journey's End"]["state"] == "ready"


def test_unmark_clears_the_season_that_has_the_progress(world):
    """The best match for these words is season 1, which has none; it used to
    report "cleared 0" and leave season 2 as it was."""
    world.watched(AOT2, 12)
    result = world.run("unmark", "attack", "on", "titan")
    assert "Attack on Titan Season 2" in result.out
    assert json.loads(world.run("continue", "--json").raw) == []


def test_unmark_with_nothing_to_clear_says_so(world):
    assert "no progress in One Piece" in world.run("unmark", "one", "piece").out


def test_mark_takes_the_episode_as_a_word(world):
    world.run("mark", "frieren", "4")
    world.run("play", "frieren")
    assert world.played == [(3, 5)]


def test_mark_without_an_episode_asks_for_one(world):
    result = world.run("mark", "mob", "psycho", "100")
    assert result.code == 2 and "Which episode of Mob Psycho 100?" in result.out


def test_a_favorite_is_removed_by_the_name_it_was_added_under(world):
    world.run("favorite", "add", "attack", "on", "titan", "s2")
    result = world.run("favorite", "rm", "attack", "on", "titan")
    assert "Removed Attack on Titan Season 2" in result.out
    assert world.run("favorite", "rm", "attack", "on", "titan").code == 1


def test_a_search_with_no_results_is_not_an_empty_table(world):
    result = world.run("search", "asdkjhasd")
    assert result.code == 1 and "No anime found" in result.out
    assert json.loads(world.run("search", "asdkjhasd", "--json").raw) == []


def test_with_anilist_down_the_library_still_knows_your_shows(world):
    world.watched(MOB, 2)
    world.watched(FRIEREN, 28)
    world.anilist.down = True
    world.run("play", "mob", "psycho", "100")
    world.run("play", "frieren", "7")
    assert world.played == [(5, 3), (3, 7)]


@pytest.mark.parametrize("typed, runs", [
    (["one", "piece", "1100"], ["play", "one", "piece", "1100"]),
    (["stars", "align"], ["play", "stars", "align"]),
    (["watch", "frieren"], ["watch", "frieren"]),
    (["help"], ["--help"]),
    (["help", "mark"], ["mark", "--help"]),
])
def test_bare_words_are_a_show_and_help_is_help(monkeypatch, typed, runs):
    seen = []
    monkeypatch.setattr(cli_main.sys, "argv", ["anime", *typed])
    monkeypatch.setattr(cli_main, "app", _Recording(cli_main.app, seen))
    cli_main.main()
    assert seen == [runs]


@pytest.mark.parametrize("typed, meant", [
    (["serach", "naruto"], "anime search naruto"),
    (["add", "frieren"], "anime favorite add frieren"),
    (["hisotry"], "anime history"),
])
def test_a_mistyped_command_is_still_caught(monkeypatch, capsys, typed, meant):
    monkeypatch.setattr(cli_main.sys, "argv", ["anime", *typed])
    with pytest.raises(SystemExit) as stop:
        cli_main.main()
    assert stop.value.code == 2
    assert meant in " ".join(capsys.readouterr().err.split())


class _Recording:
    """The Typer app, except that running it only notes what would have run."""

    def __init__(self, app, seen):
        self._app, self._seen = app, seen

    def __getattr__(self, name):
        return getattr(self._app, name)

    def __call__(self):
        self._seen.append(cli_main.sys.argv[1:])


def test_tab_completes_the_shows_you_know_word_by_word(world, monkeypatch):
    world.watched(FRIEREN, 1)
    world.watched(ONE_PIECE, 1)
    monkeypatch.setattr("anime_sh.config.paths.user_db_path", lambda: world.path)
    words = cli_main._next_words
    assert words([], "") == ["frieren", "one"]
    assert words([], "FR") == ["frieren"]
    assert words(["one"], "p") == ["piece"]
    assert words(["frieren", "beyond"], "") == ["journey"]
    assert words(["one", "piece"], "") == []
    world.run("play", "frieren", "beyond", "journey", "s", "end")
    assert world.played == [(3, 2)], "what Tab offers has to work"


def test_tab_offers_shows_beside_commands(world, monkeypatch):
    """Through the shell protocol, since that is where the two meet."""
    world.watched(FRIEREN, 1)
    monkeypatch.setattr("anime_sh.config.paths.user_db_path", lambda: world.path)

    def tab(line, position):
        return CliRunner().invoke(cli_main.app, [], prog_name="anime", env={
            "_ANIME_COMPLETE": "complete_bash", "COMP_WORDS": line,
            "COMP_CWORD": str(position)}).output.split()

    assert tab("anime f", 1) == ["favorite", "frieren"]
    assert tab("anime frieren b", 2) == ["beyond"]
    assert tab("anime play fri", 2) == ["frieren"]


def test_tab_in_an_empty_home_does_not_create_a_library(tmp_path):
    from anime_sh.infra.db.titles import known_titles
    assert known_titles(tmp_path / "none.db") == []
    assert not (tmp_path / "none.db").exists()


def test_every_command_has_a_place_in_the_help():
    placed = " ".join(cli_main._PANELS.values()).split()
    commands = typer.main.get_command(cli_main.app).commands
    assert sorted(placed) == sorted(n for n, c in commands.items() if not c.hidden)
