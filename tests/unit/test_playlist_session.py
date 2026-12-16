"""One player window for a run of episodes: PlaybackService against a player
that can hold its window, plus the next/previous keys and the skip lookup that
no longer delays the launch."""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
from typing import AsyncIterator

import pytest

import anime_sh.app.playback as playback_module
from anime_sh.app.playback import PlaybackService
from anime_sh.app.providers import ProviderManager
from anime_sh.domain.models import (
    Anime, AnimeId, Quality, SkipRange, SkipTimes, Stream, StreamKind, Subtitle, Title,
)
from anime_sh.domain.ports import SessionPlayer

from .fakes import FakeLibrary, FakeProvider, FakeResolver


@dataclass
class _Ev:
    position_s: int
    duration_s: int
    paused: bool
    eof: bool
    reason: str | None = None


class _Handle:
    def __init__(self, events, player):
        self._events = events
        self._player = player
        self.seeks: list[int] = []
        self.stopped = False

    async def events(self) -> AsyncIterator[_Ev]:
        for e in self._events:
            if self.stopped:
                return
            yield e
            await asyncio.sleep(0)

    async def seek(self, s):
        self.seeks.append(s)

    async def stop(self):
        self.stopped = True


class _HoldingPlayer:
    """Records how often the window was opened and what it was told to show."""

    name = "holding"

    def __init__(self, per_episode):
        self._per_episode = list(per_episode)
        self.handles: list[_Handle] = []
        self.holds = 0
        self.held = 0
        self.messages: list[str] = []
        self.played_while_held: list[bool] = []

    def available(self):
        return True

    @contextlib.asynccontextmanager
    async def hold(self):
        self.holds += 1
        self.held += 1
        try:
            yield
        finally:
            self.held -= 1

    async def show_message(self, text):
        self.messages.append(text)

    async def play(self, stream, *, title, start_s=0):
        self.played_while_held.append(self.held > 0)
        events = self._per_episode.pop(0) if self._per_episode else []
        h = _Handle(events, self)
        self.handles.append(h)
        return h


def _anime(n, mal=None):
    return Anime(id=AnimeId(anilist=1, mal=mal), title=Title(romaji="Frieren"), episode_count=n)


def _service(player, *, library=None, **kw):
    return PlaybackService(
        providers=ProviderManager([FakeProvider(
            "p", candidate_hosts=["h"],
            episodes_for={"p-key": [1.0, 2.0, 3.0, 4.0, 5.0]},
        )]),
        resolvers=[FakeResolver("h", host="h")],
        player=player,
        library=library or FakeLibrary(),
        **kw,
    )


DONE = [_Ev(1390, 1400, False, True, reason="eof")]


def test_holding_player_satisfies_the_port():
    assert isinstance(_HoldingPlayer([]), SessionPlayer)


async def test_a_run_of_episodes_plays_in_one_held_window():
    player = _HoldingPlayer([DONE, DONE, DONE])
    lib = FakeLibrary()
    await _service(player, library=lib, auto_next=True).play_and_track(_anime(3), 1.0)
    assert len(player.handles) == 3
    assert player.holds == 1 and player.held == 0  # opened once, closed at the end
    assert player.played_while_held == [True, True, True]
    assert [h[1] for h in lib.history] == [1.0, 2.0, 3.0]
    assert player.messages == ["Loading episode 2/3…", "Loading episode 3/3…"]


async def test_next_key_advances_even_with_auto_next_off():
    asked_next = [_Ev(30, 1400, False, False), _Ev(31, 1400, False, False, reason="next")]
    player = _HoldingPlayer([asked_next, DONE])
    lib = FakeLibrary()
    await _service(player, library=lib, auto_next=False).play_and_track(_anime(5), 1.0)
    assert len(player.handles) == 2
    assert player.handles[0].stopped
    assert [h[1] for h in lib.history] == [1.0, 2.0]
    # Where episode 1 was left is saved, so it resumes there later.
    ep1 = [p for p in lib.saved if p.episode == 1.0]
    assert ep1 and ep1[-1].position_s == 31


