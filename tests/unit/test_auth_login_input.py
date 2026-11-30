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
        ("12345", "12345"),
        ("<12345>", "12345"),
        ("  < 12345 >  ", "12345"),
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
        app, ["auth", "login", "--no-browser"], input="<12345>\ns3cret\nTHECODE\n"
    )
    assert result.exit_code == 1, result.output  # our stub stops it
    assert seen == {"client_id": "12345", "secret": "s3cret", "code": "THECODE"}
    assert "s3cret" not in result.output  # the secret prompt is hidden


def test_login_non_interactive_without_id_explains_without_brackets(monkeypatch):
    _stub(monkeypatch, tty=False)
    result = CliRunner().invoke(app, ["auth", "login", "--no-browser"])
    assert result.exit_code == 1
    assert "anilist.co/settings/developer" in result.output
    assert "<" not in result.output


def test_pasted_code_is_read_hidden(monkeypatch):
    """The code is a credential: it must not be echoed to the terminal."""
    _stub(monkeypatch, tty=True)
    asked: list[dict] = []
    real_prompt = main_mod.typer.prompt

    def spy(text, *a, **k):
        asked.append({"text": text, "hide": bool(k.get("hide_input"))})
        return real_prompt(text, *a, **k)

    monkeypatch.setattr(main_mod.typer, "prompt", spy)
    CliRunner().invoke(app, ["auth", "login", "--no-browser"], input="12345\ns3cret\nTHECODE\n")

    by_text = {a["text"]: a["hide"] for a in asked}
    assert by_text["Paste the code from the page"] is True
    assert by_text["Client ID (the number AniList shows)"] is False


def test_pasted_access_token_is_read_hidden(monkeypatch):
    _stub(monkeypatch, tty=True)
    asked: dict[str, bool] = {}
    real_prompt = main_mod.typer.prompt

    def spy(text, *a, **k):
        asked[text] = bool(k.get("hide_input"))
        return real_prompt(text, *a, **k)

    monkeypatch.setattr(main_mod.typer, "prompt", spy)
    # Empty secret -> implicit-grant path, which asks for the access token.
    CliRunner().invoke(app, ["auth", "login", "--no-browser"], input="12345\n\nNOT-A-TOKEN\n")

    assert asked["Paste the access token (or the full redirect URL)"] is True


def test_client_id_and_secret_come_from_the_environment(monkeypatch):
    seen = _stub(monkeypatch, tty=False)
    monkeypatch.setenv("ANIME_SH_ANILIST_CLIENT_ID", "<555>")
    monkeypatch.setenv("ANIME_SH_ANILIST_CLIENT_SECRET", "envsecret")

    result = CliRunner().invoke(app, ["auth", "login", "--no-browser"], input="THECODE\n")

    assert result.exit_code == 1, result.output  # the stub stops it after exchange
    assert seen["client_id"] == "555"
    assert seen["secret"] == "envsecret"
    assert "envsecret" not in result.output


def test_a_flag_wins_over_the_environment(monkeypatch):
    seen = _stub(monkeypatch, tty=False)
    monkeypatch.setenv("ANIME_SH_ANILIST_CLIENT_ID", "111")
    monkeypatch.setenv("ANIME_SH_ANILIST_CLIENT_SECRET", "envsecret")

    CliRunner().invoke(
        app, ["auth", "login", "--no-browser", "--client-id", "222"], input="THECODE\n"
    )

    assert seen["client_id"] == "222"
