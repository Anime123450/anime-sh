"""The fallback walk: when one provider/host fails at any stage, playback moves
on to the next provider that works -- across *all* providers -- and the final
error says what was tried.

Everything here runs against fakes: no network, small timeouts patched in.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from anime_sh.app import playback as playback_mod
from anime_sh.app.playback import PlaybackService
from anime_sh.app.providers import ProviderManager
from anime_sh.domain.errors import NoDubAvailable, NoStreamsFound, ProviderError
from anime_sh.domain.events import PlaybackEvent
from anime_sh.domain.health import CircuitBreaker
from anime_sh.domain.models import (
    Anime,
    AnimeId,
    Audio,
    BreakerState,
    ProviderHealth,
    Quality,
    Status,
    Stream,
    StreamKind,
    Title,
)

from .fakes import FakeLibrary, FakeProvider, FakeResolver, make_anime

ANIME = make_anime()
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


# -- harness ---------------------------------------------------------------- #
class _Ev:
    def __init__(self, position_s, eof=False):
        self.position_s, self.duration_s, self.eof = position_s, 1400, eof
        self.paused, self.reason = False, "eof" if eof else None


class _Working:
    async def events(self):
        yield _Ev(5)
        yield _Ev(1390, eof=True)

    async def seek(self, s): ...

    async def stop(self): ...


class _Stuck:
    """Starts, never shows a first frame."""

    def __init__(self):
        self.stopped = False

    async def events(self):
        await asyncio.sleep(3600)
        yield _Ev(0)  # pragma: no cover

    async def seek(self, s): ...

    async def stop(self):
        self.stopped = True


class _Player:
    """Hands out one scripted handle per ``play`` (a ``PlayerError`` instance
    is raised instead); once the script runs out every play is stuck."""

    name = "scripted"

    def __init__(self, script=()):
        self._script = list(script)
        self.played: list[str] = []

    def available(self):
        return True

    async def play(self, stream, *, title, start_s=0):
        self.played.append(stream.url)
        item = self._script.pop(0) if self._script else _Stuck()
        if isinstance(item, Exception):
            raise item
        return item


class _SlowEpisodes(FakeProvider):
    async def episodes(self, ref, anime_id):
        await asyncio.sleep(3600)
        return []  # pragma: no cover


class _NoCandidates(FakeProvider):
    async def candidates(self, episode):
        return []


class _Spy(ProviderManager):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.recorded: list[tuple[str, bool]] = []

    async def record_playback(self, provider_name, *, playable):
        self.recorded.append((provider_name, playable))
        await super().record_playback(provider_name, playable=playable)


class _Store:
    def __init__(self):
        self.data: dict[str, ProviderHealth] = {}

    async def get(self, provider):
        return self.data.get(provider)

    async def save(self, health):
        self.data[health.provider] = health

    async def all(self):
        return list(self.data.values())


def _fast(monkeypatch, confirm=0.15, resolve=1.0):
    monkeypatch.setattr(playback_mod, "_CONFIRM_TIMEOUT_S", confirm)
    monkeypatch.setattr(playback_mod, "_LAST_RESORT_CONFIRM_S", confirm * 2)
    monkeypatch.setattr(playback_mod, "_RESOLVE_TIMEOUT_S", resolve)
    monkeypatch.setattr(playback_mod, "_RANK_GRACE_S", 0.05)


def _svc(providers, player, *, resolvers=None, parallel=5, store=None, **mgr_kw):
    mgr = _Spy(
        providers, parallel=parallel, match_timeout_s=1, candidates_timeout_s=1,
        episodes_timeout_s=mgr_kw.pop("episodes_timeout_s", 0.1),
        health_store=store, **mgr_kw,
    )
    hosts = {h for p in providers for h in getattr(p, "_candidate_hosts", [])}
    resolvers = resolvers or [FakeResolver(f"r-{h}", host=h) for h in sorted(hosts)]
    events: list[PlaybackEvent] = []
    svc = PlaybackService(
        providers=mgr, resolvers=resolvers, player=player, library=FakeLibrary(),
        auto_next=False, on_event=events.append,
    )
    return svc, mgr, events


def _providers(n, *, bad=(), cls=FakeProvider, **kw):
    """p0..p{n-1}, in priority order; `bad` indexes get ``bad_cls`` behaviour."""
    return [
        FakeProvider(f"p{i}", priority=100 - i, candidate_hosts=[f"h{i}"], **kw)
        for i in range(n)
    ]


# -- F2: every provider is reachable ---------------------------------------- #
async def test_top_five_all_fail_and_the_sixth_provider_plays(monkeypatch):
    _fast(monkeypatch)
    provs = _providers(6)
    # p0..p4 resolve but never start; p5 plays. 'parallel' is 5, so p5 is tier 2.
    player = _Player([_Stuck() for _ in range(5)] + [_Working()])
    svc, mgr, _ = _svc(provs, player)
    await svc.play_and_track(ANIME, 18.0)
    assert [u.split("/")[3] for u in player.played] == ["h0", "h1", "h2", "h3", "h4", "h5"]
    assert "match" in provs[5].calls  # tier 2 was reached only after tier 1 failed
    assert ("p5", True) in mgr.recorded


async def test_a_later_tier_is_not_contacted_when_the_first_plays(monkeypatch):
    _fast(monkeypatch)
    provs = _providers(7)
    svc, _, _ = _svc(provs, _Player([_Working()]))
    await svc.play_and_track(ANIME, 18.0)
    assert provs[5].calls == [] and provs[6].calls == []  # lazy: never asked


async def test_the_last_resort_tier_is_breaker_open_providers():
    store = _Store()
    now = datetime.now(UTC)
    store.data["dead"] = ProviderHealth("dead", BreakerState.OPEN, 5, now)
    dead = FakeProvider("dead", priority=99)
    live = FakeProvider("live", priority=1, matches=False)
    mgr = ProviderManager([dead, live], parallel=5, match_timeout_s=1, health_store=store)
    tiers = [[r.provider for r in t] async for t in mgr.source_tiers(ANIME)]
    # 'live' is asked first and has no match; only then is the parked one tried.
    assert tiers == [[], ["dead"]]
    assert dead.calls == ["match"]


async def test_available_episodes_sees_providers_beyond_the_first_tier():
    provs = [
        FakeProvider(f"p{i}", priority=10 - i, episodes_for={f"p{i}-key": [float(i + 1)]})
        for i in range(7)
    ]
    mgr = ProviderManager(provs, parallel=5, match_timeout_s=1)
    svc = PlaybackService(
        providers=mgr, resolvers=[], player=_Player(), library=FakeLibrary()
    )
    assert await svc.available_episodes(ANIME) == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]


# -- every stage of failure moves on ---------------------------------------- #
async def test_stream_that_resolves_but_never_starts_moves_to_the_next_provider(monkeypatch):
    _fast(monkeypatch)
    provs = _providers(2)
    stuck = _Stuck()
    player = _Player([stuck, _Working()])
    svc, mgr, events = _svc(provs, player)
    await svc.play_and_track(ANIME, 18.0)
    assert stuck.stopped
    assert ("p0", False) in mgr.recorded and ("p1", True) in mgr.recorded
    kinds = [e.kind for e in events]
    assert "attempt_failed" in kinds and "started" in kinds


async def test_a_player_error_moves_on_and_is_charged(monkeypatch):
    from anime_sh.domain.errors import PlayerError

    _fast(monkeypatch)
    svc, mgr, _ = _svc(_providers(2), _Player([PlayerError("boom"), _Working()]))
    await svc.play_and_track(ANIME, 18.0)
    assert ("p0", False) in mgr.recorded and ("p1", True) in mgr.recorded


async def test_zero_candidates_is_a_breaker_failure_and_the_walk_continues():
    provs = [_NoCandidates("empty", priority=9), FakeProvider("ok", priority=1)]
    svc, mgr, _ = _svc(provs, _Player([_Working()]))
    await svc.play_and_track(ANIME, 18.0)
    assert ("empty", False) in mgr.recorded and ("ok", True) in mgr.recorded


async def test_episodes_hang_is_episodes_failed_and_the_next_provider_plays():
    provs = [_SlowEpisodes("slow", priority=9), FakeProvider("fine", priority=1)]
    svc, mgr, _ = _svc(provs, _Player([_Working()]), episodes_timeout_s=0.05)
    started = asyncio.get_running_loop().time()
    await asyncio.wait_for(svc.play_and_track(ANIME, 18.0), timeout=5)
    assert asyncio.get_running_loop().time() - started < 2
    assert ("slow", False) in mgr.recorded and ("fine", True) in mgr.recorded


async def test_episodes_hang_everywhere_reports_episodes_failed():
    svc, _, _ = _svc([_SlowEpisodes("slow")], _Player(), episodes_timeout_s=0.05)
    with pytest.raises(NoStreamsFound) as e:
        await svc.play_and_track(ANIME, 18.0)
    assert e.value.reason == "exhausted"
    assert [(a.provider, a.outcome) for a in e.value.attempts] == [("slow", "episodes_failed")]
    assert "slow" in str(e.value)


# -- F17: duplicates -------------------------------------------------------- #
async def test_a_duplicate_url_is_skipped_without_launching_the_player(monkeypatch):
    _fast(monkeypatch)

    class _Same(FakeResolver):
        async def resolve(self, candidate):
            return [Stream(url="https://cdn/same.m3u8", kind=StreamKind.HLS,
                           quality=Quality.Q1080)]

    provs = _providers(2)
    resolvers = [_Same("r0", host="h0"), _Same("r1", host="h1")]
    player = _Player([_Stuck(), _Stuck(), _Stuck()])
    svc, _, _ = _svc(provs, player, resolvers=resolvers)
    with pytest.raises(NoStreamsFound) as e:
        await svc.play_and_track(ANIME, 18.0)
    # The URL was handed to the player once (+ the last-resort retry of it); the
    # duplicate from p1 cost no launch and no confirm window.
    assert len(player.played) == 2
    outcomes = [(a.provider, a.outcome) for a in e.value.attempts]
    assert ("p1", "duplicate") in outcomes


# -- F14: a slow host does not block a fast one ------------------------------ #
async def test_a_slow_first_host_does_not_block_a_fast_second_host(monkeypatch):
    _fast(monkeypatch, resolve=5.0)

    class _Slow(FakeResolver):
        async def resolve(self, candidate):
            await asyncio.sleep(3600)
            return []  # pragma: no cover

    prov = FakeProvider("p", candidate_hosts=["slow", "fast"])
    resolvers = [_Slow("rs", host="slow"), FakeResolver("rf", host="fast")]
    player = _Player([_Working()])
    svc, _, _ = _svc([prov], player, resolvers=resolvers)
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await svc.play_and_track(ANIME, 18.0)
    assert player.played == ["https://cdn/fast/video.m3u8"]
    assert loop.time() - t0 < 2  # not the 5 s the slow host would have held it


async def test_the_best_ranked_of_the_finished_hosts_goes_first(monkeypatch):
    _fast(monkeypatch)
    prov = FakeProvider("p", candidate_hosts=["a", "b", "c"])
    player = _Player([_Working()])
    svc, _, _ = _svc([prov], player)
    await svc.play_and_track(ANIME, 18.0)
    assert player.played[0] == "https://cdn/a/video.m3u8"


async def test_resolve_and_probe_share_one_deadline(monkeypatch):
    _fast(monkeypatch, resolve=0.1)

    class _HangingProbe:
        async def is_live(self, stream):
            await asyncio.sleep(3600)

        async def aclose(self): ...

    prov = FakeProvider("p")
    mgr = ProviderManager([prov], match_timeout_s=1, candidates_timeout_s=1)
    svc = PlaybackService(
        providers=mgr, resolvers=[FakeResolver("r", host="mp4upload")],
        player=_Player(), library=FakeLibrary(), probe=_HangingProbe(),
    )
    with pytest.raises(NoStreamsFound) as e:
        await asyncio.wait_for(svc.resolve(ANIME, 18.0), timeout=3)
    assert e.value.attempts[0].outcome == "unresolved"


# -- F21: the error says what was tried -------------------------------------- #
async def test_no_provider_matches_is_reason_no_match():
    prov = FakeProvider("p", matches=False)
    svc, _, _ = _svc([prov], _Player())
    with pytest.raises(NoStreamsFound) as e:
        await svc.play_and_track(ANIME, 1.0)
    assert e.value.reason == "no_match" and type(e.value) is NoStreamsFound


async def test_a_provider_that_did_not_answer_is_not_a_provider_without_the_show():
    """A dropped connection used to be reported as "no provider has 'Attack on
    Titan'", which a minute later six of them did."""
    class _Down(FakeProvider):
        async def match(self, anime, audio):
            raise ProviderError("connection reset")

    svc, _, _ = _svc([_Down("down"), FakeProvider("up", matches=False)], _Player())
    with pytest.raises(NoStreamsFound) as e:
        await svc.play_and_track(ANIME, 1.0)
    assert e.value.reason == "unreachable"
    assert "down did not answer" in str(e.value) and "up" not in str(e.value).split()


