"""Right show, right episode: reanime's AniList-0 listing (F1), animepahe-ch's
wrong episode badges (F4), non-Blogger embeds (F7), animegg's missing pane (F16).

Offline; fixtures are trimmed copies of the live markup/JSON seen on 2026-11-29.
"""

from __future__ import annotations

import base64
import logging

import pytest

from anime_sh.domain.models import (
    Anime,
    AnimeId,
    Audio,
    Episode,
    ProviderRef,
    StreamCandidate,
    Title,
)
from anime_sh.providers.animegg import AnimeggProvider
from anime_sh.providers.blogger_sites import AnimepaheChProvider
from anime_sh.providers.blogger_sites.provider import (
    _RESOLVABLE_HOST_FRAGMENTS,
    parse_episodes,
    parse_other_iframes,
)
from anime_sh.providers.reanime.provider import ReanimeProvider, parse_search
from anime_sh.resolvers.filemoon import FilemoonResolver
from anime_sh.resolvers.flixcloud import FlixcloudResolver
from anime_sh.resolvers.mp4upload import Mp4UploadResolver
from anime_sh.resolvers.streamwish import StreamwishResolver
from anime_sh.resolvers.vidtube import VidtubeResolver

# --------------------------------------------------------------------------- #
# F1: reanime lists some real shows with anilist_id 0
# --------------------------------------------------------------------------- #
REBORN = Anime(
    id=AnimeId(anilist=186541, mal=62001),
    title=Title(romaji="Reborn as a Space Mercenary"),
)
REBORN_SEARCH = {
    "results": [
        {"anime_id": "reborn-as-a-space-mercenary-k3v9", "anilist_id": 0,
         "title": {"english": "Reborn as a Space Mercenary"},
         "episodes": 12, "subbed": 12, "dubbed": 0},
    ]
}
REBORN_EPISODES = {
    "data": [{"episode_number": n, "subbed": True, "dubbed": False, "playable": True}
             for n in range(1, 13)]
}


class _ReanimeHttp:
    def __init__(self):
        self.calls: list[str] = []

    async def get_json(self, url, *, params=None, headers=None):
        self.calls.append(url)
        if url.endswith("/api/v1/search"):
            return REBORN_SEARCH
        if "/episodes" in url:
            return REBORN_EPISODES
        raise AssertionError(url)


def test_parse_search_keeps_a_show_whose_anilist_id_is_zero():
    (item,) = parse_search(REBORN_SEARCH)
    assert item["anilist"] is None
    assert item["id"] == "reborn-as-a-space-mercenary-k3v9|"  # no "0" in the key


async def test_anilist_zero_listing_matches_by_title():
    prov = ReanimeProvider(http=_ReanimeHttp())
    sources = await prov.find_sources(REBORN, Audio.SUB)
    assert [s.anime_key for s in sources] == ["reborn-as-a-space-mercenary-k3v9|"]
    assert sources[0].confidence >= 0.85


async def test_episode_key_uses_our_anilist_id_never_zero():
    prov = ReanimeProvider(http=_ReanimeHttp())
    ref = await prov.match(REBORN, Audio.SUB)
    eps = await prov.episodes(ref, REBORN.id)
    assert len(eps) == 12
    assert eps[8].number == 9.0 and eps[8].episode_key == "186541|9|62001"
    assert all(not e.episode_key.startswith("0|") for e in eps)


async def test_a_zero_key_anilist_is_ignored_when_ours_is_known():
    prov = ReanimeProvider(http=_ReanimeHttp())
    ref = ProviderRef("reanime", "reborn-as-a-space-mercenary-k3v9|0", Audio.SUB)
    (e9,) = [e for e in await prov.episodes(ref, REBORN.id) if e.number == 9]
    assert e9.episode_key.startswith("186541|")


async def test_no_anilist_id_anywhere_yields_no_episodes_instead_of_a_zero_key():
    http = _ReanimeHttp()
    prov = ReanimeProvider(http=http)
    ref = ProviderRef("reanime", "slug|", Audio.SUB)
    assert await prov.episodes(ref, AnimeId(anilist=None, mal=62001)) == []
    assert http.calls == []


async def test_candidates_refuse_a_zero_anilist_key():
    prov = ReanimeProvider(http=_ReanimeHttp())
    ref = ProviderRef("reanime", "slug|", Audio.SUB)
    bad = Episode(anime_id=AnimeId(anilist=1), number=9.0, provider_ref=ref,
                  episode_key="0|9|")
    assert await prov.candidates(bad) == []


# --------------------------------------------------------------------------- #
# F4: animepahe.ch's epl-num badge is wrong for some rows
# --------------------------------------------------------------------------- #
def _row(slug: str, badge: str) -> str:
    return (f'<li data-index="0"><a href="https://animepahe.ch/{slug}/">'
            f'<div class="epl-box"><div class="epl-num">{badge}</div>'
            f'<div class="epl-title">x</div></div></a></li>')


DANDADAN_SERIES = (
    '<div class="eplister"><ul>'
    + _row("dandadan-episode-3-english-subbed", "3")
    + _row("dandadan-episode-2-english-subbed", "1")  # the live bug: badge says 1
    + _row("dandadan-episode-1-english-subbed", "1")
    + "</ul></div>"
)


