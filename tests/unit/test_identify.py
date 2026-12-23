"""Which show a title means, given what you are already watching."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from anime_sh.app.identify import find_place, identify
from anime_sh.domain.errors import MetadataError
from anime_sh.domain.models import Anime, AnimeId, Status, Title, WatchProgress
from anime_sh.domain.next_up import State
from anime_sh.domain.request import parse_request


def _show(aid, title, *, romaji=None, year=None, episodes=12):
    return Anime(id=AnimeId(anilist=aid), title=Title(romaji=romaji or title, english=title),
                 year=year, episode_count=episodes, status=Status.FINISHED)


AOT1 = _show(1, "Attack on Titan", romaji="Shingeki no Kyojin", episodes=25)
AOT2 = _show(2, "Attack on Titan Season 2", romaji="Shingeki no Kyojin 2")
AOT3 = _show(3, "Attack on Titan Season 3 Part 2")
ONE_PIECE = _show(4, "One Piece", episodes=None)
MOB = _show(5, "Mob Psycho 100")
HXH_OLD = _show(6, "Hunter x Hunter", year=1999)
HXH_NEW = _show(7, "Hunter x Hunter (2011)", year=2011)
MONSTER = _show(8, "Monster")
MUSUME = _show(9, "Monster Musume: Everyday Life with Monster Girls")
FRIEREN = _show(10, "Frieren: Beyond Journey's End", romaji="Sousou no Frieren")
REZERO = _show(11, "Re:ZERO -Starting Life in Another World-")


class _Search:
    """Answers from a fixed table, the way AniList answers a query."""

    def __init__(self, **answers):
        self.answers = {k.replace("_", " "): v for k, v in answers.items()}
        self.asked: list[str] = []

    async def search(self, query, *, limit=20):
        self.asked.append(query)
        return [SimpleNamespace(anime=a) for a in self.answers.get(query, [])]

    async def best_match(self, query):
        found = await self.search(query)
        return found[0].anime if found else None


class _Library:
    def __init__(self, *going, watched=()):
        self._going = going
        self._watched = dict(watched)

    async def continue_watching(self, *, limit=20):
        return [SimpleNamespace(anime=a) for a in self._going]

    async def progress_for(self, anime_id):
        done = self._watched.get(anime_id.anilist, 0)
        now = datetime.now(timezone.utc)
        return [WatchProgress(anime_id, float(n), 1, 1, now, True) for n in range(1, done + 1)]


async def _identify(typed, search, library=None):
    found = await identify(parse_request(typed), search, library or _Library())
    return (found.anime.id.anilist, found.episode) if found else None


async def test_the_season_you_are_in_is_the_one_you_mean():
    search = _Search(attack_on_titan=[AOT1])
    assert await _identify("attack on titan", search, _Library(AOT2)) == (2, None)
    assert search.asked == [], "your own library already answered"


async def test_the_most_recent_season_wins_when_two_are_going():
    assert await _identify("attack on titan", _Search(), _Library(AOT3, AOT2)) == (3, None)


async def test_naming_season_one_gets_season_one():
    search = _Search(attack_on_titan=[AOT1])
    assert await _identify("attack on titan s1e4", search, _Library(AOT2)) == (1, 4)


async def test_being_mid_way_through_one_show_does_not_capture_another():
    search = _Search(monster=[MONSTER])
    assert await _identify("monster", search, _Library(MUSUME)) == (8, None)


@pytest.mark.parametrize("typed, show", [
    ("frieren", FRIEREN), ("sousou no frieren", FRIEREN),
    ("frieren beyond journey's end", FRIEREN), ("re zero", REZERO), ("rezero", None),
])
async def test_a_show_in_progress_answers_to_the_names_people_use(typed, show):
    found = await _identify(typed, _Search(), _Library(FRIEREN, REZERO))
    assert found == ((show.id.anilist, None) if show else None)


async def test_a_number_the_catalogue_does_not_know_is_an_episode():
    search = _Search(one_piece=[ONE_PIECE])
    assert await _identify("one piece 1100", search) == (4, 1100)


async def test_a_number_that_belongs_to_the_title_stays_in_it():
    search = _Search(mob_psycho_100=[MOB], mob_psycho=[MOB])
    assert await _identify("mob psycho 100", search) == (5, None)
    assert await _identify("mob psycho 100", _Search(), _Library(MOB)) == (5, None)
    assert await _identify("mob psycho 100 e3", search) == (5, 3)


async def test_a_year_picks_the_version_from_that_year():
    search = _Search(hunter_x_hunter=[HXH_NEW, HXH_OLD])
    assert await _identify("hunter x hunter 1999", search) == (6, None)


async def test_nothing_found_is_none():
    assert await _identify("asdkjhasd", _Search()) is None


class _Metadata:
    def __init__(self, sequels=(), error=False):
        self._sequels, self._error = dict(sequels), error

    async def sequel(self, anime_id):
        if self._error:
            raise MetadataError("offline")
        return self._sequels.get(anime_id.anilist)


async def test_after_the_finale_comes_the_next_season():
    library = _Library(watched={1: 25, 2: 4})
    place = await find_place(AOT1, library, _Metadata({1: AOT2}))
    assert (place.anime, place.up_next.episode) == (AOT2, 5)
    assert place.finished == (AOT1,)


async def test_a_finished_show_with_no_sequel_says_so():
    place = await find_place(AOT1, _Library(watched={1: 25}), _Metadata())
    assert (place.anime, place.up_next.state) == (AOT1, State.FINISHED)


async def test_finished_is_still_the_answer_when_anilist_is_down():
    place = await find_place(AOT1, _Library(watched={1: 25}), _Metadata(error=True))
    assert place.up_next.state is State.FINISHED


async def test_a_loop_in_the_sequel_data_ends():
    library = _Library(watched={1: 25, 2: 12})
    place = await find_place(AOT1, library, _Metadata({1: AOT2, 2: AOT1}))
    assert place.up_next.state is State.FINISHED