async def test_previous_key_goes_back_one_episode():
    asked_prev = [_Ev(30, 1400, False, False), _Ev(31, 1400, False, False, reason="prev")]
    player = _HoldingPlayer([asked_prev, DONE])
    lib = FakeLibrary()
    await _service(player, library=lib, auto_next=False).play_and_track(_anime(5), 3.0)
    assert [h[1] for h in lib.history] == [3.0, 2.0]


async def test_next_on_the_last_episode_keeps_playing():
    events = [
        _Ev(30, 1400, False, False),
        _Ev(31, 1400, False, False, reason="next"),  # no episode 3: ignored
        _Ev(1390, 1400, False, True, reason="eof"),
    ]
    player = _HoldingPlayer([events])
    await _service(player, auto_next=True).play_and_track(_anime(2), 2.0)
    assert len(player.handles) == 1
    assert player.messages == ["No next episode"]


async def test_previous_on_episode_one_keeps_playing():
    events = [
        _Ev(30, 1400, False, False),
        _Ev(31, 1400, False, False, reason="prev"),
        _Ev(40, 1400, False, True, reason="quit"),
    ]
    player = _HoldingPlayer([events])
    await _service(player, auto_next=True).play_and_track(_anime(2), 1.0)
    assert len(player.handles) == 1
    assert player.messages == ["No previous episode"]


class _SlowSkips:
    """A skip source that answers only after the episode has started."""

    def __init__(self, release: asyncio.Event):
        self._release = release
        self.calls = 0

    async def for_episode(self, mal, episode, *, episode_length):
        self.calls += 1
        await self._release.wait()
        return SkipTimes(op=SkipRange(5, 90))


async def test_skip_lookup_does_not_hold_back_the_launch():
    release = asyncio.Event()
    skips = _SlowSkips(release)

    class _Player(_HoldingPlayer):
        async def play(self, stream, *, title, start_s=0):
            # The player is launched before the lookup has answered.
            assert not release.is_set()
            return await super().play(stream, title=title, start_s=start_s)

    async def events():
        yield _Ev(1, 1400, False, False)
        release.set()
        await asyncio.sleep(0.01)  # the lookup lands
        yield _Ev(10, 1400, False, False)  # inside the intro -> skip
        yield _Ev(1390, 1400, False, True, reason="eof")

    player = _Player([[]])
    svc = _service(player, skip_source=skips, skip_intro=True, auto_next=False)

    original = _Handle.events

    def scripted(self):
        return events()

    _Handle.events = scripted
    try:
        # Waiting on the lookup before launching would never finish here.
        await asyncio.wait_for(svc.play_and_track(_anime(1, mal=52991), 1.0), 5)
    finally:
        _Handle.events = original
    assert skips.calls == 1
    assert player.handles[0].seeks == [90]


async def test_a_run_searches_providers_and_lists_episodes_once():
    provider = FakeProvider("p", candidate_hosts=["h"],
                            episodes_for={"p-key": [1.0, 2.0, 3.0]})
    player = _HoldingPlayer([DONE, DONE, DONE])
    svc = PlaybackService(
        providers=ProviderManager([provider]),
        resolvers=[FakeResolver("h", host="h")],
        player=player, library=FakeLibrary(), auto_next=True,
    )
    await svc.play_and_track(_anime(3), 1.0)
    assert len(player.handles) == 3
    assert provider.calls.count("match") == 1
    assert provider.calls.count("episodes") == 1
    assert provider.calls.count("candidates") == 3  # streams are never reused

    # A new run starts fresh.
    player._per_episode = [DONE]
    await svc.play_and_track(_anime(3), 3.0)
    assert provider.calls.count("match") == 2