def test_episode_numbers_come_from_the_url_not_the_badge():
    eps = dict(parse_episodes(DANDADAN_SERIES))
    assert sorted(eps) == [1.0, 2.0, 3.0]
    assert eps[1.0] == "dandadan-episode-1-english-subbed"
    assert eps[2.0] == "dandadan-episode-2-english-subbed"


def test_decimal_and_title_embedded_episode_slugs():
    html = ('<div class="eplister"><ul>'
            + _row("show-episode-12-5-english-subbed", "9")
            + _row("episode-zero-episode-4-english-subbed", "4")
            + "</ul></div>")
    assert dict(parse_episodes(html)) == {
        12.5: "show-episode-12-5-english-subbed",
        4.0: "episode-zero-episode-4-english-subbed",
    }


def test_badge_is_the_fallback_when_the_slug_has_no_number():
    html = '<div class="eplister"><ul>' + _row("dandadan-finale", "13") + "</ul></div>"
    assert parse_episodes(html) == [(13.0, "dandadan-finale")]


def test_duplicate_numbers_keep_the_first_and_warn(caplog):
    html = ('<div class="eplister"><ul>'
            + _row("show-episode-2-english-subbed", "2")
            + _row("show-episode-2-v2-english-subbed", "2")
            + "</ul></div>")
    with caplog.at_level(logging.WARNING):
        got = parse_episodes(html)
    assert got == [(2.0, "show-episode-2-english-subbed")]
    assert "duplicate episode 2" in caplog.text


# --------------------------------------------------------------------------- #
# F7: non-Blogger embeds
# --------------------------------------------------------------------------- #
_MIRROR = base64.b64encode(
    b'<iframe src="https://streamwish.to/e/abc123" allowfullscreen></iframe>'
).decode()
EP_PAGE = (
    '<div class="player-embed"><iframe src="https://gogoanime.org.es//streaming.php?slug=x"'
    ' allowfullscreen></iframe></div>'
    f'<select class="mirror"><option value="">Select</option>'
    f'<option value="{_MIRROR}">Wish</option></select>'
)
ONLY_UNKNOWN = (
    '<div class="player-embed"><iframe src="https://gogoanime.org.es//streaming.php?slug=x">'
    "</iframe></div>"
)


class _Pages:
    def __init__(self, html: str):
        self.html = html

    async def get_text(self, url, *, params=None, headers=None):
        return self.html


def _ep(prov_name="animepahe-ch") -> Episode:
    ref = ProviderRef(prov_name, "dandadan", Audio.SUB)
    return Episode(anime_id=AnimeId(anilist=171018), number=1.0, provider_ref=ref,
                   episode_key="dandadan-episode-1-english-subbed")


async def test_embed_for_a_host_with_a_resolver_becomes_a_candidate():
    prov = AnimepaheChProvider(http=_Pages(EP_PAGE))
    cands = await prov.candidates(_ep())
    assert [(c.host, c.url) for c in cands] == [
        ("streamwish.to", "https://streamwish.to/e/abc123")
    ]


async def test_unresolvable_embed_is_logged_not_silently_dropped(caplog):
    prov = AnimepaheChProvider(http=_Pages(ONLY_UNKNOWN))
    with caplog.at_level(logging.INFO):
        assert await prov.candidates(_ep()) == []
    assert "gogoanime.org.es" in caplog.text
    assert "no playable embed" in caplog.text


def test_parse_other_iframes_normalises_scheme_relative_urls():
    html = '<div class="player-embed"><iframe src="//streamwish.to/e/x"></iframe></div>'
    assert parse_other_iframes(html) == ["https://streamwish.to/e/x"]


@pytest.mark.parametrize(
    ("resolver", "url"),
    [
        (Mp4UploadResolver, "https://www.mp4upload.com/embed-x.html"),
        (StreamwishResolver, "https://streamwish.to/e/x"),
        (StreamwishResolver, "https://embedwish.com/e/x"),
        (FilemoonResolver, "https://filemoon.sx/e/x"),
        (VidtubeResolver, "https://megaplay.buzz/stream/s-2/1/sub"),
        (VidtubeResolver, "https://vidwish.live/stream/s-2/1/sub"),
        (FlixcloudResolver, "https://flixcloud.cc/e/x?v=1"),
    ],
)
def test_provider_host_allowlist_is_claimed_by_a_real_resolver(resolver, url):
    """The provider keeps its own host list (it must not import resolvers); this
    keeps the two from drifting: every allow-listed family must be handled."""
    from urllib.parse import urlsplit

    host = urlsplit(url).hostname or ""
    assert any(f in host for f in _RESOLVABLE_HOST_FRAGMENTS), host
    cand = StreamCandidate(host=host, url=url, audio=Audio.SUB)
    assert resolver(http=object()).handles(cand)


# --------------------------------------------------------------------------- #
# F16: animegg episode page without a mirror pane
# --------------------------------------------------------------------------- #
NO_PANE = "<html><body><h1>Kaijuu 8-gou episode 3</h1><div class='tab-content'></div></body></html>"


async def test_animegg_returns_empty_fast_and_says_why(caplog):
    prov = AnimeggProvider(http=_Pages(NO_PANE))
    ref = ProviderRef("animegg", "kaijuu-8-gou", Audio.SUB)
    ep = Episode(anime_id=AnimeId(anilist=1), number=3.0, provider_ref=ref, episode_key="3")
    with caplog.at_level(logging.INFO):
        assert await prov.candidates(ep) == []
    assert "no subbed mirror pane" in caplog.text
