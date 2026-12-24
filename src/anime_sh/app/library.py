"""LibraryService — the user's local shelf: resume, history, favorites.

Thin orchestration over the :class:`Library` port. Adding a favorite also caches
the show's metadata so the favorites list renders offline; the identity spine
(AniList id) is what everything keys on.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timezone

from ..domain.errors import AnimeShError
from ..domain.models import (
    Anime,
    AnimeId,
    FavoriteItem,
    HistoryItem,
    ResumeItem,
    WatchProgress,
    WatchStats,
)
from ..domain.ports import Library, Tracker


_FILE_FORMAT = "anime-sh library"
_FILE_VERSION = 1

#: The tables in a library file, and the column that dates each row.
_TABLES = {"anime": None, "progress": "updated_at",
           "favorites": "added_at", "history": "watched_at"}


def _checked(data: object) -> dict[str, list[dict]]:
    """The tables of a library file, or an error naming what is wrong with it.

    Checked in full before anything is written. A date that does not parse would
    otherwise go in without complaint and then break every later look at it.
    """
    if not isinstance(data, dict) or data.get("format") != _FILE_FORMAT:
        raise AnimeShError("that is not a library exported by anime-sh")
    if data.get("version") != _FILE_VERSION:
        raise AnimeShError("that library was exported by a newer anime-sh; upgrade first")
    tables: dict[str, list[dict]] = {}
    for table, dated in _TABLES.items():
        tables[table] = []
        for number, row in enumerate(data.get(table) or [], 1):
            try:
                int(row["anilist_id"])
                if table in ("progress", "history"):
                    float(row["episode"])
                if dated and datetime.fromisoformat(row[dated]).tzinfo is None:
                    raise ValueError(f"{dated} has no time zone")
                if any(isinstance(v, (dict, list)) for v in row.values()):
                    raise ValueError("nested value")
            except (KeyError, TypeError, ValueError, AttributeError) as e:
                raise AnimeShError(
                    f"row {number} of {table!r} is damaged ({e}); nothing was imported"
                ) from e
            tables[table].append(row)
    return tables


class LibraryService:
    def __init__(self, library: Library) -> None:
        self._library = library
        # One change at a time, in the order they were asked for. Each looks
        # before it writes, so an undo pressed right after a mark did not find
        # that mark yet, and took back the one before it.
        self._changing = asyncio.Lock()

    async def continue_watching(self, *, limit: int = 20) -> list[ResumeItem]:
        return await self._library.continue_watching(limit=limit)

    async def progress_for(self, anime_id: AnimeId) -> list[WatchProgress]:
        """Every episode's watch progress for one show — feeds the detail
        screen's watched/in-progress marks."""
        return await self._library.all_progress(anime_id)

    async def unmark(self, anime: Anime) -> int:
        """Clear all local watch progress for a show. Returns rows removed."""
        async with self._changing:
            if not await self._library.all_progress(anime.id):
                return 0
            return await self._library.edit(
                anime.id, f"clear progress in {anime.title.preferred}", clear=True
            )

    async def undo(self, tracker: Tracker | None = None) -> tuple[str, str] | None:
        """Take back the latest mark, unmark or favorite, on the tracker too if
        that is where it went. Returns what was undone and a remark about the
        tracker ("" when there is nothing to say), or None if there was nothing."""
        async with self._changing:
            undone = await self._library.undo()
        if undone is None:
            return None
        if tracker is None or undone.tracker_progress is None:
            return undone.label, ""
        name = "AniList" if tracker.name == "anilist" else tracker.name
        if undone.tracker_progress == 0:
            return undone.label, (f"{name} did not have this show before and does now; "
                                  "remove it there if you don't want it.")
        anime = await self._library.get_anime(undone.anime_id)
        try:
            await tracker.push(
                WatchProgress(undone.anime_id, float(undone.tracker_progress), 1, 1,
                              datetime.now(timezone.utc), completed=True),
                total=anime.episode_count if anime else None, lower=True,
            )
        except Exception as e:
            return undone.label, f"{name} could not be reached and still has it ({e})."
        return undone.label, f"{name} is back at episode {undone.tracker_progress}."

    async def export(self) -> dict:
        """The whole library as plain data, for a file."""
        return {
            "format": _FILE_FORMAT, "version": _FILE_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            **await self._library.dump(),
        }

    async def import_(self, data: object) -> dict[str, int]:
        """Add an exported library to this one. Returns what was new, by table."""
        return await self._library.merge(_checked(data))

    #: Ceiling for a catch-up on a show whose episode count we do not know —
    #: an ongoing or unannounced season. The longest thing anyone will plausibly
    #: mark is a shounen in the low thousands (One Piece is ~1140), and marking
    #: that costs about four seconds. Anything above this is a typo, and taking
    #: a typo literally is what made `-e 99999` sit there for six minutes.
    MAX_CATCH_UP = 2000

    #: How far past a *known* episode count a single mark may still be real.
    #: AniList's count lags an airing season and specials get numbered past the
    #: finale, so an exact ceiling would refuse legitimate marks; this catches
    #: the typo without arguing about the edge cases.
    SINGLE_MARK_HEADROOM = 100

    def _check_mark_bounds(self, anime: Anime, up_to: float, *, single: bool) -> None:
        """Refuse a mark that cannot mean what it says.

        Episode 0 is real — some shows number a prologue that way — so a single
        mark may be 0. A *catch-up* to 0 or less cannot be: it names an empty
        range, which silently marked nothing while reporting success.
        """
        floor = 0.0 if single else 1.0
        if up_to < floor:
            raise AnimeShError(
                f"episode must be {floor:g} or higher (got {up_to:g})"
            )
        total = anime.episode_count
        if single:
            # A single mark used to skip every ceiling, which made
            # `mark "Frieren" -e 99999 --single` legal on a 28-episode show. That
            # is not merely an odd local row: `sync push` sends the *furthest*
            # episode per show, so the next push would set the tracker to 99999
            # — the same shape of damage this project has already done once.
            #
            # The ceiling is generous rather than exact, because a single mark
            # legitimately can exceed a known total: AniList's count lags an
            # airing season, and specials are sometimes numbered past the
            # finale. Orders of magnitude beyond it is a typo.
            ceiling = (
                total + self.SINGLE_MARK_HEADROOM
                if total is not None
                else self.MAX_CATCH_UP
            )
            if up_to > ceiling:
                where = (
                    f"{anime.title.preferred} has {total} episodes"
                    if total is not None
                    else f"the limit is {self.MAX_CATCH_UP} when the count is unknown"
                )
                raise AnimeShError(
                    f"refusing to mark episode {up_to:g}: {where}. "
                    "A tracker push sends your furthest episode, so a typo here "
                    "would follow you to AniList."
                )
            return
        if total is not None and up_to > total:
            raise AnimeShError(
                f"{anime.title.preferred} has {total} episodes "
                f"(asked to mark up to {up_to:g})"
            )
        if total is None and up_to > self.MAX_CATCH_UP:
            raise AnimeShError(
                f"refusing to mark {up_to:g} episodes at once; "
                f"the limit is {self.MAX_CATCH_UP} when the episode count is "
                f"unknown"
            )

    async def mark_watched(
        self, anime: Anime, up_to: float, *, single: bool = False,
        tracker_progress: int | None = None,
    ) -> list[float]:
        """Mark episodes complete without playing. By default every episode
        1..``up_to`` (catch-up); ``single`` marks only ``up_to``. Caches the
        show's metadata so it renders offline.

        Returns the episodes this changed, so none if you had watched them all.
        A caller that called that "marked, `u` undoes it" sent `u` to whatever
        you had done before it.

        Bounds are checked here rather than in the CLI so that every caller
        gets them.
        """
        self._check_mark_bounds(anime, up_to, single=single)
        numbers = [up_to] if single else [float(n) for n in range(1, int(up_to) + 1)]
        now = datetime.now(timezone.utc)
        async with self._changing:
            await self._library.save_anime(anime)
            # An episode you really watched keeps the day you watched it.
            progress = await self._library.all_progress(anime.id)
            done = {p.episode for p in progress if p.completed}
            new = [n for n in numbers if n not in done]
            if new or tracker_progress is not None:
                first, last = (new or numbers)[0], (new or numbers)[-1]
                which = f"{last:g}" if first == last else f"{first:g}–{last:g}"
                await self._library.edit(
                    anime.id, f"mark {anime.title.preferred} {which}",
                    save=[WatchProgress(anime_id=anime.id, episode=n, position_s=1,
                                        duration_s=1, updated_at=now, completed=True)
                          for n in new],
                    tracker_progress=tracker_progress,
                )
        return new

    async def history(self, *, limit: int = 50) -> list[HistoryItem]:
        return await self._library.list_history(limit=limit)

    async def wrapped(self, *, year: int | None = None):
        """The year in review. Pure computation lives in the domain; this only
        fetches the rows it needs."""
        from ..domain.wrapped import summarise

        history = await self._library.list_history(limit=1_000_000)
        # Progress too, for the "marked watched" total. `stats` counts those and
        # `wrapped` counted only playback, so the same library reported two very
        # different episode counts with no hint why.
        progress = await self._library.all_progress_rows()
        return summarise(history, year=year, progress=progress)

    async def stats(self) -> WatchStats:
        """Summarize watch history: episodes, hours, top providers and genres.

        Time and provider/genre breakdowns come from history (weighted by how
        much you actually watched); episode/show counts come from progress."""
        history = await self._library.list_history(limit=1_000_000)
        progress = await self._library.all_progress_rows()
        providers: Counter[str] = Counter()
        genres: Counter[str] = Counter()
        total_seconds = 0
        for h in history:
            total_seconds += max(h.seconds_watched, 0)
            if h.provider:
                providers[h.provider] += 1
            for g in h.anime.genres:
                genres[g] += 1
        return WatchStats(
            episodes_completed=sum(1 for p in progress if p.completed),
            # Distinct (show, episode), not the row count: watching one episode
            # twice is two sessions and one episode, and `wrapped` reports the
            # same pair of numbers from the same rows.
            episodes_here=len({(h.anime.id.anilist, h.episode) for h in history}),
            shows=len({p.anime_id.anilist for p in progress if p.anime_id.anilist}),
            shows_completed=len(
                {p.anime_id.anilist for p in progress
                 if p.completed and p.anime_id.anilist}
            ),
            sessions=len(history),
            total_seconds=total_seconds,
            top_providers=tuple(providers.most_common(5)),
            top_genres=tuple(genres.most_common(8)),
        )

    async def favorites(self) -> list[FavoriteItem]:
        return await self._library.list_favorites()

    async def set_favorite(self, anime: Anime, favorite: bool) -> None:
        async with self._changing:
            if favorite != await self._library.is_favorite(anime.id):
                await self._save_favorite(anime, favorite)

    async def toggle_favorite(self, anime: Anime) -> bool:
        """Add it, or remove it if it is there. Returns whether it is one now."""
        async with self._changing:
            wanted = not await self._library.is_favorite(anime.id)
            await self._save_favorite(anime, wanted)
        return wanted

    async def _save_favorite(self, anime: Anime, favorite: bool) -> None:
        await self._library.save_anime(anime)
        verb = "favorite" if favorite else "unfavorite"
        await self._library.edit(
            anime.id, f"{verb} {anime.title.preferred}", favorite=favorite
        )

    async def is_favorite(self, anime_id: AnimeId) -> bool:
        return await self._library.is_favorite(anime_id)
