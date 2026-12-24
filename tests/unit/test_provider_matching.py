"""Title matching + the shared search-term fan-out (F5, F6).

The old per-provider loop broke on the first term that returned *anything*, so a
term that surfaced only a recap or a sequel hid the term that found the show.
These pin the replacement: every term runs, results merge, the right season
wins, and a slow/failed term cannot sink a good answer.
"""

from __future__ import annotations

import asyncio

import pytest

from anime_sh.domain.models import Anime, AnimeId, Audio, Title
from anime_sh.providers import _matching as m
from anime_sh.providers.anizone.provider import AnizoneProvider
from anime_sh.providers.blogger_sites import AnimepaheChProvider, ZorotvProvider
from anime_sh.providers.hianime.provider import HianimeProvider

KAIJU = Anime(
    id=AnimeId(anilist=153288),
    title=Title(romaji="Kaijuu 8-gou", english="Kaiju No. 8"),
)
DANDADAN = Anime(
    id=AnimeId(anilist=171018), title=Title(romaji="Dandadan", english="DAN DA DAN")
)


# -- F6: short titles --------------------------------------------------------- #
def test_short_unrelated_title_no_longer_matches():
    # zorotv matched "DAN DA DAN" to "Wandance" (ratio 0.625 on 8 characters).
    assert m.pair_score(m.norm("DAN DA DAN"), m.norm("Wandance")) == 0.0
    items = [{"id": "wandance", "title": "Wandance"}]
    assert m.scored_matches(DANDADAN, items) == []


@pytest.mark.parametrize(
    ("target", "title"),
    [
        ("Dandadan", "DAN DA DAN"),          # spacing only
        ("Bleach", "Bleach"),                 # exact, very short
        ("Haikyuu!!", "Haikyu!!"),           # one letter
        ("One Piece", "One Piece (Dub)"),    # release wording
        ("Dandadan", "Dandadan English Subbed"),
        ("Oshi no Ko", "【Oshi No Ko】"),     # punctuation only
        ("Sousou no Frieren", "Frieren: Beyond Journey's End Sousou no Frieren"),
    ],
)
def test_legitimate_short_matches_still_pass(target, title):
    anime = Anime(id=AnimeId(anilist=1), title=Title(romaji=target))
    got = m.scored_matches(anime, [{"id": "x", "title": title}])
    assert got and got[0]["_score"] >= m.MATCH_THRESHOLD


def test_long_titles_keep_the_plain_threshold():
    # >= 12 characters: unchanged behaviour, so near-matches still surface.
    a, b = m.norm("Kimetsu no Yaiba"), m.norm("Kimetsu no Yaiba: Mugen Train")
    assert m.pair_score(a, b) >= m.MATCH_THRESHOLD


def test_alt_title_lists_are_scored():
    anime = Anime(id=AnimeId(anilist=1), title=Title(romaji="Sousou no Frieren"))
    item = {"id": "x", "title": "Unrelated Name", "alts": ["Sousou no Frieren"]}
    assert m.scored_matches(anime, [item])[0]["_score"] == 1.0


def test_two_titles_are_compared_once(monkeypatch):
    # Every site lists the same few shows, and each search term scores them again.
    compared = []
    real = m.SequenceMatcher
    monkeypatch.setattr(
        m, "SequenceMatcher", lambda *pair: compared.append(pair) or real(*pair))
    m.pair_score.cache_clear()
    answers = [
        m.scored_matches(KAIJU, [{"id": site, "title": "Kaiju No. 8 (Dub)"}])
        for site in "abc"
    ]
    assert [a[0]["_score"] for a in answers] == [answers[0][0]["_score"]] * 3
    assert compared
    assert len(compared) == len(set(compared))


# -- F5: gather_terms --------------------------------------------------------- #
def _fetcher(by_term: dict[str, list[dict]], delays: dict[str, float] | None = None):
    calls: list[str] = []

    async def fetch(term: str) -> list[dict]:
        calls.append(term)
        await asyncio.sleep((delays or {}).get(term, 0))
        out = by_term[term]
        if isinstance(out, Exception):
            raise out
        return out

    return fetch, calls


async def test_a_later_term_beats_an_earlier_wrong_answer():
    fetch, calls = _fetcher({
        "Kaijuu 8-gou": [{"id": "s2", "title": "Kaiju No. 8 S2"}],
        "Kaiju No. 8": [
            {"id": "s2", "title": "Kaiju No. 8 S2"},
            {"id": "s1", "title": "Kaiju No. 8"},
        ],
    })
    got = await m.gather_terms(KAIJU, fetch)
    assert sorted(calls) == ["Kaiju No. 8", "Kaijuu 8-gou"]  # both ran
    assert {i["id"] for i in got} == {"s1", "s2"}             # merged by id
    best = m.season_first(KAIJU, got)[0]
    assert best["id"] == "s1"                                 # right season leads


def test_season_first_demotes_a_higher_scoring_sequel():
    items = [
        {"id": "s2", "title": "Kaiju No. 8 S2", "_score": 0.95},
        {"id": "s1", "title": "Kaiju No. 8", "_score": 0.90},
    ]
    assert [i["id"] for i in m.season_first(KAIJU, items)] == ["s1", "s2"]


async def test_recap_does_not_beat_the_show():
    fetch, _ = _fetcher({
        "Kaijuu 8-gou": [{"id": "recap", "title": "Kaijuu 8 Gou Dai 1 Ki Soushuuhen"}],
        "Kaiju No. 8": [{"id": "ufvai0i2", "title": "Kaijuu 8 Gou"}],
    })
    got = m.season_first(KAIJU, await m.gather_terms(KAIJU, fetch))
    assert got[0]["id"] == "ufvai0i2"


