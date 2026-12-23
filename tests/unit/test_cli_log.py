"""Diagnostics belong in a file; what a person must know belongs on the screen."""

from __future__ import annotations

import logging

import pytest

from anime_sh.cli import log


@pytest.fixture
def logger(tmp_path, monkeypatch):
    monkeypatch.setattr(log, "log_path", lambda: tmp_path / "logs" / "anime-sh.log")
    monkeypatch.delenv("ANIME_SH_DEBUG", raising=False)
    root = logging.getLogger("anime_sh")
    before, level = list(root.handlers), root.level
    yield tmp_path / "logs" / "anime-sh.log"
    for handler in set(root.handlers) - set(before):
        handler.close()
        root.removeHandler(handler)
    root.setLevel(level)


def test_a_failing_provider_is_logged_and_not_shown(logger, capsys):
    log.start()
    logging.getLogger("anime_sh.app.providers").warning("provider %s crashed", "x")
    assert "provider x crashed" in logger.read_text("utf-8")
    assert capsys.readouterr().err == ""


def test_a_damaged_library_is_both(logger, capsys):
    log.start()
    logging.getLogger("anime_sh.infra.db.database").warning("your library is kept at Z")
    assert "kept at Z" in logger.read_text("utf-8")
    assert "kept at Z" in capsys.readouterr().err


def test_nothing_is_written_when_nothing_went_wrong(logger):
    log.start()
    assert not logger.exists()


def test_a_large_log_is_set_aside(logger, monkeypatch):
    monkeypatch.setattr(log, "_MAX_BYTES", 10)
    logger.parent.mkdir()
    logger.write_text("x" * 50)
    log.start()
    assert not logger.exists() and logger.with_suffix(".old.log").exists()
