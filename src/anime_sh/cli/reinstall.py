"""The command that repairs *this* copy of anime-sh, by how it was installed.

The advice used to be `uv tool install --force "anime-sh[tui]"` everywhere. On
the standalone Windows exe (scoop, chocolatey, install.ps1) that is a command
for a tool the person does not have, about an install they never made: the one
place it was printed most -- an exe built without its terminal UI -- was the
one place it could not help. Someone who is not a programmer reads that, gives
up, and uninstalls.
"""

from __future__ import annotations

import sys

#: The Windows one-liner from the README. Re-running it updates an existing
#: scoop install and repairs a missing one, so it is the single answer that
#: works whatever state the machine is in.
WINDOWS_INSTALLER = (
    "irm https://raw.githubusercontent.com/Anime123450/anime-sh/master/install.ps1 | iex"
)
UV_REINSTALL = 'uv tool install --force "anime-sh[tui]"'


def is_standalone_build() -> bool:
    """True inside the PyInstaller exe, which has no uv, pip or Python behind it."""
    return bool(getattr(sys, "frozen", False))


def reinstall_command() -> str:
    """One command, copy-pasteable as is, that gives back a complete anime-sh."""
    return WINDOWS_INSTALLER if is_standalone_build() else UV_REINSTALL


def reinstall_advice() -> str:
    """``reinstall_command()`` with the words a person needs to run it."""
    if is_standalone_build():
        return f"update it by running this in PowerShell: {WINDOWS_INSTALLER}"
    return f"reinstall with the tui extra: {UV_REINSTALL}"
