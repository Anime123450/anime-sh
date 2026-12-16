"""What the Detail screen tells you when an episode will not play (TUI-01/09)."""

from __future__ import annotations

from anime_sh.domain.errors import (
    NoDubAvailable,
    NoStreamsFound,
    PlaybackAttempt,
)
from anime_sh.domain.models import Audio
from anime_sh.tui import AnimeShApp, TuiServices
from anime_sh.tui.screens.detail import DetailScreen, failure_text
from anime_sh.tui.screens.sources import SourcesScreen

from .test_app import (
    FakeLibrary,
    FakeMetadata,
    FakePlayback,
    FakeSearch,
    _anime,
    _noop,
)
from .workers import wait_for_workers

ATTEMPTS = (
    PlaybackAttempt("anikoto", "megaplay", "start_timeout"),
    PlaybackAttempt("hianime", None, "no_episode"),
)


class RaisingPlayback(FakePlayback):
    def __init__(self, error: Exception):
        super().__init__()
        self.error = error
        self.available = [1.0, 2.0, 3.0]

    async def play_and_track(self, anime, number, *, audio=None, source=None):
        self.played.append((anime.id.anilist, number))
        raise self.error


def _setup(error, *, audio=None, title="Frieren"):
    playback = RaisingPlayback(error)
    services = TuiServices(
        search=FakeSearch(), metadata=FakeMetadata(), library=FakeLibrary(),
        playback=playback, aclose=_noop,
    )
    app = AnimeShApp(services, theme="tokyo-night")
    return app, playback, DetailScreen(_anime(1, title, eps=3), audio=audio)


async def _play_first(app, pilot, detail):
    await pilot.pause()
    await app.push_screen(detail)
    await pilot.pause()
    await wait_for_workers(app)
    await pilot.pause()
    episodes = detail.query_one("#episodes")
    episodes.focus()
    episodes.index = 0
    await pilot.press("enter")
    await pilot.pause()
    await wait_for_workers(app)
    await pilot.pause()


def _error_toasts(app):
    return [n for n in app._notifications if n.severity == "error"]


def test_failure_text_says_what_was_tried_once():
    err = NoStreamsFound(
        "couldn't play 'Frieren' ep 1 — no source worked; tried "
        "anikoto/megaplay: didn't start in time",
        reason="exhausted", attempts=ATTEMPTS[:1],
    )
    text = failure_text(1, err)
    # The service message already carries the attempt line: not repeated.
    assert text.count("anikoto/megaplay: didn't start in time") == 1
    assert text.startswith("Episode 1: couldn't play")
    assert text.endswith("s pick source · Enter retry")


def test_failure_text_adds_the_summary_when_the_message_lacks_it():
    err = NoStreamsFound("no provider lists it", reason="no_episode", attempts=ATTEMPTS)
    text = failure_text(7, err)
    assert "Tried: anikoto/megaplay: didn't start in time; hianime: doesn't list it" in text
    assert "Enter retry" in text


def test_failure_text_survives_a_bare_error():
    text = failure_text(2, NoStreamsFound())
    assert "Episode 2" in text and "Enter retry" in text


async def test_failure_toast_lists_attempts_hint_and_lasts_15s():
    err = NoStreamsFound("no source worked", reason="exhausted", attempts=ATTEMPTS)
    app, playback, detail = _setup(err)
    async with app.run_test() as pilot:
        await _play_first(app, pilot, detail)
        toasts = _error_toasts(app)
        assert len(toasts) == 1
        toast = toasts[0]
        assert "anikoto/megaplay: didn't start in time" in toast.message
        assert "s pick source · Enter retry" in toast.message
        assert toast.timeout == 15
        # A sub failure is not a reason to throw the picker at you.
        assert not isinstance(app.screen, SourcesScreen)


async def test_hint_is_shown_even_with_no_pinned_source():
    err = NoStreamsFound("nothing", reason="no_match")
    app, _, detail = _setup(err)
    async with app.run_test() as pilot:
        await _play_first(app, pilot, detail)
        assert detail.source is None
        assert "Enter retry" in _error_toasts(app)[0].message


async def test_title_in_brackets_does_not_break_the_failure_toast():
    err = NoStreamsFound(
        "couldn't play '[Oshi no Ko]' ep 1 — no source worked [/x]",
        reason="exhausted", attempts=ATTEMPTS,
    )
    app, _, detail = _setup(err, title="[Oshi no Ko]")
    async with app.run_test() as pilot:
        await _play_first(app, pilot, detail)
        assert "[Oshi no Ko]" in _error_toasts(app)[0].message
        assert app.is_running


async def test_picker_opens_only_for_no_dub():
    app, _, detail = _setup(
        NoDubAvailable("no English dub of 'Frieren' found", attempts=ATTEMPTS),
        audio=Audio.DUB,
    )
    async with app.run_test() as pilot:
        await _play_first(app, pilot, detail)
        assert isinstance(app.screen, SourcesScreen)


async def test_dub_preference_alone_does_not_open_the_picker():
    # Dub is wanted, but the walk failed for another reason (hosts down): the
    # picker would only offer sources that were just tried.
    err = NoStreamsFound("no source worked", reason="exhausted", attempts=ATTEMPTS)
    app, _, detail = _setup(err, audio=Audio.DUB)
    async with app.run_test() as pilot:
        await _play_first(app, pilot, detail)
        assert not isinstance(app.screen, SourcesScreen)
        assert _error_toasts(app)
