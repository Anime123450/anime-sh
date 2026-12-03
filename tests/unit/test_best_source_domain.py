"""Measuring a source: master heights, subtitle fit, the variant to pin."""

from __future__ import annotations

from anime_sh.domain.hls import Variant, master_heights, split_master, subtitle_renditions
from anime_sh.domain.models import Quality, Subtitle
from anime_sh.domain.ranking import height_fit, pick_variant
from anime_sh.domain.subtitles import (
    SUBS_FULL,
    SUBS_MACHINE,
    SUBS_MISSING,
    SUBS_UNLISTED,
    subtitle_fit,
)

MUXED = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=640x360
360/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=5500000,RESOLUTION=1920x1080
1080/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=2800000,RESOLUTION=1280x720
720/index.m3u8
"""

NO_RESOLUTION = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=900000
a.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=6000000
b.m3u8
"""


def test_master_heights_tallest_first():
    assert master_heights(MUXED) == [1080, 720, 360]
    assert master_heights("#EXTM3U\n#EXTINF:4,\nseg.ts\n") == []


def test_heights_read_off_the_uri_when_resolution_is_missing():
    text = "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nhls/1080p/x.m3u8\n"
    assert master_heights(text) == [1080]


def test_muxed_master_only_splits_when_asked():
    assert split_master(MUXED, "https://cdn/m.m3u8") == []
    variants = split_master(MUXED, "https://cdn/m.m3u8", include_muxed=True)
    assert [v.height for v in variants] == [360, 1080, 720]
    assert all(v.audio_url is None for v in variants)
    assert variants[1].url == "https://cdn/1080/index.m3u8"
    assert variants[1].bandwidth == 5_500_000


def test_pick_variant_by_height_then_bandwidth():
    variants = split_master(MUXED, "https://cdn/m.m3u8", include_muxed=True)
    assert pick_variant(variants, "best").height == 1080
    assert pick_variant(variants, "720p").height == 720
    assert pick_variant(variants, "worst").height == 360
    # 480p wanted, none at or under 720 but 360: the tallest that fits
    assert pick_variant(variants, "480p").height == 360


def test_pick_variant_without_resolutions_takes_the_richest():
    variants = split_master(NO_RESOLUTION, "https://cdn/m.m3u8", include_muxed=True)
    assert pick_variant(variants, "best").url == "https://cdn/b.m3u8"
    assert pick_variant(variants, "worst").url == "https://cdn/a.m3u8"


def test_pick_variant_of_nothing():
    assert pick_variant([], "best") is None


def test_height_fit_orders_sources():
    assert height_fit(1080) > height_fit(720) > height_fit(360) > height_fit(0) == 0
    assert height_fit(720, "720p") > height_fit(480, "720p") > height_fit(1080, "720p")
    assert height_fit(1072, "1080p") > height_fit(720, "1080p")  # odd encodes count
    assert height_fit(360, "worst") > height_fit(1080, "worst")


def test_variant_keeps_its_old_positional_shape():
    v = Variant("u", Quality.Q720, None)
    assert (v.height, v.bandwidth) == (0, 0)


def test_subtitle_renditions_from_the_master():
    text = (
        '#EXTM3U\n#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",NAME="English",'
        'LANGUAGE="en",DEFAULT=YES,URI="en.m3u8"\n'
        '#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="s",NAME="Signs",LANGUAGE="en",'
        'FORCED=YES,URI="signs.m3u8"\n'
    )
    subs = subtitle_renditions(text, "https://cdn/x/m.m3u8")
    assert [(s.url, s.lang, s.default, s.forced) for s in subs] == [
        ("https://cdn/x/en.m3u8", "en", True, False),
        ("https://cdn/x/signs.m3u8", "en", False, True),
    ]


def _sub(lang, label=None, forced=False):
    return Subtitle(url=f"https://s/{lang}.vtt", lang=lang, label=label, forced=forced)


def test_subtitle_fit():
    assert subtitle_fit([_sub("English")], "en") == SUBS_FULL
    assert subtitle_fit([_sub("eng")], "en") == SUBS_FULL
    assert subtitle_fit([], "en") == SUBS_UNLISTED
    assert subtitle_fit([_sub("ar"), _sub("fr")], "en") == SUBS_MISSING
    # signs & songs is not dialogue
    assert subtitle_fit([_sub("en", "English (Signs & Songs)")], "en") == SUBS_MISSING
    assert subtitle_fit([_sub("en", forced=True)], "en") == SUBS_MISSING
    # machine-made dialogue is English, just worse than a real track
    assert subtitle_fit([_sub("en", "English (Dubtitle(AI))")], "en") == SUBS_MACHINE
    assert subtitle_fit(
        [_sub("en", "English (Dubtitle(AI))"), _sub("en", "English")], "en"
    ) == SUBS_FULL
    # dub, or no preference: subtitles don't matter
    assert subtitle_fit([_sub("ar")], "en", dubbed=True) == SUBS_FULL
    assert subtitle_fit([_sub("ar")], None) == SUBS_FULL


def test_hosts_that_describe_the_track_in_its_language_field():
    """flixcloud sends "English (Signs & Songs)" as the language, no label."""
    signs = Subtitle(url="u1", lang="English (Signs & Songs)")
    ai = Subtitle(url="u2", lang="English (Dubtitle(AI))")
    full = Subtitle(url="u3", lang="English (Full Subtitles [9volt])")
    assert subtitle_fit([signs], "en") == SUBS_MISSING
    assert subtitle_fit([signs, ai], "en") == SUBS_MACHINE
    assert subtitle_fit([signs, ai, full], "en") == SUBS_FULL


def test_a_full_track_that_mentions_songs_is_not_forced():
    from anime_sh.domain.subtitles import is_forced

    assert not is_forced(Subtitle(url="u", lang="en", label="Full (dialogue + songs)"))
    assert is_forced(Subtitle(url="u", lang="en", label="Signs/Songs"))


def test_the_player_defaults_to_the_full_track_not_signs():
    from anime_sh.domain.subtitles import prioritize_subtitles

    subs = (
        Subtitle(url="signs", lang="English (Signs & Songs)", default=True),
        Subtitle(url="full", lang="English (Full Subtitles [9volt])"),
    )
    assert prioritize_subtitles(subs, "en")[0].url == "full"
