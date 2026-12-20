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


def _svc(providers, resolvers, fetcher, player, quality="best", probe=None):
    svc = PlaybackService(
        providers=ProviderManager(providers),
        resolvers=resolvers,
        player=player,
        library=FakeLibrary(),
        auto_next=False,
        playlists=fetcher,
        probe=probe,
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


# -- A listed subtitle file that is not on its host ---------------------------
# Magic Repo Man 12 on 2026-12-20: flixcloud listed nine tracks with English
# among them, every file answered 404, and because the comparison judged
# sources by the list, the "1080p with English" source won and played with no
# subtitles while two other providers served a working English track.


class _SubProbe:
    """A stream probe that knows which subtitle files are gone."""

    def __init__(self, gone=(), hang=(), fail=()):
        self.gone, self.hang, self.fail = set(gone), set(hang), set(fail)
        self.checked: list[str] = []

    async def is_live(self, stream):
        return True

    async def aclose(self): ...

    async def subtitle_live(self, url, headers):
        self.checked.append(url)
        if url in self.hang:
            await asyncio.sleep(3600)
        if url in self.fail:
            raise OSError("subtitle host reset the connection")
        return url not in self.gone


def _sub_on(host, lang, label=None):
    return Subtitle(url=f"https://subs/{host}/{lang}.ass", lang=lang, label=label)


async def test_a_source_whose_english_file_is_gone_loses_to_one_that_serves_it():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080), "hb": _master(1080)}, delay={"hb": 0.2})
    gone_en = _sub_on("ha", "en", "English")
    resolvers = [_SubbedResolver("ra", host="ha", subs=[gone_en, _sub_on("ha", "ar")]),
                 _SubbedResolver("rb", host="hb", subs=[_sub_on("hb", "en", "English")])]
    probe = _SubProbe(gone=[gone_en.url])
    await _svc(_two(), resolvers, fetcher, player, probe=probe).play_and_track(
        make_anime(), 18.0
    )
    assert player.streams[0].url.startswith("https://cdn/hb/")
    assert [s.lang for s in player.streams[0].subtitles] == ["en"]


async def test_a_gone_subtitle_file_is_never_handed_to_the_player():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080)})
    gone_en, arabic = _sub_on("ha", "en"), _sub_on("ha", "ar")
    resolvers = [_SubbedResolver("ra", host="ha", subs=[gone_en, arabic])]
    await _svc([FakeProvider("a", candidate_hosts=["ha"])], resolvers, fetcher, player,
               probe=_SubProbe(gone=[gone_en.url])).play_and_track(make_anime(), 18.0)
    assert player.streams[0].subtitles == (arabic,)


async def test_a_gone_file_is_dropped_from_the_proxied_stream_too():
    # Through the stream proxy the player gets the proxied copy kept with the
    # master fetched while comparing, so the drop must reach that copy as well.
    from dataclasses import replace

    class _Proxy:
        def rewrite(self, stream):
            return replace(
                stream, url=stream.url.replace("https://cdn/", "http://proxy/"), headers={},
                subtitles=tuple(
                    replace(s, url=s.url.replace("https://subs/", "http://proxy/sub/"))
                    for s in stream.subtitles
                ),
            )

        def warm(self, stream): ...

    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080)})
    gone_en, arabic = _sub_on("ha", "en"), _sub_on("ha", "ar")
    svc = _svc([FakeProvider("a", candidate_hosts=["ha"])],
               [_SubbedResolver("ra", host="ha", subs=[gone_en, arabic])], fetcher, player,
               probe=_SubProbe(gone=[gone_en.url]))
    svc._stream_proxy = _Proxy()
    await svc.play_and_track(make_anime(), 18.0)
    assert [s.url for s in player.streams[0].subtitles] == ["http://proxy/sub/ha/ar.ass"]
    assert fetcher.fetched == ["http://proxy/ha/" + fetcher.fetched[0].split("/ha/")[1]]


async def test_a_subtitle_check_that_hangs_keeps_the_track_and_the_start(monkeypatch):
    # Unknown is not gone: a slow subtitle host must not cost the subtitles,
    # nor hold the first frame past the check's own deadline.
    monkeypatch.setattr(playback_mod, "_SUBTITLE_CHECK_TIMEOUT_S", 0.2)
    player = _Player()
    slow_en = _sub_on("ha", "en")
    svc = _svc([FakeProvider("a", candidate_hosts=["ha"])],
               [_SubbedResolver("ra", host="ha", subs=[slow_en])],
               _Fetcher({"ha": _master(1080)}), player, probe=_SubProbe(hang=[slow_en.url]))
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    await asyncio.wait_for(svc.play_and_track(make_anime(), 18.0), 10)
    assert loop.time() - t0 < 2
    assert player.streams[0].subtitles == (slow_en,)


async def test_a_subtitle_check_that_fails_keeps_the_track():
    player = _Player()
    flaky_en = _sub_on("ha", "en")
    await _svc([FakeProvider("a", candidate_hosts=["ha"])],
               [_SubbedResolver("ra", host="ha", subs=[flaky_en])],
               _Fetcher({"ha": _master(1080)}), player,
               probe=_SubProbe(fail=[flaky_en.url])).play_and_track(make_anime(), 18.0)
    assert player.streams[0].subtitles == (flaky_en,)


async def test_only_the_tracks_that_decide_the_score_are_checked():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080)})
    subs = [_sub_on("ha", "ar"), _sub_on("ha", "en", "English (Signs & Songs)"),
            _sub_on("ha", "en", "English"), _sub_on("ha", "fr")]
    probe = _SubProbe()
    await _svc([FakeProvider("a", candidate_hosts=["ha"])],
               [_SubbedResolver("ra", host="ha", subs=subs)], fetcher, player,
               probe=probe).play_and_track(make_anime(), 18.0)
    assert probe.checked == ["https://subs/ha/en.ass"]
    assert len(player.streams[0].subtitles) == 4


async def test_dub_does_not_check_subtitles():
    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080)})
    probe = _SubProbe()
    await _svc([FakeProvider("a", candidate_hosts=["ha"])],
               [_SubbedResolver("ra", host="ha", subs=[_sub_on("ha", "en")])], fetcher,
               player, probe=probe).play_and_track(make_anime(), 18.0, audio=Audio.DUB)
    assert probe.checked == []


async def test_a_probe_without_a_subtitle_check_changes_nothing():
    # Older probes (and the test fakes) only know is_live.
    class _OldProbe:
        async def is_live(self, stream):
            return True

        async def aclose(self): ...

    player = _Player()
    fetcher = _Fetcher({"ha": _master(1080)})
    en = _sub_on("ha", "en")
    await _svc([FakeProvider("a", candidate_hosts=["ha"])],
               [_SubbedResolver("ra", host="ha", subs=[en])], fetcher, player,
               probe=_OldProbe()).play_and_track(make_anime(), 18.0)
    assert player.streams[0].subtitles == (en,)