async def test_episode_missing_everywhere_is_reason_no_episode():
    svc, _, _ = _svc(_providers(2, episodes_for=None), _Player())
    with pytest.raises(NoStreamsFound) as e:
        await svc.play_and_track(ANIME, 99.0)
    assert e.value.reason == "no_episode"
    assert [a.outcome for a in e.value.attempts] == ["no_episode", "no_episode"]


async def test_unreleased_is_reason_unreleased_and_checked_first():
    prov = FakeProvider("p")
    future = Anime(
        id=AnimeId(anilist=1), title=Title(romaji="Soon"), status=Status.NOT_YET_RELEASED
    )
    assert not future.has_released()
    svc, _, _ = _svc([prov], _Player())
    with pytest.raises(NoStreamsFound) as e:
        await svc.play_and_track(future, 1.0)
    assert e.value.reason == "unreleased" and prov.calls == []


async def test_exhausted_carries_every_attempt_in_order(monkeypatch):
    _fast(monkeypatch)
    provs = [
        FakeProvider("a", priority=9, candidate_hosts=["ha"]),
        _NoCandidates("b", priority=8),
        FakeProvider("c", priority=7, candidate_hosts=["hc"]),
        FakeProvider("d", priority=6, episodes_for={"d-key": [1.0]}),
    ]
    resolvers = [FakeResolver("ra", host="ha"), FakeResolver("rc", host="hc", behaviour="fail")]
    svc, _, _ = _svc(provs, _Player([_Stuck(), _Stuck()]), resolvers=resolvers)
    with pytest.raises(NoStreamsFound) as e:
        await svc.play_and_track(ANIME, 18.0)
    err = e.value
    assert err.reason == "exhausted"
    got = [(a.provider, a.outcome) for a in err.attempts]
    assert ("a", "start_timeout") in got
    assert ("b", "no_candidates") in got
    assert ("c", "unresolved") in got
    assert ("d", "no_episode") in got
    summary = err.summary()
    assert summary and all(n in summary for n in "abc")
    assert "tried" in str(err)


