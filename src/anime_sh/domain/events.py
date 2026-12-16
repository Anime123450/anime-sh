"""Typed playback status events.

``PlaybackService`` reports progress through one ``on_event`` callback. The
events used to be bare strings, so the TUI could not tell "trying megaplay..."
from "episode 9 finished" and re-rendered the whole episode list on every line
(which also threw the cursor back to the next-unwatched row). A
:class:`PlaybackEvent` *is* a ``str`` -- every existing ``print(msg)`` consumer
keeps working -- but also carries ``kind`` (and the episode it concerns), so a
consumer can react to the ones that matter.

Messages are plain text, never markup: renderers must not interpret them.
"""

from __future__ import annotations

from typing import Self

#: status          resolving / "trying <host>..." progress
#: attempt_failed  a stream or provider was given up on; the walk continues
#: started         first frame confirmed for an episode
#: completed       an episode finished (progress marks changed)
#: next_episode    auto-next (or the player's next/previous keys) moved on to
#:                 another episode
#: skip            intro/outro skipped
#: sync            tracker (AniList) sync result
#: warning         something degraded that the user should know about
EVENT_KINDS = (
    "status", "attempt_failed", "started", "completed",
    "next_episode", "skip", "sync", "warning",
)

#: Kinds after which watched/progress marks may have changed.
MARK_CHANGING_KINDS = frozenset({"started", "completed", "next_episode"})


class PlaybackEvent(str):
    """A status line (``str``) that also says what kind of event it is."""

    kind: str
    episode: float | None

    def __new__(
        cls, message: str, kind: str = "status", episode: float | None = None
    ) -> Self:
        if kind not in EVENT_KINDS:
            raise ValueError(f"unknown playback event kind {kind!r}")
        obj = super().__new__(cls, message)
        obj.kind = kind
        obj.episode = episode
        return obj

    @property
    def changes_marks(self) -> bool:
        return self.kind in MARK_CHANGING_KINDS


def event_kind(msg: object) -> str:
    """``kind`` of an event, treating a plain legacy ``str`` as ``status``."""
    return getattr(msg, "kind", "status")
