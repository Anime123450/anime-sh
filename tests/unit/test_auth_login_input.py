"""`anime auth login` input handling: pasted ``<...>`` placeholders are
tolerated, and missing credentials are asked for instead of being an error."""

from __future__ import annotations

import webbrowser

import pytest
from typer.testing import CliRunner

import anime_sh.infra.tracker as tracker_mod
import anime_sh.infra.tracker.tokens as tokens_mod
import anime_sh.cli.main as main_mod
from anime_sh.cli.main import _unbracket, app
from anime_sh.domain.errors import AnimeShError


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        ("51751", "51751"),
        ("<51751>", "51751"),
        ("  < 51751 >  ", "51751"),
        ("abc<def>", "abc<def>"),  # only a full wrapper is stripped
        ("<>", "<>"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_unbracket(raw, want):
    assert _unbracket(raw) == want


def _stub(monkeypatch, *, tty: bool):
    seen: dict = {}

    async def fake_exchange(client_id, secret, code):
        seen.update(client_id=client_id, secret=secret, code=code)
        raise AnimeShError("stop before the network")

    monkeypatch.setattr(tokens_mod, "load_client_id", lambda: None)
    monkeypatch.setattr(tracker_mod, "exchange_code", fake_exchange)
    monkeypatch.setattr(webbrowser, "open", lambda *a, **k: True)
    monkeypatch.setattr(main_mod, "_stdin_is_interactive", lambda: tty)
    return seen


def test_login_without_flags_asks_for_id_and_hidden_secret(monkeypatch):
    seen = _stub(monkeypatch, tty=True)
    result = CliRunner().invoke(
        app, ["auth", "login", "--no-browser"], input="<51751>\ns3cret\nTHECODE\n"
    )
    assert result.exit_code == 1, result.output  # our stub stops it
    assert seen == {"client_id": "51751", "secret": "s3cret", "code": "THECODE"}
    assert "s3cret" not in result.output  # the secret prompt is hidden


def test_login_non_interactive_without_id_explains_without_brackets(monkeypatch):
    _stub(monkeypatch, tty=False)
    result = CliRunner().invoke(app, ["auth", "login", "--no-browser"])
    assert result.exit_code == 1
    assert "anilist.co/settings/developer" in result.output
    assert "<" not in result.output
