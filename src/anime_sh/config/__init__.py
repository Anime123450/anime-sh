"""Configuration: schema, loading, precedence.

The names below load on first use. Importing any module of a package runs its
``__init__`` first, so asking only where the log file lives used to build every
pydantic model there is, on commands that never read a setting.
"""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .loader import config_path, load_config, set_config_value
    from .schema import Config

__all__ = ["Config", "load_config", "config_path", "set_config_value"]


def __getattr__(name: str):
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(".schema" if name == "Config" else ".loader", __name__), name)