async def test_dub_requested_and_nobody_has_one_is_no_dub_available():
    prov = FakeProvider("p", matches=False)
    svc, _, _ = _svc([prov], _Player())
    with pytest.raises(NoDubAvailable) as e:
        await svc.play_and_track(ANIME, 1.0, audio=Audio.DUB)
    assert e.value.reason == "no_dub"


async def test_sub_failures_are_never_no_dub():
    prov = FakeProvider("p", matches=False)
    svc, _, _ = _svc([prov], _Player())
    with pytest.raises(NoStreamsFound) as e:
        await svc.play_and_track(ANIME, 1.0, audio=Audio.SUB)
    assert not isinstance(e.value, NoDubAvailable)


# -- N1: the last resort ----------------------------------------------------- #
async def test_when_every_stream_never_started_the_best_one_gets_a_longer_retry(monkeypatch):
    _fast(monkeypatch, confirm=0.1)
    windows: list[float] = []
    real_track = PlaybackService._track

    async def spy(self, *a, confirm_timeout_s=None, **kw):
        windows.append(confirm_timeout_s or playback_mod._CONFIRM_TIMEOUT_S)
        return await real_track(self, *a, confirm_timeout_s=confirm_timeout_s, **kw)

    monkeypatch.setattr(PlaybackService, "_track", spy)
    # Both normal tries stall; the retry of the best one finally starts.
    player = _Player([_Stuck(), _Stuck(), _Working()])
    svc, mgr, _ = _svc(_providers(2), player)
    await svc.play_and_track(ANIME, 18.0)
    assert player.played[2] == player.played[0]  # the *best* stream, again
    assert windows == [0.1, 0.1, 0.2]            # ...with the longer window
    assert ("p0", True) in mgr.recorded


