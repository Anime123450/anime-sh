"""One slow answer is not a broken provider.

On 11/12/2026 the nightly canary filed "anizone provider is failing" (#227)
because the first search from a cold CI runner missed the app's 3 s search
deadline by 305 ms. The same probe passed from a home connection minutes later,
and on every night before. The deadline is the app's UX budget and stays; the
canary just has to ask twice before calling a timeout an outage.

A deterministic failure (no match, no episodes) is not retried: asking again
would only double the requests a genuinely broken site gets from us.
"""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "scripts"))

import scripts.canary as canary  # noqa: E402

from anime_sh.domain.errors import ProviderError  # noqa: E402
from anime_sh.domain.models import (  # noqa: E402
    Anime, AnimeId, Audio, Episode, ProviderRef, Quality, Stream, StreamCandidate,
    StreamKind, Title,
)
from anime_sh.infra.http import HttpError  # noqa: E402

_ANIME = Anime(id=AnimeId(anilist=154587), title=Title(romaji="Frieren"))


class _Metadata:
    async def search(self, *a, **k):
        return [_ANIME]


class _Resolver:
    name = "fake"

    def handles(self, candidate):
        return True

    async def resolve(self, candidate):
        return [Stream(url="https://cdn.test/master.m3u8", kind=StreamKind.HLS,
                       quality=Quality.UNKNOWN)]


class _Flaky:
    """`match` raises each exception in `failures` in turn, then works."""

    name = "probe"

    def __init__(self, *failures):
        self.failures = list(failures)
        self.calls = 0

    async def match(self, *a, **k):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return ProviderRef(provider="probe", anime_key="1", audio=Audio.SUB)

    async def episodes(self, ref, anime_id):
        return [Episode(anime_id=anime_id, number=1.0, provider_ref=ref, episode_key="1")]

    async def candidates(self, episode):
        return [StreamCandidate(host="h", url="https://h.test/e/1")]


class _NoMatch(_Flaky):
    async def match(self, *a, **k):
        self.calls += 1
        return None


async def _probe(provider, monkeypatch):
    async def serves(stream):
        return None

    monkeypatch.setattr(canary, "_playlist_serves", serves)
    monkeypatch.setattr(canary, "RETRY_PAUSE_S", 0)
    return await canary.probe("probe", provider, _Metadata(), [_Resolver()])


async def test_a_single_search_timeout_is_retried_and_not_reported(monkeypatch):
    provider = _Flaky(TimeoutError("no search term answered within 3s"))
    result = await _probe(provider, monkeypatch)
    assert result["status"] == "ok", result
    assert provider.calls == 2
    assert "TimeoutError" in result["retried_after"], "the first failure stays visible"


async def test_a_transport_error_behind_a_provider_error_is_retried(monkeypatch):
    try:
        try:
            raise HttpError("GET https://anizone.to/anime -> 502")
        except HttpError as e:
            raise ProviderError("anizone request failed") from e
    except ProviderError as wrapped:
        provider = _Flaky(wrapped)
    result = await _probe(provider, monkeypatch)
    assert result["status"] == "ok", result
    assert provider.calls == 2


async def test_timing_out_twice_is_still_a_failure(monkeypatch):
    provider = _Flaky(TimeoutError("slow"), TimeoutError("slow again"))
    result = await _probe(provider, monkeypatch)
    assert result["status"] == "fail", result
    assert provider.calls == 2


async def test_a_deterministic_failure_is_not_retried(monkeypatch):
    provider = _NoMatch()
    result = await _probe(provider, monkeypatch)
    assert result["status"] == "fail"
    assert provider.calls == 1, "a markup change must not cost the site a second probe"
    assert "retried_after" not in result
