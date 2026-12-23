"""Shared by every test.

The one rule here: a test never sees the machine it runs on. anime-sh keeps a
person's watch history in one file, and "remember to fake the path" is not a
good enough guard for a contributor's own library.
"""

from __future__ import annotations

import itertools
import logging
from types import SimpleNamespace

import pytest

from anime_sh.config import paths

_homes = itertools.count()


@pytest.fixture(autouse=True)
def _own_home(monkeypatch, tmp_path_factory):
    """An empty home for each test. Nothing is created until something writes."""
    home = tmp_path_factory.getbasetemp() / "homes" / str(next(_homes))
    monkeypatch.setattr(paths, "_dirs", SimpleNamespace(
        user_config_dir=str(home / "config"),
        user_data_dir=str(home / "data"),
        user_cache_dir=str(home / "cache"),
    ))
    logger = logging.getLogger("anime_sh")
    before = list(logger.handlers)
    yield
    # The CLI's entry point sends the log to a file in that home.
    for handler in logger.handlers[:]:
        if handler not in before:
            handler.close()
            logger.removeHandler(handler)
