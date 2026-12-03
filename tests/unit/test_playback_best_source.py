"""Playback compares every source of a tier and plays the best one.

Why: every provider labels its streams "unknown", so before this the first to
answer won -- often a 720p mirror, or a host with no English subtitles while a
slower provider had 1080p and a proper English track (2026-12-03).
"""

from __future__ import annotations

import asyncio
from typing import AsyncIterator

from anime_sh.app import playback as playback_mod
from anime_sh.app.playback import PlaybackService, PlaybackSettings
from anime_sh.app.providers import ProviderManager
from anime_sh.domain.models import Audio, Stream, StreamKind, Subtitle

from .fakes import FakeLibrary, FakeProvider, FakeResolver, make_anime


def _master(*heights: int) -> str:
    lines = ["#EXTM3U"]
    for h in heights:
        lines += [f"#EXT-X-STREAM-INF:BANDWIDTH={h * 5000},RESOLUTION={h * 16 // 9}x{h}",
                  f"{h}/index.m3u8"]
    return "\n".join(lines) + "\n"


class _Ev:
    def __init__(self, position_s, eof=False):
        self.position_s = position_s
        self.duration_s = 1400
        self.paused = False
        self.eof = eof
        self.reason = "eof" if eof else None


class _Handle:
    async def events(self) -> AsyncIterator[_Ev]:
        yield _Ev(5)
        yield _Ev(1390, eof=True)

    async def seek(self, s): ...

    async def stop(self): ...


class _Player:
    name = "rec"

    def __init__(self):
        self.streams: list[Stream] = []

    def available(self):
        return True

    async def play(self, stream, *, title, start_s=0):
        self.streams.append(stream)
        return _Handle()


class _Fetcher:
    """Serves a master per host; ``delay`` slows one host's answer."""

    def __init__(self, masters: dict[str, str], delay: dict[str, float] | None = None):
        self._masters = masters
        self._delay = delay or {}
        self.fetched: list[str] = []

    async def text(self, url, headers):
        self.fetched.append(url)
        host = url.split("/")[3]
        await asyncio.sleep(self._delay.get(host, 0))
        if host not in self._masters:
            raise OSError("no such master")
        return self._masters[host]


class _SubbedResolver(FakeResolver):
    def __init__(self, name, *, host, subs=(), delay=0.0):
        super().__init__(name, host=host)
        self._subs = tuple(subs)
        self._delay = delay

    async def resolve(self, candidate):
        await asyncio.sleep(self._delay)
        (stream,) = await super().resolve(candidate)
        return [Stream(url=stream.url, kind=StreamKind.HLS, subtitles=self._subs)]


def _sub(lang, label=None, forced=False):
    return Subtitle(url=f"https://subs/{lang}.vtt", lang=lang, label=label, forced=forced)


def _svc(providers, resolvers, fetcher, player, quality="best"):
    svc = PlaybackService(
        providers=ProviderManager(providers),
        resolvers=resolvers,
        player=player,
        library=FakeLibrary(),
        auto_next=False,
        playlists=fetcher,
    )
    svc.set_session_source(
        lambda: PlaybackSettings(player=player, quality=quality, auto_next=False)
    )
    return svc


def _two(hosts=("ha", "hb")):
    return [FakeProvider("a", candidate_hosts=[hosts[0]]),
            FakeProvider("b", candidate_hosts=[hosts[1]])]


async def test_the_taller_source_wins_even_when_it_answers_second():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(720, 360), "hb": _master(1080, 720, 360)},
                       delay={"hb": 0.2})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")])]
    await _svc(_two(), resolvers, fetcher, player).play_and_track(make_anime(), 18.0)
    assert [s.url for s in player.streams] == ["https://cdn/hb/1080/index.m3u8"]


async def test_english_subtitles_beat_a_source_without_them():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(1080)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("ar"), _sub("fr")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en", "English")])]
    await _svc(_two(), resolvers, fetcher, player).play_and_track(make_anime(), 18.0)
    assert player.streams[0].url.startswith("https://cdn/hb/")


async def test_english_at_720_beats_no_english_at_1080():
    # Subtitles you can read matter more than a taller picture you can't follow.
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(720)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("ar")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")])]
    await _svc(_two(), resolvers, fetcher, player).play_and_track(make_anime(), 18.0)
    assert player.streams[0].url == "https://cdn/hb/720/index.m3u8"


async def test_signs_only_english_does_not_count_as_english():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(1080)})
    resolvers = [
        _SubbedResolver("ra", host="ha", subs=[_sub("en", "English (Signs & Songs)")]),
        _SubbedResolver("rb", host="hb", subs=[_sub("en", "English")]),
    ]
    await _svc(_two(), resolvers, fetcher, player).play_and_track(make_anime(), 18.0)
    assert player.streams[0].url.startswith("https://cdn/hb/")


async def test_a_perfect_first_source_does_not_wait_for_the_rest(monkeypatch):
    monkeypatch.setattr(playback_mod, "_SCOUT_BUDGET_S", 30.0)
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(1080)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")], delay=3600)]
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await _svc(_two(), resolvers, fetcher, player).play_and_track(make_anime(), 18.0)
    assert loop.time() - t0 < 2
    assert player.streams[0].url.startswith("https://cdn/ha/")


