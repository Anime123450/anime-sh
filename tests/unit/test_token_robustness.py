"""Token file: atomic write (B-16) and tolerance for junk contents."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from anime_sh.infra.tracker import tokens
from anime_sh.infra.tracker.tokens import (
    clear_token,
    load_client_id,
    load_token,
    save_token,
)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "sub" / "anilist.json"


@pytest.mark.parametrize("junk", ["[]", "null", '"tok"', "42", "true", "{", "", "\x00\x01"])
def test_non_dict_or_broken_json_reads_as_not_linked(path, junk):
    path.parent.mkdir(parents=True)
    path.write_text(junk, encoding="utf-8")

    assert load_token(path) is None
    assert load_client_id(path) is None


def test_non_utf8_bytes_read_as_not_linked(path):
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe{\x00")

    assert load_token(path) is None
    assert load_client_id(path) is None


def test_wrong_typed_fields_are_ignored(path):
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"access_token": ["x"], "client_id": {"a": 1}}), encoding="utf-8")

    assert load_token(path) is None
    assert load_client_id(path) is None


def test_bom_token_file_still_loads(path):
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"access_token": "t", "client_id": 7}).encode())

    assert load_token(path) == "t"
    assert load_client_id(path) == "7"


def test_save_round_trips_and_leaves_no_temp_files(path):
    save_token("tok", client_id="123", path=path)

    assert load_token(path) == "tok"
    assert load_client_id(path) == "123"
    assert [p.name for p in path.parent.iterdir()] == ["anilist.json"]


def test_a_failed_write_keeps_the_previous_token(path, monkeypatch):
    """The old code truncated first: a failure mid-write logged the user out."""
    save_token("old", client_id="1", path=path)

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(tokens.json, "dumps", boom)
    with pytest.raises(OSError):
        save_token("new", path=path)

    assert load_token(path) == "old"
    assert [p.name for p in path.parent.iterdir()] == ["anilist.json"], "temp file leaked"


def test_replace_failure_cleans_up_and_keeps_the_old_file(path, monkeypatch):
    save_token("old", path=path)

    def no_replace(src, dst):
        raise PermissionError("locked by another process")

    monkeypatch.setattr(tokens.os, "replace", no_replace)
    with pytest.raises(PermissionError):
        save_token("new", path=path)

    assert load_token(path) == "old"
    assert [p.name for p in path.parent.iterdir()] == ["anilist.json"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX mode bits")
def test_token_file_is_0600_even_over_a_looser_old_file(path):
    path.parent.mkdir(parents=True)
    path.write_text("{}", encoding="utf-8")
    os.chmod(path, 0o644)

    save_token("tok", path=path)

    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_clear_token(path):
    save_token("tok", path=path)
    assert clear_token(path) is True
    assert clear_token(path) is False
