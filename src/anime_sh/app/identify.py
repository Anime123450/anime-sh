"""Which show, and which episode, a person means.

Every command that takes a title asks here, so ``play``, ``download``, ``mark``
and the rest cannot disagree about what "attack on titan" is.

Two things decide it, in this order:

1. **A show you are in the middle of.** AniList has eight entries called Attack
   on Titan. Four episodes into season 2, the words "attack on titan" mean that
   one, and only this machine knows it.
2. **AniList's best match**, for everything else.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from dataclasses import dataclass, field
from typing import Protocol

from ..domain.errors import AnimeShError
from ..domain.models import Anime
from ..domain.next_up import NextUp, State, next_up
from ..domain.request import Request
from .search import SearchService, _norm

#: "Frieren: Beyond Journey's End", "Re:ZERO -Starting Life in Another World-":
#: the name people use, then a subtitle. The space matters: "Re:ZERO" is a name.
_SUBTITLE = re.compile(r"(?::\s|\s[-\u2013\u2014~]).*$")
_LATER_SEASON = re.compile(
    r"\s+(?:season\s+\d+|\d+(?:st|nd|rd|th)\s+season|(?:the\s+)?final\s+season"
    r"|s\d+|part\s+\d+|cour\s+\d+|i{2,3}|iv|vi{0,3})$",
    re.I,
)

#: How many sequels to walk through looking for where you are. Longer than any
#: real chain of seasons; it is here so that a loop in the data ends.
_MAX_SEASONS = 20


class _Library(Protocol):
    async def continue_watching(self, *, limit: int = 20) -> list: ...
    async def progress_for(self, anime_id) -> list: ...


@dataclass(frozen=True, slots=True)
class Identified:
    anime: Anime
    #: The episode asked for, or None when only the show was named.
    episode: float | None = None


@dataclass(frozen=True, slots=True)
class Place:
    """The show to open, and where in it."""

    anime: Anime
    up_next: NextUp
    #: Seasons already watched to the end on the way here, oldest first.
    finished: tuple[Anime, ...] = field(default=())


async def identify(
    request: Request, search: SearchService, library: _Library
) -> Identified | None:
    """The show ``request`` names, or None if nothing matches."""
    # Naming season 1 is how you ask for the first entry while in a later one.
    if request.season != 1:
        going = [i.anime for i in await library.continue_watching(limit=500)]
        if request.maybe_title and (show := _in_progress(going, request.maybe_title)):
            return Identified(show)
        if show := _in_progress(going, request.query):
            return Identified(show, request.episode)

    if request.maybe_title is None:
        best = await search.best_match(request.query)
        return Identified(best, request.episode) if best else None

    # "mob psycho 100" or "one piece 1100"? Ask about both readings at once.
    whole, without = await asyncio.gather(
        search.best_match(request.maybe_title), search.search(request.query)
    )
    if whole is not None and _named(whole, request.maybe_title):
        return Identified(whole)
    shows = [r.anime for r in without]
    # "hunter x hunter 1999": a year that one of the matches came out in.
    for show in shows:
        if show.year is not None and show.year == request.episode:
            return Identified(show)
    if shows:
        return Identified(shows[0], request.episode)
    return Identified(whole) if whole else None


def among(shows: list[Anime], query: str) -> Anime | None:
    """The one of ``shows`` that ``query`` names. For commands that act on
    something you already have, where the rest of the catalogue is no answer."""
    wanted = _norm(query)
    if not wanted:
        return None
    return _in_progress(shows, query) or next(
        (a for a in shows if any(wanted in _norm(t) for t in _official(a))), None
    )


async def find_place(anime: Anime, library: _Library, metadata) -> Place:
    """Where you are in ``anime``, moving on to the next season when this one is
    finished. Saying a show's name after its finale means "what comes next"."""
    finished: list[Anime] = []
    while True:
        progress = await library.progress_for(anime.id)
        state = next_up(anime, progress)
        if state.state is State.WAITING:
            # About to say no, possibly on the word of a schedule saved weeks
            # ago. Check with AniList first; its answer also has exact dates.
            with contextlib.suppress(AnimeShError):
                anime = await metadata.get(anime.id)
                state = next_up(anime, progress)
        if state.state is not State.FINISHED or len(finished) >= _MAX_SEASONS:
            break
        try:
            sequel = await metadata.sequel(anime.id)
        except AnimeShError:
            sequel = None  # offline: "finished" is still true and still useful
        if sequel is None or any(sequel.id == s.id for s in (anime, *finished)):
            break
        finished.append(anime)
        anime = sequel
    return Place(anime, state, tuple(finished))


def _official(anime: Anime) -> list[str]:
    return [t for t in (anime.title.english, anime.title.romaji) if t]


def _named(anime: Anime, words: str) -> bool:
    """Whether one of the show's own titles starts with ``words``, whole."""
    wanted = _norm(words)
    return any(f"{_norm(t)} ".startswith(f"{wanted} ") for t in _official(anime))


def _in_progress(going: list[Anime], query: str) -> Anime | None:
    """The show from ``going`` (most recent first) that ``query`` names."""
    wanted = _norm(query)
    if not wanted:
        return None
    return next(
        (a for a in going if any(wanted in _short_names(t) for t in _official(a))), None
    )


def _short_names(title: str) -> set[str]:
    """What people call this title: all of it, without its season, and without
    its subtitle.

    Strict on purpose. "monster" also begins "Monster Musume", and being half
    way through that must not swallow a request for Monster. Anything this does
    not cover goes to AniList, whose ranking handles it.
    """
    names = {_norm(title), _norm(_SUBTITLE.sub("", title))}
    bare = title
    while (shorter := _LATER_SEASON.sub("", bare)) != bare:
        bare = shorter
        names.add(_norm(bare))
        names.add(_norm(_SUBTITLE.sub("", bare)))
    return names - {""}
