from anime_sh.config.schema import PlaybackConfig
from anime_sh.domain.models import Subtitle
from anime_sh.domain.subtitles import prioritize_subtitles, player_language_tags


def test_player_language_tag_accepts_english_bcp47_and_legacy_codes():
    assert player_language_tags("en-US") == "eng,en"
    assert player_language_tags("English") == "eng,en"
    assert player_language_tags("ja-JP") == "ja"
    assert player_language_tags("") == ""


def test_subtitles_default_to_english_preference():
    assert PlaybackConfig().subtitle_lang == "en"


def test_preferred_language_beats_provider_default_and_understands_english_labels():
    subtitles = (
        Subtitle("https://sub/fr.vtt", "fr", default=True),
        Subtitle("https://sub/en.vtt", "English (US)"),
        Subtitle("https://sub/eng.vtt", "eng"),
    )
    ordered = prioritize_subtitles(subtitles, "en")
    assert [sub.url for sub in ordered] == [
        "https://sub/en.vtt", "https://sub/eng.vtt", "https://sub/fr.vtt"
    ]


def test_missing_preferred_language_falls_back_to_source_default():
    subtitles = (
        Subtitle("https://sub/fr.vtt", "fr"),
        Subtitle("https://sub/ja.vtt", "ja", default=True),
    )
    ordered = prioritize_subtitles(subtitles, "en")
    assert ordered[0].url == "https://sub/ja.vtt"


# --- forced (signs and songs) tracks: live AniZone Overgeared e1, 2026-11-30 ---
_AZ = "https://cdn/subtitles/"


def test_forced_track_listed_first_is_not_picked_over_full_dialogue():
    subtitles = (
        Subtitle(_AZ + "0_en.ass", "en", "English - Forced", forced=True),
        Subtitle(_AZ + "1_en.ass", "en", "English", default=True),
        Subtitle(_AZ + "2_en.srt", "en", "English - SDH"),
    )
    ordered = prioritize_subtitles(subtitles, "en")
    assert [s.url for s in ordered] == [
        _AZ + "1_en.ass",
        _AZ + "2_en.srt",
        _AZ + "0_en.ass",
    ]


def test_forced_is_recognised_from_the_label_when_the_provider_has_no_flag():
    subtitles = (
        Subtitle("https://sub/signs.ass", "en", "English (Signs & Songs)"),
        Subtitle("https://sub/full.ass", "en", "English"),
    )
    assert prioritize_subtitles(subtitles, "en")[0].url == "https://sub/full.ass"


def test_full_track_beats_sdh_even_when_sdh_comes_first():
    subtitles = (
        Subtitle("https://sub/sdh.srt", "en", "English [CC]"),
        Subtitle("https://sub/full.ass", "en", "English"),
    )
    assert prioritize_subtitles(subtitles, "en")[0].url == "https://sub/full.ass"


def test_a_forced_preferred_language_track_still_beats_another_language():
    subtitles = (
        Subtitle("https://sub/fr.ass", "fr", "French", default=True),
        Subtitle("https://sub/en-forced.ass", "en", "English - Forced", forced=True),
    )
    assert prioritize_subtitles(subtitles, "en")[0].url == "https://sub/en-forced.ass"


def test_plain_labels_keep_source_order():
    subtitles = (
        Subtitle("https://sub/a.vtt", "en", "English"),
        Subtitle("https://sub/b.vtt", "en", "English 2"),
    )
    assert [s.url for s in prioritize_subtitles(subtitles, "en")] == [
        "https://sub/a.vtt",
        "https://sub/b.vtt",
    ]