async def test_an_episode_that_aired_during_the_run_is_found():
    class Airing(FakeProvider):
        async def episodes(self, ref, anime_id):
            eps = await super().episodes(ref, anime_id)
            # Episode 2 shows up only on the second listing.
            return eps if self.calls.count("episodes") > 1 else eps[:1]

    provider = Airing("p", candidate_hosts=["h"], episodes_for={"p-key": [1.0, 2.0]})
    player = _HoldingPlayer([DONE, DONE])
    lib = FakeLibrary()
    svc = PlaybackService(
        providers=ProviderManager([provider]),
        resolvers=[FakeResolver("h", host="h")],
        player=player, library=lib, auto_next=True,
    )
    await svc.play_and_track(_anime(2), 1.0)
    assert [h[1] for h in lib.history] == [1.0, 2.0]
    assert provider.calls.count("episodes") == 2


async def test_previous_says_back_to():
    asked_prev = [_Ev(30, 1400, False, False), _Ev(31, 1400, False, False, reason="prev")]
    player = _HoldingPlayer([asked_prev, DONE])
    events = []
    svc = _service(player, auto_next=False)
    svc.set_on_event(lambda e: events.append(str(getattr(e, "message", e))))
    await svc.play_and_track(_anime(5), 3.0)
    assert any("Back to episode 2/5" in e for e in events)


async def test_next_during_the_credits_counts_as_watched():
    def asked_next_at(pos):
        return [_Ev(30, 1400, False, False), _Ev(pos, 1400, False, False),
                _Ev(pos, 1400, False, False, reason="next")]

    for pos, completed in ((700, False), (1290, True)):
        lib = FakeLibrary()
        player = _HoldingPlayer([asked_next_at(pos), DONE])
        await _service(player, library=lib, auto_next=False).play_and_track(_anime(5), 1.0)
        ep1 = [p for p in lib.saved if p.episode == 1.0]
        assert ep1[-1].completed is completed, pos


class _SlowMiss(FakeProvider):
    """Doesn't carry the show (by default), and takes until ``release`` to say
    so -- the way a real provider runs out its search deadline on a miss."""

    def __init__(self, name, release: asyncio.Event, *, matches=False, **kw):
        super().__init__(name, matches=matches, **kw)
        self._release = release

    async def match(self, anime, audio):
        await self._release.wait()
        return await super().match(anime, audio)


@pytest.fixture
def quick_settle(monkeypatch):
    """The comparison's grace for slower sources, cut so tests don't sit it out."""
    monkeypatch.setattr(playback_module, "_SCOUT_SETTLE_S", 0.05)


class _SubbedResolver(FakeResolver):
    """1080p with an English subtitle track: nothing can beat it."""

    async def resolve(self, candidate):
        (stream,) = await super().resolve(candidate)
        return [Stream(url=stream.url, kind=StreamKind.HLS, quality=Quality.Q1080,
                       subtitles=(Subtitle(url="https://subs/en.vtt", lang="en"),))]


async def test_a_slow_search_does_not_hold_back_a_perfect_source(quick_settle):
    release = asyncio.Event()
    slow = _SlowMiss("slow", release)
    fast = FakeProvider("fast", candidate_hosts=["h"])

    class _Player(_HoldingPlayer):
        async def play(self, stream, *, title, start_s=0):
            # Playing while the slow provider is still searching.
            assert not release.is_set()
            release.set()
            return await super().play(stream, title=title, start_s=start_s)

    player = _Player([DONE])
    svc = PlaybackService(
        providers=ProviderManager([slow, fast], match_timeout_s=30),
        resolvers=[_SubbedResolver("h", host="h")],
        player=player, library=FakeLibrary(), auto_next=False,
    )
    # Waiting for the whole tier to match would never finish here.
    await asyncio.wait_for(svc.play_and_track(_anime(3), 1.0), 5)
    assert len(player.handles) == 1


