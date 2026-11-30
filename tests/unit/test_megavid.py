"""megavid.buzz resolver (zorotv.ba's ``source=embed`` server).

Fixtures are the real shapes seen on 2026-11-30 with the signed paths
redacted: the 1 KB wrapper page, the ``/source`` JSON, and the ``missing`` reply.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from anime_sh.domain.errors import ResolverError
from anime_sh.domain.models import (
    AnimeId,
    Audio,
    Episode,
    ProviderRef,
    StreamCandidate,
    StreamKind,
)
from anime_sh.infra.http import HttpError
from anime_sh.providers.blogger_sites import ZorotvProvider
from anime_sh.providers.blogger_sites.provider import is_embed_wrapper
from anime_sh.resolvers.megavid import MegavidResolver
from anime_sh.resolvers.megavid.resolver import embed_url, parse_source

FX = Path(__file__).parent / "fixtures" / "megavid"
WRAPPER_HTML = (FX / "wrapper.html").read_text(encoding="utf-8")
SOURCE_JSON = (FX / "source.json").read_text(encoding="utf-8")
MISSING_JSON = (FX / "source_missing.json").read_text(encoding="utf-8")

BLOB = base64.b64encode(b"opaque").decode()
WRAPPER = f"https://zorotv.ba/wp-content/themes/animestream-child/player/?source=embed&url={BLOB}"
BLOGGER_WRAPPER = WRAPPER.replace("source=embed", "source=blogger")
PLAYER = "https://megavid.buzz/mal/52991/1/sub"


async def _up(host):
    return True


async def _down(host):
    return False


def resolver(http, host_resolves=_up):
    return MegavidResolver(http=http, host_resolves=host_resolves)


class _Http:
    """Serves the wrapper page and the /source endpoint; records the calls."""

    def __init__(self, source=SOURCE_JSON, wrapper=WRAPPER_HTML, fail=None):
        self.source, self.wrapper, self.fail, self.calls = source, wrapper, fail, []

    async def get_text(self, url, *, params=None, headers=None):
        self.calls.append((url, dict(headers or {})))
        if self.fail:
            raise HttpError(self.fail)
        return self.source if url.endswith("/source") else self.wrapper

    async def aclose(self):
        pass


def cand(url, headers=None):
    return StreamCandidate(host="megavid", url=url, audio=Audio.SUB, headers=headers or {})


# -- handles ------------------------------------------------------------------- #
@pytest.mark.parametrize("url", [PLAYER, WRAPPER, "https://zorotv.ba/player/?source=embed&url=x"])
def test_handles_player_and_embed_wrapper(url):
    assert resolver(_Http()).handles(cand(url))


@pytest.mark.parametrize(
    "url",
    [
        BLOGGER_WRAPPER,  # the Blogger resolver's
        "https://evil.example/?u=megavid.buzz",
        "https://notmegavid.buzz/mal/1/1/sub",
        "https://www.blogger.com/video.g?token=x",
    ],
)
def test_does_not_claim_other_urls(url):
    assert not resolver(_Http()).handles(cand(url))


# -- parsing ------------------------------------------------------------------- #
def test_embed_url_reads_the_iframe():
    assert embed_url(WRAPPER_HTML) == PLAYER


def test_embed_url_ignores_foreign_iframes():
    assert embed_url('<iframe src="https://ads.example/x"></iframe>') is None
    assert embed_url("<html></html>") is None


def test_parse_source_ok():
    assert parse_source(SOURCE_JSON)["status"] == "ok"


@pytest.mark.parametrize(
    ("payload", "text"),
    [
        (MISSING_JSON, "couldn\'t find this episode"),
        (json.dumps({"status": "countdown"}), "not released"),
        (json.dumps({"status": "ok"}), "unavailable"),
        ("<html>blocked</html>", "JSON"),
        ("[]", "unexpected"),
    ],
)
def test_parse_source_failures_say_why(payload, text):
    with pytest.raises(ResolverError, match=text):
        parse_source(payload)


# -- resolve ------------------------------------------------------------------- #
async def test_resolves_through_the_wrapper():
    http = _Http()
    [stream] = await resolver(http).resolve(cand(WRAPPER))
    assert stream.kind is StreamKind.HLS  # master.txt: no .m3u8, the JSON says hls
    assert stream.url.startswith("https://s-90.megavid.se/uwu/")
    assert stream.headers["Referer"] == "https://megavid.buzz/"
    assert [u for u, _ in http.calls] == [WRAPPER, PLAYER + "/source"]
    assert http.calls[1][1]["Accept"] == "application/json"


async def test_resolves_a_player_url_directly_without_fetching_the_wrapper():
    http = _Http()
    await resolver(http).resolve(cand(PLAYER + "/"))
    assert [u for u, _ in http.calls] == [PLAYER + "/source"]


async def test_carries_subtitles_and_intro_outro():
    [stream] = await resolver(_Http()).resolve(cand(PLAYER))
    assert [s.label for s in stream.subtitles] == ["Arabic", "English", "French"]
    assert [s.default for s in stream.subtitles] == [False, True, False]
    assert (stream.skip_times.op.start_s, stream.skip_times.op.end_s) == (0, 89)
    assert (stream.skip_times.ed.start_s, stream.skip_times.ed.end_s) == (1460, 1549)


async def test_missing_episode_is_a_resolver_error():
    with pytest.raises(ResolverError, match="couldn\'t find"):
        await resolver(_Http(source=MISSING_JSON)).resolve(cand(PLAYER))


async def test_wrapper_without_a_megavid_player_is_a_resolver_error():
    http = _Http(wrapper="<html><iframe src=\"https://other.example/x\"></iframe></html>")
    with pytest.raises(ResolverError, match="no megavid player"):
        await resolver(http).resolve(cand(WRAPPER))


@pytest.mark.parametrize("target", [WRAPPER, PLAYER])
async def test_http_failure_is_a_resolver_error(target):
    with pytest.raises(ResolverError, match="fetch failed"):
        await resolver(_Http(fail="HTTP 503")).resolve(cand(target))


# -- the provider hands the wrapper over --------------------------------------- #
EP_PAGE = f'''<div class="player-embed"><iframe src="{WRAPPER}" frameborder="0"></iframe></div>'''


class _Pages:
    def __init__(self, html):
        self.html = html

    async def get_text(self, url, *, params=None, headers=None):
        return self.html


def _ep():
    ref = ProviderRef("zorotv", "frieren-beyond-journeys-end", Audio.SUB)
    return Episode(anime_id=AnimeId(anilist=154587), number=1.0, provider_ref=ref,
                   episode_key="frieren-beyond-journeys-end-episode-1-english-subbed")


def test_is_embed_wrapper():
    assert is_embed_wrapper(WRAPPER)
    assert not is_embed_wrapper(BLOGGER_WRAPPER)


async def test_zorotv_embed_wrapper_becomes_a_megavid_candidate():
    prov = ZorotvProvider(http=_Pages(EP_PAGE))
    cands = await prov.candidates(_ep())
    assert [(c.host, c.url) for c in cands] == [("megavid", WRAPPER)]
    assert resolver(_Http()).handles(cands[0])
    assert not BloggerHandles(cands[0])


def BloggerHandles(c):
    from anime_sh.resolvers.blogger import BloggerResolver

    return BloggerResolver(http=_Http()).handles(c)


async def test_dead_hls_host_is_a_resolver_error():
    with pytest.raises(ResolverError, match=r"s-90\.megavid\.se does not resolve"):
        await resolver(_Http(), _down).resolve(cand(PLAYER))


async def test_real_dns_lookup_flags_an_nxdomain_name():
    from anime_sh.resolvers.megavid.resolver import _host_resolves

    assert await _host_resolves("nonexistent-host.invalid") is False