async def test_the_retry_is_only_for_all_start_timeouts(monkeypatch):
    from anime_sh.domain.errors import PlayerError

    _fast(monkeypatch)
    player = _Player([PlayerError("x"), _Stuck(), _Working()])
    svc, _, _ = _svc(_providers(2), player)
    with pytest.raises(NoStreamsFound):
        await svc.play_and_track(ANIME, 18.0)
    assert len(player.played) == 2  # a player error in the mix: no retry


# -- F8 / F15: breaker credit ------------------------------------------------- #
async def test_a_match_success_does_not_reset_playback_failures_via_the_manager():
    store = _Store()
    store.data["p"] = ProviderHealth("p", BreakerState.CLOSED, 2, None)
    mgr = ProviderManager([FakeProvider("p")], health_store=store)
    await mgr.resolve_sources(ANIME)
    assert store.data["p"].consecutive_failures == 2


async def test_a_match_success_closes_a_half_open_breaker():
    store = _Store()
    old = datetime.now(UTC) - timedelta(seconds=10_000)
    store.data["p"] = ProviderHealth("p", BreakerState.OPEN, 5, old)
    mgr = ProviderManager([FakeProvider("p")], health_store=store)
    await mgr.resolve_sources(ANIME)
    assert store.data["p"].state is BreakerState.CLOSED
    assert store.data["p"].consecutive_failures == 2  # one short of re-tripping