async def test_a_later_episode_does_not_search_the_first_tier_again():
    # 'a' carries only episode 1, so episode 2 falls through to tier 2 ('b').
    a = FakeProvider("a", candidate_hosts=["h"], episodes_for={"a-key": [1.0]})
    b = FakeProvider("b", candidate_hosts=["h"], episodes_for={"b-key": [1.0, 2.0, 3.0]})
    player = _HoldingPlayer([DONE, DONE, DONE])
    lib = FakeLibrary()
    svc = PlaybackService(
        providers=ProviderManager([a, b], parallel=1),
        resolvers=[FakeResolver("h", host="h")],
        player=player, library=lib, auto_next=True,
    )
    await svc.play_and_track(_anime(3), 1.0)
    assert [h[1] for h in lib.history] == [1.0, 2.0, 3.0]
    assert a.calls.count("match") == 1
    assert b.calls.count("match") == 1


async def test_searches_still_running_when_the_run_ends_are_cancelled(quick_settle):
    release = asyncio.Event()  # never set: 'slow' searches forever
    slow = _SlowMiss("slow", release)
    fast = FakeProvider("fast", candidate_hosts=["h"])
    player = _HoldingPlayer([DONE])
    svc = PlaybackService(
        providers=ProviderManager([slow, fast], match_timeout_s=30),
        resolvers=[_SubbedResolver("h", host="h")],
        player=player, library=FakeLibrary(), auto_next=False,
    )
    before = set(asyncio.all_tasks())
    await asyncio.wait_for(svc.play_and_track(_anime(3), 1.0), 5)
    await asyncio.sleep(0)
    left = [t for t in asyncio.all_tasks() - before if not t.done()]
    assert left == []


async def test_a_search_still_running_is_kept_for_the_next_episode(quick_settle):
    # 'late' answers only between episodes, after episode 1 played from 'fast'
    # (a perfect source, so nothing waited for 'late') and that comparison
    # closed. 'fast' has no episode 2, so episode 2 can only come from the
    # search that was still running -- and it must not be repeated.
    release = asyncio.Event()
    late = _SlowMiss("late", release, matches=True, candidate_hosts=["h"])
    fast = FakeProvider("fast", candidate_hosts=["s"], episodes_for={"fast-key": [1.0]})

    class _Player(_HoldingPlayer):
        async def show_message(self, text):
            await super().show_message(text)
            if text.startswith("Loading episode 2"):
                release.set()

    player = _Player([DONE, DONE])
    lib = FakeLibrary()
    svc = PlaybackService(
        providers=ProviderManager([late, fast], match_timeout_s=30),
        resolvers=[FakeResolver("h", host="h"), _SubbedResolver("s", host="s")],
        player=player, library=lib, auto_next=True,
    )
    await asyncio.wait_for(svc.play_and_track(_anime(2), 1.0), 5)
    assert [(h[1], h[2]) for h in lib.history] == [(1.0, "fast"), (2.0, "late")]
    assert late.calls.count("match") == 1


async def test_a_good_enough_source_still_waits_for_a_slower_search(quick_settle):
    # 'fast' has 1080p but no subtitle track (maybe hardsubbed): good enough,
    # not perfect. 'subbed' searches slower than the settle time, then offers
    # real English subtitles. Starting 'fast' early must not cost 'subbed'
    # the chance it had when every provider started after the slowest search.
    class _SlowHit(FakeProvider):
        async def match(self, anime, audio):
            await asyncio.sleep(0.3)  # six settle times
            return await super().match(anime, audio)

    fast = FakeProvider("fast", candidate_hosts=["h"])
    subbed = _SlowHit("subbed", candidate_hosts=["s"])
    player = _HoldingPlayer([DONE])
    lib = FakeLibrary()
    svc = PlaybackService(
        providers=ProviderManager([fast, subbed], match_timeout_s=30),
        resolvers=[FakeResolver("h", host="h"), _SubbedResolver("s", host="s")],
        player=player, library=lib, auto_next=False,
    )
    await asyncio.wait_for(svc.play_and_track(_anime(3), 1.0), 5)
    assert [h[2] for h in lib.history] == ["subbed"]