async def test_stops_early_on_a_decisive_right_season_hit():
    fetch, _ = _fetcher(
        {"Kaijuu 8-gou": [{"id": "s1", "title": "Kaijuu 8-gou"}],
         "Kaiju No. 8": [{"id": "s1", "title": "Kaiju No. 8"}]},
        delays={"Kaiju No. 8": 5.0},
    )
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    got = await m.gather_terms(KAIJU, fetch)
    assert got[0]["id"] == "s1" and loop.time() - t0 < 1.0  # did not wait 5s


async def test_deadline_returns_what_arrived():
    fetch, _ = _fetcher(
        {"Kaijuu 8-gou": [],
         "Kaiju No. 8": [{"id": "s1", "title": "Kaiju No. 8 S2"}]},
        delays={"Kaijuu 8-gou": 30.0},
    )
    got = await m.gather_terms(KAIJU, fetch, deadline_s=0.2)
    assert [i["id"] for i in got] == ["s1"]


async def test_one_failing_term_is_skipped_but_all_failing_raises():
    boom = RuntimeError("503")
    fetch, _ = _fetcher({
        "Kaijuu 8-gou": boom,
        "Kaiju No. 8": [{"id": "s1", "title": "Kaiju No. 8"}],
    })
    assert [i["id"] for i in await m.gather_terms(KAIJU, fetch)] == ["s1"]

    fetch, _ = _fetcher({"Kaijuu 8-gou": boom, "Kaiju No. 8": boom})
    with pytest.raises(RuntimeError, match="503"):
        await m.gather_terms(KAIJU, fetch)


async def test_no_answer_before_the_deadline_is_a_timeout_not_empty():
    fetch, _ = _fetcher(
        {"Kaijuu 8-gou": [], "Kaiju No. 8": []},
        delays={"Kaijuu 8-gou": 30.0, "Kaiju No. 8": 30.0},
    )
    with pytest.raises(TimeoutError):
        await m.gather_terms(KAIJU, fetch, deadline_s=0.05)


async def test_duplicate_and_blank_terms_are_not_searched_twice():
    anime = Anime(id=AnimeId(anilist=1), title=Title(romaji="Dandadan", english="DANDADAN"))
    fetch, calls = _fetcher({"Dandadan": [], "DANDADAN": []})
    await m.gather_terms(anime, fetch)
    assert calls == ["Dandadan"]  # same normalised term


# -- the providers use it ------------------------------------------------------ #
def _article(prefix: str, slug: str, title: str) -> str:
    return (f'<article class="bs"><a href="https://x.test/{prefix}/{slug}/" '
            f'title="{title}"></a></article>')


class _TermHttp:
    """Answers a search by the (cleaned) query text it was given."""

    def __init__(self, answers: dict[str, str]):
        self.answers, self.queries = answers, []

    async def get_text(self, url, *, params=None, headers=None):
        q = (params or {}).get("s") or (params or {}).get("search") or (params or {}).get("keyword")
        self.queries.append(q)
        return self.answers.get(q, "")


@pytest.mark.parametrize("provider_cls", [AnimepaheChProvider, ZorotvProvider])
async def test_blogger_sites_find_the_show_when_the_first_term_only_finds_a_sequel(provider_cls):
    prefix = provider_cls.site.series_prefix
    http = _TermHttp({
        "Kaijuu 8 gou": _article(prefix, "kaiju-no-8-s2", "Kaiju No. 8 S2"),
        "Kaiju No 8": (_article(prefix, "kaiju-no-8-s2", "Kaiju No. 8 S2")
                       + _article(prefix, "kaiju-no-8", "Kaiju No. 8")),
    })
    prov = provider_cls(http=http)
    ref = await prov.match(KAIJU, Audio.SUB)
    assert ref is not None and ref.anime_key == "kaiju-no-8"
    assert set(http.queries) == {"Kaijuu 8 gou", "Kaiju No 8"}


async def test_anizone_prefers_the_show_over_the_recap():
    def card(sid: str, title: str) -> str:
        return (f"<div meTitle() {{ return window.getTitle(this.anmTitles, '{title}'); }} }}\"\n"
                f"     wire:key=\"a-{sid}\" class=\"card\"><a href=\"https://anizone.to/anime/{sid}\"></a></div>")

    http = _TermHttp({
        "Kaijuu 8-gou": card("recap1", "Kaijuu 8 Gou Dai 1 Ki Soushuuhen"),
        "Kaiju No. 8": card("ufvai0i2", "Kaijuu 8 Gou"),
    })
    prov = AnizoneProvider(http=http)
    ref = await prov.match(KAIJU, Audio.SUB)
    assert ref is not None and ref.anime_key == "ufvai0i2"
    assert len(http.queries) == 2


async def test_hianime_searches_every_term():
    http = _TermHttp({})
    prov = HianimeProvider(http=http)
    assert await prov.find_sources(KAIJU, Audio.SUB) == []
    assert set(http.queries) == {"Kaijuu 8-gou", "Kaiju No. 8"}


def test_right_season_accepts_an_exact_short_title_beside_a_long_romaji():
    anime = Anime(
        id=AnimeId(anilist=169581),
        title=Title(
            romaji="Magical★Explorer: Eroge no Yuujin Chara ni Tensei Shitakedo, "
                   "Game Chishiki Tsukatte Jiyuu ni Ikiru",
            english="Magical Explorer",
        ),
    )
    assert m.right_season(anime, "Magical★Explorer")
    assert not m.right_season(anime, "Magical Explorer: Some Other Arc")
