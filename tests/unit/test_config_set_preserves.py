"""`config set` edits the file in place (B-06) and unreadable encodings are a
ConfigError, not a traceback (B-07)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from anime_sh.config.loader import load_config, set_config_value
from anime_sh.domain.errors import ConfigError

HAND_WRITTEN = """\
# my anime-sh config - keep this comment
[ui]
theme = "nord"   # I like nord
episodes = "grid"

# how it plays
[playback]
quality = "720p"
auto_next = true

[providers]
disabled = [
    "zorotv",   # broken
    "animegg",
]

[providers.extra]
note = "a table this code does not model"
"""


@pytest.fixture
def cfg(tmp_path: Path) -> Path:
    return tmp_path / "config.toml"


def test_set_keeps_comments_order_and_unrelated_tables(cfg):
    cfg.write_text(HAND_WRITTEN, encoding="utf-8")

    set_config_value("playback.quality", "1080p", cfg)

    text = cfg.read_text(encoding="utf-8")
    expected = HAND_WRITTEN.replace('quality = "720p"', 'quality = "1080p"')
    assert text == expected
    assert load_config(cfg).playback.quality == "1080p"


def test_trailing_comment_survives_a_replaced_value(cfg):
    cfg.write_text(HAND_WRITTEN, encoding="utf-8")

    set_config_value("ui.theme", "dracula", cfg)

    assert 'theme = "dracula"   # I like nord' in cfg.read_text(encoding="utf-8")


def test_multiline_array_is_replaced_whole(cfg):
    cfg.write_text(HAND_WRITTEN, encoding="utf-8")

    set_config_value("providers.disabled", "anikoto", cfg)

    parsed = tomllib.loads(cfg.read_text(encoding="utf-8"))
    assert parsed["providers"]["disabled"] == ["anikoto"]
    assert parsed["providers"]["extra"] == {"note": "a table this code does not model"}
    assert "# my anime-sh config - keep this comment" in cfg.read_text(encoding="utf-8")


def test_new_key_goes_into_its_existing_section(cfg):
    cfg.write_text(HAND_WRITTEN, encoding="utf-8")

    set_config_value("ui.density", "compact", cfg)

    parsed = tomllib.loads(cfg.read_text(encoding="utf-8"))
    assert parsed["ui"] == {"theme": "nord", "episodes": "grid", "density": "compact"}


def test_new_section_is_appended(cfg):
    cfg.write_text(HAND_WRITTEN, encoding="utf-8")

    set_config_value("player.name", "vlc", cfg)

    text = cfg.read_text(encoding="utf-8")
    assert text.startswith(HAND_WRITTEN)
    assert tomllib.loads(text)["player"] == {"name": "vlc"}


def test_crlf_files_stay_crlf(cfg):
    cfg.write_bytes(HAND_WRITTEN.replace("\n", "\r\n").encode("utf-8"))

    set_config_value("ui.density", "compact", cfg)
    set_config_value("player.name", "vlc", cfg)

    raw = cfg.read_bytes()
    assert b"\r\n" in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")


def test_a_bom_file_is_edited_and_loads(cfg):
    cfg.write_bytes(b"\xef\xbb\xbf" + HAND_WRITTEN.encode("utf-8"))

    set_config_value("playback.quality", "480p", cfg)

    assert load_config(cfg).playback.quality == "480p"


def test_invalid_value_leaves_the_file_byte_identical(cfg):
    cfg.write_text(HAND_WRITTEN, encoding="utf-8")
    before = cfg.read_bytes()

    with pytest.raises(ConfigError):
        set_config_value("playback.quality", "ultra", cfg)
    with pytest.raises(ConfigError):
        set_config_value("providers.parallel", "many", cfg)

    assert cfg.read_bytes() == before


def test_a_file_that_cannot_be_edited_safely_is_refused_not_clobbered(cfg):
    # `ui.theme` set twice (dotted + table) is invalid TOML to begin with.
    cfg.write_text('ui.theme = "nord"\n[ui]\nepisodes = "grid"\n', encoding="utf-8")
    before = cfg.read_bytes()

    with pytest.raises(ConfigError):
        set_config_value("ui.density", "compact", cfg)

    assert cfg.read_bytes() == before


def test_value_with_a_newline_or_quote_still_writes_loadable_toml(cfg):
    set_config_value("player.args", 'a"b', cfg)
    assert tomllib.loads(cfg.read_text(encoding="utf-8"))["player"]["args"] == ['a"b']


def test_no_temp_files_are_left_behind(cfg):
    cfg.write_text(HAND_WRITTEN, encoding="utf-8")
    set_config_value("ui.density", "compact", cfg)
    assert [p.name for p in cfg.parent.iterdir()] == ["config.toml"]


# --- B-07 -------------------------------------------------------------------
def test_utf16_config_is_a_config_error(cfg):
    cfg.write_bytes(b"\xff\xfe" + '[ui]\ntheme = "nord"\n'.encode("utf-16-le"))

    with pytest.raises(ConfigError, match="UTF-16"):
        load_config(cfg)


def test_utf16_without_bom_and_latin1_are_config_errors(cfg):
    cfg.write_bytes("[ui]\ntheme = \"caf\xe9\"\n".encode("latin-1"))
    with pytest.raises(ConfigError, match="UTF-8"):
        load_config(cfg)


def test_config_set_on_utf16_file_is_a_config_error_and_untouched(cfg):
    data = b"\xff\xfe" + '[ui]\ntheme = "nord"\n'.encode("utf-16-le")
    cfg.write_bytes(data)

    with pytest.raises(ConfigError):
        set_config_value("ui.theme", "dracula", cfg)

    assert cfg.read_bytes() == data
