"""`anime play`: playback events are plain text, and a failed walk says what
was tried.

Titles and error strings contain square brackets (``[Oshi no Ko]``, ``[/x]``).
Printed through rich as markup they vanish or raise ``MarkupError``; and a bare
"no source worked" tells the user nothing about the five providers that failed.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from anime_sh.cli import main as cli_main
from anime_sh.cli.main import app
from anime_sh.config import Config
from anime_sh.domain.errors import NoDubAvailable, NoStreamsFound, PlaybackAttempt
from anime_sh.domain.events import PlaybackEvent

from .fakes import NothingWatched, make_anime

runner = CliRunner()


def _container(play):
    anime = make_anime(1, "[Oshi no Ko]")
    seen: dict = {}

    class _Search:
        async def best_match(self, query):
            return anime

    class _Playback:
        def set_on_event(self, cb):
            seen["cb"] = cb

        async def available_episodes(self, a, audio=None):
            return []

        async def play_and_track(self, a, episode, audio=None):
            await play(seen["cb"])

    async def aclose():
        return None

    return SimpleNamespace(
        search=_Search(),
        library_service=NothingWatched(),
        playback=_Playback(),
        download=SimpleNamespace(local_path=lambda a, e: None),
        aclose=aclose,
    )


@pytest.fixture
def run(monkeypatch):
    def _run(play):
        fake = _container(play)
        monkeypatch.setattr(cli_main, "build_container", lambda *a, **k: fake)
        monkeypatch.setattr(cli_main, "load_config", lambda *a, **k: Config())
        return runner.invoke(app, ["play", "x", "-e", "1"])

    return _run


def test_events_with_markup_are_printed_literally(run):
    async def play(cb):
        cb(PlaybackEvent("trying [/x] on [Oshi no Ko]", "status", 1.0))
        cb("plain [bold]string[/bold]")

    result = run(play)

    assert result.exit_code == 0, result.output
    assert "trying [/x] on [Oshi no Ko]" in result.output
    assert "plain [bold]string[/bold]" in result.output


def test_no_streams_prints_what_was_tried(run):
    async def play(cb):
        raise NoStreamsFound(
            "no source worked for [Oshi no Ko] ep 1",
            reason="exhausted",
            attempts=[
                PlaybackAttempt("anikoto", "megaplay", "start_timeout"),
                PlaybackAttempt("hianime", None, "no_episode"),
            ],
        )

    result = run(play)

    assert result.exit_code == 2
    assert "no source worked for [Oshi no Ko] ep 1" in result.output
    assert "anikoto/megaplay: didn't start in time" in result.output
    assert "hianime: doesn't list it" in result.output


def test_error_text_with_a_stray_closing_tag_does_not_crash(run):
    async def play(cb):
        raise NoStreamsFound("boom [/x]", attempts=[PlaybackAttempt("p", "[/y]", "unresolved")])

    result = run(play)

    assert result.exit_code == 2
    assert "boom [/x]" in result.output
    assert "MarkupError" not in result.output


def test_no_dub_hints_at_dropping_the_flag(run):
    async def play(cb):
        raise NoDubAvailable("no dub")

    result = run(play)

    assert result.exit_code == 2
    assert "no dub" in result.output
    assert "drop --dub" in result.output
