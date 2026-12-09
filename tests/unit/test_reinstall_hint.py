"""Repair advice must match how this copy of anime-sh was installed.

The standalone Windows exe has no uv, pip or Python behind it. Telling its user
to run `uv tool install --force "anime-sh[tui]"` hands a non-programmer a
command for a tool they do not have, and they uninstall instead.
"""

from __future__ import annotations

import sys

from anime_sh.cli import doctor
from anime_sh.cli.reinstall import (
    UV_REINSTALL,
    WINDOWS_INSTALLER,
    reinstall_advice,
    reinstall_command,
)


class _Tty:
    def isatty(self) -> bool:
        return True


def test_a_python_install_is_told_to_reinstall_with_the_tui_extra(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert reinstall_command() == UV_REINSTALL
    assert "anime-sh[tui]" in reinstall_advice()


def test_the_standalone_exe_is_told_to_rerun_the_installer_not_uv(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert reinstall_command() == WINDOWS_INSTALLER
    assert "install.ps1" in reinstall_advice()
    assert "uv " not in reinstall_advice()
    assert "pip " not in reinstall_advice()


def test_doctor_on_the_exe_without_the_terminal_ui_points_at_the_installer(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setitem(sys.modules, "anime_sh.tui", None)
    monkeypatch.setitem(sys.modules, "anime_sh.tui.coverart", None)
    monkeypatch.setattr(sys, "__stdout__", _Tty())

    check = doctor._check_cover_art()

    assert not check.ok
    assert WINDOWS_INSTALLER in check.detail
    assert "uv tool" not in check.detail
