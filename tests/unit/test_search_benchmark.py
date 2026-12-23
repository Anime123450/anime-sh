"""What people type, against what AniList really answers.

Each entry in ``fixtures/search_benchmark.json`` is a query, the show nearly
everyone means by it, and a slice of AniList's own response (recorded on
2026-12-23, in AniList's order). A ranking change that helps one query and
breaks another shows up here rather than on somebody's screen.

It exists because of "demon slayer". That played Onigiri, a 2016 short that has
the phrase among its crowd-sourced aliases, and nothing in the unit tests could
have said so: every one of them used titles made up to suit the rule it tested.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from anime_sh.app.search import SearchService, _ranked
from anime_sh.domain.models import Anime, AnimeId, Title

_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "search_benchmark.json").read_text("utf-8")
)


def _shows(query: str) -> list[Anime]:
    return [
        Anime(
            id=AnimeId(anilist=aid),
            title=Title(romaji=romaji, english=english, synonyms=tuple(synonyms)),
            popularity=popularity,
        )
        for aid, popularity, english, romaji, synonyms in _CASES[query]["shows"]
    ]


@pytest.mark.parametrize("query", sorted(_CASES))
def test_the_show_people_mean_comes_first(query):
    first = _ranked(_shows(query), query, 1)[0]

    assert first.id.anilist == _CASES[query]["expect"], first.title.preferred


async def test_the_best_match_is_chosen_from_more_than_anilists_first_five():
    """AniList lists the 2011 Hunter x Hunter well down its answer for "hxh".
    Asking for five candidates meant the ranker never saw it."""
    asked: list[int] = []

    class _Metadata:
        async def search(self, query, *, limit):
            asked.append(limit)
            return []

        async def trending(self, *, limit=30):
            return []

    await SearchService(_Metadata()).best_match("hxh")

    assert asked[0] >= 20
