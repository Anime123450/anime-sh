"""B-17: environment failures are one line, not a traceback with locals."""

from __future__ import annotations

import httpx
import pytest
import typer

import anime_sh.cli.main as main_mod
from anime_sh.cli.main import _one_line_error, app


def _status_error(code: int, url: str = "https://api.example.org/v1/x?token=SECRET") -> Exception:
    req = httpx.Request("GET", url)
    return httpx.HTTPStatusError("boom", request=req, response=httpx.Response(code, request=req))


def test_http_status_names_the_host_but_never_the_query():
    line = _one_line_error(_status_error(503))
    assert line is not None and "api.example.org" in line and "503" in line
    assert "SECRET" not in line


@pytest.mark.parametrize(
    ("exc", "needle"),
    [
        (httpx.ConnectError("x"), "could not reach the network"),
        (httpx.ReadTimeout("x"), "timed out"),
        (FileNotFoundError(2, "No such file or directory", "C:/x/y.toml"), "No such file"),
        (PermissionError(13, "Permission denied", "C:/x/token"), "Permission denied"),
    ],
)
def test_environment_failures_become_one_line(exc, needle):
    line = _one_line_error(exc)
    assert line is not None and needle in line
    assert "\n" not in line


def test_a_real_bug_is_not_swallowed():
    assert _one_line_error(KeyError("x")) is None
    assert _one_line_error(ZeroDivisionError()) is None


@pytest.mark.parametrize("exc", [httpx.ConnectError("down"), FileNotFoundError(2, "gone", "f")])
def test_main_prints_one_line_and_exits_1(monkeypatch, capsys, exc):
    def boom():
        raise exc

    monkeypatch.setattr(main_mod, "app", boom)
    monkeypatch.setattr(main_mod.sys, "argv", ["anime", "providers"])
    monkeypatch.delenv("ANIME_SH_DEBUG", raising=False)

    with pytest.raises(SystemExit) as e:
        main_mod.main()

    out = capsys.readouterr().out
    assert e.value.code == 1
    assert "Error:" in out and "Traceback" not in out
    assert len(out.strip().splitlines()) == 1


def test_a_programming_error_still_raises(monkeypatch):
    def boom():
        raise KeyError("bug")

    monkeypatch.setattr(main_mod, "app", boom)
    monkeypatch.setattr(main_mod.sys, "argv", ["anime", "providers"])
    with pytest.raises(KeyError):
        main_mod.main()


def test_debug_env_keeps_the_traceback(monkeypatch):
    def boom():
        raise httpx.ConnectError("down")

    monkeypatch.setattr(main_mod, "app", boom)
    monkeypatch.setattr(main_mod.sys, "argv", ["anime", "providers"])
    monkeypatch.setenv("ANIME_SH_DEBUG", "1")
    with pytest.raises(httpx.ConnectError):
        main_mod.main()


def test_locals_are_not_shown_in_crash_output():
    assert isinstance(app, typer.Typer)
    assert app.pretty_exceptions_show_locals is False
