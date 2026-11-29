"""Contract between PlaybackService and its UIs: typed events and the
NoStreamsFound attempt summary."""

from __future__ import annotations

import pytest

from anime_sh.domain.errors import (
    NoDubAvailable,
    NoStreamsFound,
    PlaybackAttempt,
)
from anime_sh.domain.events import PlaybackEvent, event_kind


def test_event_is_a_str_with_a_kind():
    ev = PlaybackEvent("Episode 9 - trying megaplay...", "status", 9.0)
    assert isinstance(ev, str) and ev == "Episode 9 - trying megaplay..."
    assert ev.kind == "status" and ev.episode == 9.0 and not ev.changes_marks
    assert PlaybackEvent("done", "completed").changes_marks
    assert event_kind("legacy plain string") == "status"
    with pytest.raises(ValueError):
        PlaybackEvent("x", "bogus")


def test_no_streams_found_is_backward_compatible():
    e = NoStreamsFound("plain")
    assert str(e) == "plain" and e.reason == "exhausted" and e.attempts == ()
    assert e.summary() == ""


def test_summary_lists_attempts_and_hides_duplicates():
    e = NoStreamsFound(
        "nothing played",
        attempts=[
            PlaybackAttempt("anikoto", "megaplay", "start_timeout", "25s"),
            PlaybackAttempt("anikoto", "megaplay-2", "duplicate"),
            PlaybackAttempt("hianime", None, "no_episode"),
        ],
    )
    assert e.summary() == (
        "anikoto/megaplay: didn't start in time (25s); hianime: doesn't list it"
    )


def test_no_dub_is_a_no_streams_found():
    e = NoDubAvailable("no dub")
    assert isinstance(e, NoStreamsFound) and e.reason == "no_dub"
