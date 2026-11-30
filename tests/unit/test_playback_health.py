"""A provider that cannot produce a stream must stop being tried first.

The breaker only ever heard about *matching*. anikoto matched instantly and
resolved nothing for five days from 13/09/2026 — its hosts had moved to an
encrypted payload — so it stayed "healthy", sorted first, and every play paid
the full fan-out into it before falling through to a provider that worked.
"""

from __future__ import annotations

import pytest

from anime_sh.app.playback import PlaybackService
from anime_sh.app.providers import ProviderManager
from anime_sh.domain.models import Audio
from anime_sh.infra.players import NullPlayer

from .fakes import FakeLibrary, FakeProvider, FakeResolver, make_anime

ANIME = make_anime()


class _SpyManager(ProviderManager):
    """The real manager, with the playback outcomes it is told about recorded."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.recorded: list[tuple[str, bool]] = []

    async def record_playback(self, provider_name, *, playable):
        self.recorded.append((provider_name, playable))
        await super().record_playback(provider_name, playable=playable)


def _service(manager, resolvers):
    return PlaybackService(
        providers=manager,
        resolvers=resolvers,
        player=NullPlayer(),
        library=FakeLibrary(),
    )


def _manager(provider):
    return _SpyManager([provider], match_timeout_s=1, candidates_timeout_s=1)


async def _collect(service):
    return [item async for item in service._candidate_streams(ANIME, 1.0, Audio.SUB)]


class _Ev:
    def __init__(self, position_s, eof=False):
        self.position_s, self.duration_s, self.eof = position_s, 1400, eof
        self.paused, self.reason = False, "eof" if eof else None


class _Handle:
    def __init__(self, positions):
        self._positions = positions

    async def events(self):
        for i, pos in enumerate(self._positions):
            yield _Ev(pos, eof=i == len(self._positions) - 1)

    async def seek(self, s): ...

    async def stop(self): ...


class _OnePlayer:
    name = "one"

    def __init__(self, positions=(5, 1390)):
        self._positions = positions

    def available(self):
        return True

    async def play(self, stream, *, title, start_s=0):
        return _Handle(self._positions)


def _playing_service(manager, resolvers, player):
    return PlaybackService(
        providers=manager, resolvers=resolvers, player=player,
        library=FakeLibrary(), auto_next=False,
    )


async def test_resolving_a_stream_is_not_playing_it():
    """A resolved URL proves nothing: only a first frame credits the provider.
    It used to be recorded playable the moment a stream resolved, so a provider
    whose streams never started stayed 'healthy' forever."""
    manager = _manager(FakeProvider("probe", episodes_for={"probe-key": [1.0]}))
    service = _service(manager, [FakeResolver("fake", host="mp4upload")])
    assert await _collect(service)
    assert manager.recorded == []


async def test_a_provider_whose_stream_shows_a_first_frame_is_recorded_playable():
    manager = _manager(FakeProvider("probe", episodes_for={"probe-key": [1.0]}))
    service = _playing_service(
        manager, [FakeResolver("fake", host="mp4upload")], _OnePlayer()
    )
    await service.play_and_track(ANIME, 1.0)
    assert manager.recorded == [("probe", True)]


async def test_the_resolve_only_path_never_records_a_success():
    """--json and downloads resolve without playing: no success to report."""
    manager = _manager(FakeProvider("probe", episodes_for={"probe-key": [1.0]}))
    service = _service(manager, [FakeResolver("fake", host="mp4upload")])
    await service.resolve(ANIME, 1.0)
    assert manager.recorded == []


async def test_a_provider_whose_hosts_all_fail_is_recorded_unplayable():
    """The anikoto case: candidates offered, nothing resolvable."""
    manager = _manager(FakeProvider("probe", episodes_for={"probe-key": [1.0]}))
    service = _service(manager, [FakeResolver("fake", host="mp4upload", behaviour="fail")])
    assert await _collect(service) == []
    assert manager.recorded == [("probe", False)]


async def test_a_provider_with_no_candidates_is_a_failure():
    """It lists the episode and offers nothing to play: that is the page being
    broken (anikoto after its hosts moved), and it has to count against the
    breaker or the provider sorts first for ever."""
    class _NoCandidates(FakeProvider):
        async def candidates(self, episode):
            return []

    manager = _manager(_NoCandidates("probe", episodes_for={"probe-key": [1.0]}))
    service = _service(manager, [FakeResolver("fake", host="mp4upload")])
    assert await _collect(service) == []
    assert manager.recorded == [("probe", False)]


async def test_a_provider_that_just_lacks_the_episode_is_a_miss_not_a_failure():
    """Otherwise every niche title would trip every breaker."""
    manager = _manager(FakeProvider("probe", episodes_for={"probe-key": [7.0]}))
    service = _service(manager, [FakeResolver("fake", host="mp4upload")])
    assert await _collect(service) == []
    assert manager.recorded == []


async def test_a_manager_without_the_hook_still_plays():
    """The recording is best-effort: a bookkeeping gap must never cost the
    episode."""

    class _Old(ProviderManager):
        record_playback = None

    manager = _Old(
        [FakeProvider("probe", episodes_for={"probe-key": [1.0]})],
        match_timeout_s=1,
        candidates_timeout_s=1,
    )
    service = _service(manager, [FakeResolver("fake", host="mp4upload")])
    assert await _collect(service)
