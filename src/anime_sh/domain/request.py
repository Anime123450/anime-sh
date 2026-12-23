"""What a person typed after ``anime``: a show, and perhaps where in it.

``anime one piece 1100`` is how anybody would say it, so that is the interface:
no quotes and no ``-e``. The price is that a number at the end is ambiguous.
"one piece 1100" names an episode, "mob psycho 100" names a show, and nothing in
the words themselves tells them apart. This module only reads what was written
and reports the doubt; :mod:`anime_sh.app.identify` settles it against real
titles.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

_NUMBER = r"(\d{1,4}(?:\.\d+)?)"
_SEASON_EPISODE = re.compile(rf"\s+s(\d{{1,2}})\s*e(?:p|pisode)?\.?\s*{_NUMBER}$", re.I)
_EPISODE = re.compile(rf"\s+(?:episode|ep|e|#)\.?\s*{_NUMBER}$", re.I)
_SEASON = re.compile(r"\s+(?:season\s*|s)0*(\d{1,2})$", re.I)
_BARE_NUMBER = re.compile(rf"\s+{_NUMBER}$")
_RANGE = re.compile(r"\s+(\d+(?:-\d+)?(?:,\d+(?:-\d+)?)+|\d+-\d+)$")

#: A number after one of these counts something other than episodes, so
#: "attack on titan final season part 2" is a title from end to end.
_COUNTS_SOMETHING_ELSE = re.compile(r"\b(?:part|cour|movie|film|vol|volume)\.?$", re.I)


@dataclass(frozen=True, slots=True)
class Request:
    """A show, and optionally the season and episode wanted."""

    title: str
    episode: float | None = None
    season: int | None = None
    #: The words with the last number left on, when that number may belong to
    #: the title. ``None`` once the reading is certain ("e5", "s2 5").
    maybe_title: str | None = None

    @property
    def query(self) -> str:
        """What to look up. Season 1 is almost never marked in a title, so
        naming it means the plain one."""
        if self.season is None or self.season <= 1:
            return self.title
        return f"{self.title} season {self.season}"


def parse_request(words: str | Iterable[str], episode: float | None = None) -> Request:
    """Read ``one piece 1100``, ``frieren e5``, ``attack on titan s2e5``…

    ``episode`` is one given separately, by ``-e``. Then every number in the
    words belongs to the title, and "mob psycho 100" needs no second look.
    """
    text = _text(words)
    if episode is not None:
        title, season = _split_season(text)
        return Request(title, episode, season)

    if m := _SEASON_EPISODE.search(text):
        return Request(text[: m.start()], float(m[2]), int(m[1]))
    if m := _EPISODE.search(text):
        title, season = _split_season(text[: m.start()])
        return Request(title, float(m[1]), season)

    title, season = _split_season(text)
    if season is not None:
        return Request(title, season=season)

    m = _BARE_NUMBER.search(text)
    if m is None or _COUNTS_SOMETHING_ELSE.search(text[: m.start()]):
        return Request(text)
    title, season = _split_season(text[: m.start()])
    # "s2 5" already said which number is the season; the other is the episode.
    return Request(title, float(m[1]), season, None if season else text)


def split_range(words: str | Iterable[str]) -> tuple[str, str | None]:
    """Take a range or a list off the end: ``frieren 1-12``, ``frieren 1,3,5``."""
    text = _text(words)
    m = _RANGE.search(text)
    return (text[: m.start()], m[1]) if m else (text, None)


def _text(words: str | Iterable[str]) -> str:
    return " ".join((words if isinstance(words, str) else " ".join(words)).split())


def _split_season(text: str) -> tuple[str, int | None]:
    m = _SEASON.search(text)
    return (text[: m.start()], int(m[1])) if m else (text, None)
