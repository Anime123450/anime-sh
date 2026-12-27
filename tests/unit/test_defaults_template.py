"""`defaults.toml` is offered as the file to copy, so it must match the code."""
from __future__ import annotations

import pathlib
import tomllib

from anime_sh.config.schema import Config

TEMPLATE = pathlib.Path(__file__).parents[2] / "src/anime_sh/config/defaults.toml"


def test_the_template_says_what_the_code_does():
    config = Config()
    wrong = {
        f"{section}.{key}": (value, getattr(getattr(config, section), key))
        for section, values in tomllib.loads(TEMPLATE.read_text(encoding="utf-8")).items()
        for key, value in values.items()
        if getattr(getattr(config, section), key) != value
    }
    assert not wrong, f"template value, then the real default: {wrong}"
