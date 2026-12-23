"""Where you are in a show, and so what pressing play should do.

``resume``, ``continue``, ``play`` and the home screen all need this answer, and
each used to work out its own. They disagreed: ``continue`` listed an episode
that had not aired as ready, ``resume`` then tried to play it, and ``play``
ignored your progress and started from episode 1.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum

from .models import Anime, WatchProgress


class State(StrEnum):
    START = "start"  #: nothing watched yet
    RESUME = "resume"  #: stopped part-way through an episode
    READY = "ready"  #: the next episode is out
    WAITING = "waiting"  #: the next episode has not aired
    FINISHED = "finished"  #: every episode watched


@dataclass(frozen=True, slots=True)
class NextUp:
    state: State
    #: The episode to play, or the one being waited for. The last one watched
    #: when there is nothing left.
    episode: float
    #: Your furthest row of progress, which this was worked out from. None for a
    #: show you have not started.
    last: WatchProgress | None = None
    #: When a WAITING episode is due, if that is known.
    airs_at: datetime | None = None

    @property
    def playable(self) -> bool:
        return self.state in (State.START, State.RESUME, State.READY)

    @property
    def fraction(self) -> float:
        """How far into the episode you stopped, 0-1. 0 when that is unknown or
        this is not an episode you are part-way through."""
        return self.last.fraction if self.last and self.state is State.RESUME else 0.0


def air_date(anime: Anime, episode: float) -> datetime | None:
    """When ``episode`` airs, or aired: AniList's own date where it gave one,
    otherwise weekly from the one it did give."""
    exact = dict(anime.airing_schedule)
    if int(episode) in exact:
        return exact[int(episode)]
    if anime.next_airing_episode is None or anime.next_airing_at is None:
        return None
    return anime.next_airing_at + timedelta(weeks=int(episode) - anime.next_airing_episode)


def next_up(
    anime: Anime,
    progress: Iterable[WatchProgress] = (),
    now: datetime | None = None,
) -> NextUp:
    """What to watch next, from the show's schedule and your progress in it.

    Keyed on the *furthest* episode touched, the same rule the Continue Watching
    query uses: going back to rewatch episode 3 of a show you are thirty episodes
    into does not move you back to episode 4.
    """
    now = now or datetime.now(timezone.utc)
    touched = [p for p in progress if p.completed or p.position_s > 0]
    if not touched:
        if anime.has_released(now):
            return NextUp(State.START, 1.0)
        return NextUp(State.WAITING, 1.0, airs_at=anime.next_airing_at)

    furthest = max(touched, key=lambda p: p.episode)
    if furthest.resumable:
        return NextUp(State.RESUME, furthest.episode, furthest)

    episode = furthest.next_episode
    aired = anime.aired_through(now)
    if aired is not None and episode <= aired:
        return NextUp(State.READY, episode, furthest)
    if anime.episode_count is not None and episode > anime.episode_count:
        return NextUp(State.FINISHED, furthest.episode, furthest)
    if aired is not None:
        due = air_date(anime, episode)
        # A date already behind us comes from a schedule saved some time ago.
        # The episode is out by now, or near enough that trying is right:
        # refusing one that exists is the worse mistake.
        if due is None or due > now:
            return NextUp(State.WAITING, episode, furthest, due)
    # No schedule to go by. Usually a show that ended years ago, so offer it.
    return NextUp(State.READY, episode, furthest)
