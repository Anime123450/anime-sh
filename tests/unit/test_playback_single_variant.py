"""A master playlist with separate audio renditions is narrowed to one variant
plus one audio track before the player sees it.

Why: mpv (via ffmpeg) probes every variant and every audio rendition of such a
master before its first frame. On megaplay that took 13-46 s, past the 25 s
did-it-start window, so working streams were killed and playback reported
"no source worked" (Reborn as a Space Mercenary ep 9, 2026-11-29).
"""

from __future__ import annotations

from typing import AsyncIterator

from anime_sh.app.playback import PlaybackService, PlaybackSettings
from anime_sh.app.providers import ProviderManager
from anime_sh.domain.models import Audio, Quality, StreamKind

from .fakes import FakeLibrary, FakeProvider, FakeResolver, make_anime

MASTER_SEPARATE_AUDIO = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aac",NAME="Japanese",DEFAULT=YES,AUTOSELECT=YES,LANGUAGE="ja",URI="ja/index.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aac",NAME="English",DEFAULT=NO,AUTOSELECT=NO,LANGUAGE="en",URI="en/index.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=5500000,RESOLUTION=1920x1080,AUDIO="aac"
1080/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2800000,RESOLUTION=1280x720,AUDIO="aac"
720/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360,AUDIO="aac"
360/index.m3u8
"""

MASTER_MUXED = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=5500000,RESOLUTION=1920x1080
1080/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2800000,RESOLUTION=1280x720
720/index.m3u8
"""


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


class _RecordingPlayer:
    name = "rec"

    def __init__(self):
        self.streams = []

    def available(self):
        return True

    async def play(self, stream, *, title, start_s=0):
        self.streams.append(stream)
        return _Handle()


class _Fetcher:
    def __init__(self, text: str | None = None, *, fail: bool = False):
        self._text = text
        self._fail = fail
        self.fetched: list[tuple[str, dict]] = []

    async def text(self, url, headers):
        self.fetched.append((url, headers))
        if self._fail:
            raise OSError("connection reset")
        return self._text


def _svc(player, fetcher, quality="best"):
    svc = PlaybackService(
        providers=ProviderManager([FakeProvider("p", candidate_hosts=["h0"])]),
        resolvers=[FakeResolver("r", host="h0")],
        player=player,
        library=FakeLibrary(),
        auto_next=False,
        playlists=fetcher,
    )
    svc.set_session_source(
        lambda: PlaybackSettings(player=player, quality=quality, auto_next=False)
    )
    return svc


async def _play(svc, audio=Audio.SUB):
    await svc.play_and_track(make_anime(), 18.0, audio=audio)


async def test_separate_audio_master_is_narrowed_to_one_variant():
    player, fetcher = _RecordingPlayer(), _Fetcher(MASTER_SEPARATE_AUDIO)
    await _play(_svc(player, fetcher))
    (played,) = player.streams
    assert played.url == "https://cdn/h0/1080/index.m3u8"
    assert played.audio_url == "https://cdn/h0/ja/index.m3u8"
    assert played.quality is Quality.Q1080
    assert played.kind is StreamKind.HLS
    assert fetcher.fetched[0][0] == "https://cdn/h0/video.m3u8"


async def test_dub_prefers_english_audio_rendition():
    player, fetcher = _RecordingPlayer(), _Fetcher(MASTER_SEPARATE_AUDIO)
    await _play(_svc(player, fetcher), audio=Audio.DUB)
    assert player.streams[0].audio_url == "https://cdn/h0/en/index.m3u8"


async def test_quality_preference_picks_the_variant():
    player, fetcher = _RecordingPlayer(), _Fetcher(MASTER_SEPARATE_AUDIO)
    await _play(_svc(player, fetcher, quality="720p"))
    assert player.streams[0].url == "https://cdn/h0/720/index.m3u8"


async def test_muxed_master_is_left_alone():
    # Audio inside the variants: mpv opens these quickly, nothing to narrow.
    player, fetcher = _RecordingPlayer(), _Fetcher(MASTER_MUXED)
    await _play(_svc(player, fetcher))
    assert player.streams[0].url == "https://cdn/h0/video.m3u8"
    assert player.streams[0].audio_url is None


async def test_fetch_failure_plays_master_as_is():
    player, fetcher = _RecordingPlayer(), _Fetcher(fail=True)
    await _play(_svc(player, fetcher))
    assert player.streams[0].url == "https://cdn/h0/video.m3u8"


async def test_media_playlist_is_left_alone():
    # Not a master at all (segments, no variants).
    media = "#EXTM3U\n#EXTINF:10,\nseg0.ts\n#EXTINF:10,\nseg1.ts\n"
    player, fetcher = _RecordingPlayer(), _Fetcher(media)
    await _play(_svc(player, fetcher))
    assert player.streams[0].url == "https://cdn/h0/video.m3u8"


async def test_without_fetcher_nothing_changes():
    player = _RecordingPlayer()
    await _play(_svc(player, None))
    assert player.streams[0].url == "https://cdn/h0/video.m3u8"