async def test_the_comparison_is_bounded_by_its_budget(monkeypatch):
    # A short source in hand, a better one that never answers: play what's in hand.
    monkeypatch.setattr(playback_mod, "_SCOUT_BUDGET_S", 0.3)
    player = _Player()
    fetcher = _Fetcher({"ha": _master(480), "hb": _master(1080)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")], delay=3600)]
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await _svc(_two(), resolvers, fetcher, player).play_and_track(make_anime(), 18.0)
    assert loop.time() - t0 < 2
    assert player.streams[0].url == "https://cdn/ha/480/index.m3u8"


async def test_a_failed_master_fetch_is_ranked_below_a_measured_source():
    player = _Player()
    fetcher = _Fetcher({"hb": _master(1080)})  # ha's master can't be fetched
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")])]
    await _svc(_two(), resolvers, fetcher, player).play_and_track(make_anime(), 18.0)
    assert player.streams[0].url == "https://cdn/hb/1080/index.m3u8"


async def test_dub_ignores_subtitles():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(720)})
    resolvers = [_SubbedResolver("ra", host="ha"), _SubbedResolver("rb", host="hb",
                                                                   subs=[_sub("en")])]
    await _svc(_two(), resolvers, fetcher, player).play_and_track(
        make_anime(), 18.0, audio=Audio.DUB
    )
    assert player.streams[0].url == "https://cdn/ha/1080/index.m3u8"


async def test_the_status_line_says_what_was_picked():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(720)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")])]
    svc = _svc(_two(), resolvers, fetcher, player)
    seen: list[str] = []
    svc.set_on_event(lambda e: seen.append(str(e)))
    await svc.play_and_track(make_anime(), 18.0)
    started = [m for m in seen if m.startswith("Playing episode")]
    assert started and started[0].endswith("1080p · English subs"), started


async def test_survey_ranks_every_source_and_charges_no_breaker():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(720), "hb": _master(1080)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("fr")])]
    svc = _svc(_two(), resolvers, fetcher, player)
    reports = await svc.survey(make_anime(), 18.0)
    assert [(r.provider, r.height, r.subtitles) for r in reports] == [
        ("a", 720, "full"),
        ("b", 1080, "missing"),
    ]
    assert [r.rank for r in reports] == [1, 2]
    assert player.streams == []


async def test_a_warning_when_no_source_has_english_subtitles():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(1080)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("ar")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("fr")])]
    svc = _svc(_two(), resolvers, fetcher, player)
    events = []
    svc.set_on_event(events.append)
    await svc.play_and_track(make_anime(), 18.0)
    warnings = [str(e) for e in events if e.kind == "warning"]
    assert any("No source has English subtitles" in w for w in warnings), warnings


async def test_a_warning_when_the_best_is_below_the_quality_bar():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(480), "hb": _master(720, 360)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")])]
    svc = _svc(_two(), resolvers, fetcher, player)
    events = []
    svc.set_on_event(events.append)
    await svc.play_and_track(make_anime(), 18.0)
    assert player.streams[0].url == "https://cdn/hb/720/index.m3u8"
    warnings = [str(e) for e in events if e.kind == "warning"]
    assert any("Best available for episode" in w and "720p" in w for w in warnings), warnings


async def test_no_warning_when_a_source_meets_the_bar():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(720)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")])]
    svc = _svc(_two(), resolvers, fetcher, player)
    events = []
    svc.set_on_event(events.append)
    await svc.play_and_track(make_anime(), 18.0)
    assert not [e for e in events if e.kind == "warning"]


async def test_the_next_episode_sticks_to_the_source_that_played_the_last():
    # Two equal sources: the second episode stays where the first one played,
    # even though the other answers first now.
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(1080)},
                       delay={"hb": 0.1})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")])]
    svc = _svc(_two(), resolvers, fetcher, player)
    svc._last_good["154587:None"] = ("b", "hb")
    reports = await svc.survey(make_anime(), 18.0)
    assert reports[0].provider == "b"


async def test_a_played_episode_records_its_source_for_the_next():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(720)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("en")])]
    svc = _svc(_two(), resolvers, fetcher, player)
    await svc.play_and_track(make_anime(), 18.0)
    assert svc._last_good == {"154587:None": ("a", "ha")}


async def test_measure_source_reports_one_sources_best():
    from anime_sh.domain.models import SourceOption

    player = _Player()
    fetcher = _Fetcher({"ha": _master(720, 360), "hb": _master(1080)})
    resolvers = [_SubbedResolver("ra", host="ha", subs=[_sub("en")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub("fr")])]
    svc = _svc(_two(), resolvers, fetcher, player)
    report = await svc.measure_source(
        make_anime(), 18.0, SourceOption("a", "a-key", "Frieren", 28)
    )
    assert report is not None
    assert (report.provider, report.height, report.subtitles) == ("a", 720, "full")
    assert report.label == "720p · English subs"