def test_one_match_timeout_is_half_a_failure_two_in_a_row_is_one():
    b = CircuitBreaker(threshold=3, cooldown_s=600)
    h = ProviderHealth("p")
    h = b.record_timeout(h, NOW)
    assert h.consecutive_failures == 0 and h.state is BreakerState.CLOSED
    h = b.record_timeout(h, NOW + timedelta(seconds=30))
    assert h.consecutive_failures == 1
    # An answer in between ends the run: the timeouts were not consecutive.
    h = ProviderHealth("p")
    h = b.record_timeout(h, NOW)
    h = b.record_match_ok(h, NOW + timedelta(seconds=5))
    h = b.record_timeout(h, NOW + timedelta(seconds=10))
    assert h.consecutive_failures == 0
    # A stale first timeout (outside the cooldown) does not pair up either.
    h = b.record_timeout(ProviderHealth("p"), NOW)
    h = b.record_timeout(h, NOW + timedelta(seconds=601))
    assert h.consecutive_failures == 0


async def test_a_cold_provider_timing_out_once_is_not_penalised():
    store = _Store()

    class _Hang(FakeProvider):
        async def match(self, anime, audio):
            await asyncio.sleep(3600)

    mgr = ProviderManager([_Hang("p")], match_timeout_s=0.05, health_store=store)
    await mgr.resolve_sources(ANIME)
    assert store.data["p"].consecutive_failures == 0


# -- N2: typed events --------------------------------------------------------- #
async def test_progress_is_reported_as_typed_events(monkeypatch):
    _fast(monkeypatch)
    svc, _, events = _svc(_providers(2), _Player([_Stuck(), _Working()]))
    await svc.play_and_track(ANIME, 18.0)
    assert all(isinstance(e, PlaybackEvent) for e in events)
    kinds = [e.kind for e in events]
    assert kinds.index("status") < kinds.index("attempt_failed") < kinds.index("started")
    assert "completed" in kinds
    assert all("[" not in e for e in events), "plain text, no markup"
