"""SQLite-backed :class:`~anime_sh.domain.ports.Library` — the sacred store.

Also caches AniList metadata (the ``anime`` table) for anything the user
touches, so continue-watching / history / favorites render titles and cover art
even when the network and every provider are down.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timezone

from ...domain.models import (
    Anime,
    AnimeId,
    FavoriteItem,
    Format,
    HistoryItem,
    ResumeItem,
    Season,
    Status,
    Title,
    Undone,
    WatchProgress,
)
from .database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _enum(cls, value, default):
    if value is None:
        return default
    try:
        return cls(value)
    except ValueError:
        return default


def _anime_from_row(row) -> Anime | None:
    """Build an Anime from a joined ``anime`` row, or None if not cached.

    A LEFT JOIN miss yields a row whose aliased ``a_anilist_id`` is NULL.
    """
    if row is None or row["a_anilist_id"] is None:
        return None
    status = _enum(Status, row["status"], Status.UNKNOWN)
    # A schedule only means anything while the show is airing. The write path
    # deliberately never clears these columns (see save_anime), so a show that
    # has since finished still carries the last "next episode" it ever had --
    # and readers believed it: `has_aired` called an episode out months ago
    # unreleased, and auto-next stopped at the stale boundary instead of the
    # real end. Trusting it only for a RELEASING show retires it everywhere at
    # once, without the write path having to tell "no schedule" apart from
    # "this caller didn't know".
    airing = status is Status.RELEASING
    return Anime(
        id=AnimeId(anilist=row["a_anilist_id"], mal=row["mal_id"]),
        title=Title(
            romaji=row["title_romaji"],
            english=row["title_english"],
            native=row["title_native"],
        ),
        format=_enum(Format, row["format"], Format.UNKNOWN),
        status=status,
        episode_count=row["episodes"],
        season=_enum(Season, row["season"], None) if row["season"] else None,
        year=row["year"],
        genres=tuple(json.loads(row["genres_json"]) if row["genres_json"] else ()),
        cover_url=row["cover_url"],
        synopsis=row["synopsis"],
        # Cached airing schedule: lets a row painted straight from the DB say
        # "caught up · Ep 5 in 6d" instead of wrongly offering an episode that
        # hasn't aired. Older databases predate these columns, hence the guard.
        next_airing_episode=_col(row, "next_airing_episode") if airing else None,
        next_airing_at=_dt(_col(row, "next_airing_at")) if airing else None,
    )


def _col(row, name):
    """A column that may not exist on databases from before its migration."""
    try:
        return row[name]
    except (IndexError, KeyError):
        return None


def _dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _placeholder(anilist_id: int) -> Anime:
    return Anime(id=AnimeId(anilist=anilist_id), title=Title(romaji=f"anilist:{anilist_id}"))


# Columns aliased so joins never collide with the driving table's anilist_id.
_ANIME_COLS = (
    "a.anilist_id AS a_anilist_id, a.mal_id, a.title_romaji, a.title_english, "
    "a.title_native, a.format, a.status, a.episodes, a.season, a.year, "
    "a.cover_url, a.synopsis, a.genres_json, "
    "a.next_airing_episode, a.next_airing_at"
)


_SAVE_PROGRESS = (
    "INSERT INTO progress "
    "(anilist_id, episode, position_s, duration_s, completed, updated_at) "
    "VALUES (?, ?, ?, ?, ?, ?) "
    "ON CONFLICT(anilist_id, episode) DO UPDATE SET "
    "position_s=excluded.position_s, duration_s=excluded.duration_s, "
    "completed=excluded.completed, "
    # Never move recency backward: an AniList pull carries the entry's
    # (often older) updatedAt, which must not sink a show you just watched
    # here to the bottom of Continue Watching. ISO-8601 UTC strings sort
    # chronologically, so MAX picks the more recent touch.
    "updated_at=MAX(progress.updated_at, excluded.updated_at)"
)

#: How many changes back `undo` can go.
_UNDO_DEPTH = 100

#: What makes a library yours, and how each table takes rows from another copy
#: of it: never deleting, never replacing something newer. Downloads are left
#: out, being paths on one machine.
_PORTABLE: dict[str, tuple[str, str]] = {
    "anime": ("OR IGNORE", ""),
    "favorites": ("OR IGNORE", ""),
    "progress": ("", (
        " ON CONFLICT(anilist_id, episode) DO UPDATE SET position_s=excluded.position_s, "
        "duration_s=excluded.duration_s, completed=excluded.completed, "
        "updated_at=excluded.updated_at WHERE excluded.updated_at > progress.updated_at"
    )),
    # No key to conflict on, so the same viewing is recognised by its time.
    "history": ("", (
        " WHERE NOT EXISTS (SELECT 1 FROM history h WHERE h.anilist_id=:anilist_id "
        "AND h.episode=:episode AND h.watched_at=:watched_at)"
    )),
}


def _progress_params(p: WatchProgress) -> tuple:
    return (p.anime_id.anilist, p.episode, p.position_s, p.duration_s,
            int(p.completed), p.updated_at.isoformat())


async def _rows(conn, table: str, anilist_id: int | None = None) -> list[dict]:
    """Rows as plain dicts, without the row number history keeps for itself."""
    where, args = (" WHERE anilist_id=?", (anilist_id,)) if anilist_id else ("", ())
    cur = await conn.execute(f"SELECT * FROM {table}{where}", args)
    return [{k: row[k] for k in row.keys() if k != "id"} for row in await cur.fetchall()]


async def _insert(
    conn, table: str, rows: Iterable[dict], verb: str = "", tail: str = ""
) -> int:
    """Insert dict rows, ignoring any column this version does not have. Returns
    how many were added or changed. ``table`` and the SQL parts are ours."""
    cur = await conn.execute(f"PRAGMA table_info({table})")
    known = [c["name"] for c in await cur.fetchall() if c["name"] != "id"]
    count = 0
    for row in rows:
        cols = [c for c in known if c in row]
        cur = await conn.execute(
            f"INSERT {verb} INTO {table} ({', '.join(cols)}) "
            # SELECT rather than VALUES, so that a tail may have a WHERE. SQLite
            # needs one before ON CONFLICT anyway, to tell it from a join.
            f"SELECT {', '.join(':' + c for c in cols)}"
            + (tail if tail.startswith(" WHERE") else f" WHERE true{tail}"),
            {c: row[c] for c in cols},
        )
        count += max(cur.rowcount, 0)
    return count


class SqliteLibrary:
    def __init__(self, db: Database) -> None:
        self._db = db

    # -- progress ----------------------------------------------------------- #
    async def get_progress(
        self, anime_id: AnimeId, episode: float
    ) -> WatchProgress | None:
        if anime_id.anilist is None:
            return None
        conn = await self._db.connect()
        cur = await conn.execute(
            "SELECT position_s, duration_s, completed, updated_at "
            "FROM progress WHERE anilist_id=? AND episode=?",
            (anime_id.anilist, episode),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        return WatchProgress(
            anime_id=anime_id,
            episode=episode,
            position_s=row["position_s"],
            duration_s=row["duration_s"],
            completed=bool(row["completed"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    async def save_progress(self, progress: WatchProgress) -> None:
        if progress.anime_id.anilist is None:
            return
        async with self._db.transaction() as conn:
            await conn.execute(_SAVE_PROGRESS, _progress_params(progress))

    async def edit(
        self, anime_id: AnimeId, label: str, *,
        save: Sequence[WatchProgress] = (), clear: bool = False,
        favorite: bool | None = None, tracker_progress: int | None = None,
    ) -> int:
        aid = anime_id.anilist
        if aid is None:
            return 0
        async with self._db.transaction() as conn:
            progress = await _rows(conn, "progress", aid)
            before = {"progress": progress, "favorites": await _rows(conn, "favorites", aid)}
            if clear:
                await conn.execute("DELETE FROM progress WHERE anilist_id=?", (aid,))
            await conn.executemany(_SAVE_PROGRESS, [_progress_params(p) for p in save])
            if favorite:
                await conn.execute(
                    "INSERT OR IGNORE INTO favorites (anilist_id, added_at) VALUES (?, ?)",
                    (aid, _now()),
                )
            elif favorite is False:
                await conn.execute("DELETE FROM favorites WHERE anilist_id=?", (aid,))
            await conn.execute(
                "INSERT INTO undo (anilist_id, label, made_at, before_json, tracker_progress) "
                "VALUES (?, ?, ?, ?, ?)",
                (aid, label, _now(), json.dumps(before), tracker_progress),
            )
            await conn.execute(
                "DELETE FROM undo WHERE id <= (SELECT MAX(id) FROM undo) - ?", (_UNDO_DEPTH,)
            )
        return len(progress) if clear else len(save)

    async def undo(self) -> Undone | None:
        async with self._db.transaction() as conn:
            cur = await conn.execute("SELECT * FROM undo ORDER BY id DESC LIMIT 1")
            last = await cur.fetchone()
            if last is None:
                return None
            aid = last["anilist_id"]
            # Only what the change left behind. An episode watched since then is
            # newer than the change, and undoing a mark must not lose it.
            await conn.execute(
                "DELETE FROM progress WHERE anilist_id=? AND updated_at <= ?",
                (aid, last["made_at"]),
            )
            await conn.execute("DELETE FROM favorites WHERE anilist_id=?", (aid,))
            for table, rows in json.loads(last["before_json"]).items():
                await _insert(conn, table, rows, "OR IGNORE")
            await conn.execute("DELETE FROM undo WHERE id=?", (last["id"],))
        return Undone(last["label"], AnimeId(anilist=aid), last["tracker_progress"])

    async def dump(self) -> dict[str, list[dict]]:
        conn = await self._db.connect()
        return {table: await _rows(conn, table) for table in _PORTABLE}

    async def merge(self, tables: Mapping[str, list[dict]]) -> dict[str, int]:
        async with self._db.transaction() as conn:
            return {table: await _insert(conn, table, tables.get(table, []), *how)
                    for table, how in _PORTABLE.items()}

    async def all_progress(self, anime_id: AnimeId) -> list[WatchProgress]:
        if anime_id.anilist is None:
            return []
        conn = await self._db.connect()
        cur = await conn.execute(
            "SELECT episode, position_s, duration_s, completed, updated_at "
            "FROM progress WHERE anilist_id=? ORDER BY episode",
            (anime_id.anilist,),
        )
        rows = await cur.fetchall()
        return [
            WatchProgress(
                anime_id=anime_id,
                episode=row["episode"],
                position_s=row["position_s"],
                duration_s=row["duration_s"],
                completed=bool(row["completed"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
            for row in rows
        ]

    async def all_progress_rows(self) -> list[WatchProgress]:
        conn = await self._db.connect()
        cur = await conn.execute(
            "SELECT anilist_id, episode, position_s, duration_s, completed, "
            "updated_at FROM progress ORDER BY anilist_id, episode"
        )
        rows = await cur.fetchall()
        return [
            WatchProgress(
                anime_id=AnimeId(anilist=row["anilist_id"]),
                episode=row["episode"],
                position_s=row["position_s"],
                duration_s=row["duration_s"],
                completed=bool(row["completed"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
            for row in rows
        ]

    async def continue_watching(self, *, limit: int = 20) -> list[ResumeItem]:
        conn = await self._db.connect()
        cur = await conn.execute(
            f"SELECT p.anilist_id, p.episode, p.position_s, p.duration_s, "
            f"p.completed, p.updated_at, {_ANIME_COLS} "
            "FROM progress p "
            # One card per show, keyed to the FURTHEST episode you've reached
            # (started or finished). Keeping finished episodes here is what lets
            # a show stay in Continue Watching after you finish its latest
            # episode and are waiting on the next — not only while an episode is
            # half-watched. The caller decides "resume", "up next", or "caught up".
            "JOIN (SELECT anilist_id, MAX(episode) AS furthest FROM progress "
            "      WHERE position_s > 0 OR completed = 1 GROUP BY anilist_id) f "
            "  ON f.anilist_id = p.anilist_id AND f.furthest = p.episode "
            # Recency for ordering. Progress timestamps get rewritten by the
            # AniList pull (with the entry's updatedAt), so they can't rank "what
            # I watched here". The history table records every local play and the
            # sync never touches it, so a show you played here ranks by when you
            # played it — a background sync can't demote it. Shows only ever
            # synced from AniList (no local history) fall back to progress recency.
            "JOIN (SELECT anilist_id, MAX(updated_at) AS recent FROM progress "
            "      WHERE position_s > 0 OR completed = 1 GROUP BY anilist_id) r "
            "  ON r.anilist_id = p.anilist_id "
            "LEFT JOIN (SELECT anilist_id, MAX(watched_at) AS played FROM history "
            "           GROUP BY anilist_id) h ON h.anilist_id = p.anilist_id "
            "LEFT JOIN anime a ON a.anilist_id = p.anilist_id "
            # position_s>0 OR completed keeps this to episodes actually watched or
            # marked here — an AniList import (progress but no local position)
            # belongs on the My List screen, not cluttering Continue Watching.
            "WHERE (p.position_s > 0 OR p.completed = 1) "
            # Drop shows you've finished outright: the last episode of a series
            # that has itself finished airing. Anything still airing, or not yet
            # watched to the end, stays.
            "  AND NOT (p.completed = 1 AND a.status = 'FINISHED' "
            "           AND a.episodes IS NOT NULL AND p.episode >= a.episodes) "
            # Locally-played shows first (most recent play on top), then the
            # AniList-only ones by their progress recency.
            "ORDER BY (h.played IS NULL), h.played DESC, r.recent DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
        items: list[ResumeItem] = []
        for row in rows:
            anime = _anime_from_row(row) or _placeholder(row["anilist_id"])
            items.append(
                ResumeItem(
                    anime=anime,
                    progress=WatchProgress(
                        anime_id=anime.id,
                        episode=row["episode"],
                        position_s=row["position_s"],
                        duration_s=row["duration_s"],
                        completed=bool(row["completed"]),
                        updated_at=datetime.fromisoformat(row["updated_at"]),
                    ),
                )
            )
        return items

    # -- metadata cache ----------------------------------------------------- #
    async def find_anime_by_title(self, query: str, *, limit: int = 10):
        """Locally saved shows whose title contains ``query``, best first.

        Deliberately a plain substring match rather than the fuzzy ranking the
        online search uses: this runs when AniList is unreachable, over the few
        hundred shows you have actually touched, and a wrong-but-confident match
        offline is worse than no match. Ordered shortest title first, so
        "Bocchi the Rock!" beats "Bocchi the Rock! Recap" for the same query.
        """
        needle = (query or "").strip().lower()
        if not needle:
            return []
        conn = await self._db.connect()
        like = f"%{needle}%"
        cur = await conn.execute(
            f"SELECT {_ANIME_COLS} FROM anime a "
            "WHERE lower(a.title_romaji) LIKE ? OR lower(a.title_english) LIKE ? "
            "   OR lower(a.title_native) LIKE ? "
            "ORDER BY length(COALESCE(a.title_english, a.title_romaji, '')) ASC "
            "LIMIT ?",
            (like, like, like, limit),
        )
        rows = await cur.fetchall()
        found = [_anime_from_row(row) for row in rows]
        return [a for a in found if a is not None]

    async def save_anime(self, anime: Anime) -> None:
        if anime.id.anilist is None:
            return
        async with self._db.transaction() as conn:
            await conn.execute(
                "INSERT INTO anime (anilist_id, mal_id, title_romaji, title_english, "
                "title_native, format, status, episodes, season, year, cover_url, "
                "synopsis, genres_json, fetched_at, next_airing_episode, next_airing_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(anilist_id) DO UPDATE SET "
                "mal_id=excluded.mal_id, title_romaji=excluded.title_romaji, "
                "title_english=excluded.title_english, title_native=excluded.title_native, "
                "format=excluded.format, episodes=excluded.episodes, "
                # Same reasoning as the schedule below, and now load-bearing for it:
                # reading a cached schedule is gated on this column saying the show
                # airs, so a caller that does not know the status must not be able to
                # answer "UNKNOWN" over a real one. UNKNOWN is the enum's absent
                # value, not a status AniList ever reports.
                "status=COALESCE(NULLIF(excluded.status, 'UNKNOWN'), anime.status), "
                "season=excluded.season, year=excluded.year, cover_url=excluded.cover_url, "
                "synopsis=excluded.synopsis, genres_json=excluded.genres_json, "
                "fetched_at=excluded.fetched_at, "
                # Only overwrite the cached schedule when the incoming row actually
                # carries one: a bare Anime (e.g. saved on playback) must not wipe the
                # airing times a metadata fetch put there.
                "next_airing_episode=COALESCE(excluded.next_airing_episode, "
                "                             anime.next_airing_episode), "
                "next_airing_at=COALESCE(excluded.next_airing_at, anime.next_airing_at)",
                (
                    anime.id.anilist, anime.id.mal,
                    anime.title.romaji, anime.title.english, anime.title.native,
                    anime.format.value, anime.status.value, anime.episode_count,
                    anime.season.value if anime.season else None, anime.year,
                    anime.cover_url, anime.synopsis,
                    json.dumps(list(anime.genres)), _now(),
                    anime.next_airing_episode,
                    anime.next_airing_at.isoformat() if anime.next_airing_at else None,
                ),
            )

    async def get_anime(self, anime_id: AnimeId) -> Anime | None:
        if anime_id.anilist is None:
            return None
        conn = await self._db.connect()
        cur = await conn.execute(
            f"SELECT {_ANIME_COLS} FROM anime a WHERE a.anilist_id=?",
            (anime_id.anilist,),
        )
        return _anime_from_row(await cur.fetchone())

    # -- history ------------------------------------------------------------ #
    async def add_history(
        self, anime_id: AnimeId, episode: float, *, provider: str | None,
        seconds_watched: int,
    ) -> None:
        if anime_id.anilist is None:
            return
        async with self._db.transaction() as conn:
            await conn.execute(
                "INSERT INTO history (anilist_id, episode, watched_at, provider, "
                "seconds_watched) VALUES (?, ?, ?, ?, ?)",
                (anime_id.anilist, episode, _now(), provider, seconds_watched),
            )

    async def list_history(self, *, limit: int = 50) -> list[HistoryItem]:
        conn = await self._db.connect()
        cur = await conn.execute(
            f"SELECT h.anilist_id, h.episode, h.watched_at, h.provider, "
            f"h.seconds_watched, {_ANIME_COLS} "
            "FROM history h LEFT JOIN anime a ON a.anilist_id = h.anilist_id "
            # Tiebreak on id: Windows' clock granularity can stamp rapid inserts
            # with identical timestamps, so watched_at alone isn't deterministic.
            "ORDER BY h.watched_at DESC, h.id DESC LIMIT ?",
            (limit,),
        )
        rows = await cur.fetchall()
        return [
            HistoryItem(
                anime=_anime_from_row(row) or _placeholder(row["anilist_id"]),
                episode=row["episode"],
                watched_at=datetime.fromisoformat(row["watched_at"]),
                provider=row["provider"],
                seconds_watched=row["seconds_watched"],
            )
            for row in rows
        ]

    # -- favorites ---------------------------------------------------------- #
    async def is_favorite(self, anime_id: AnimeId) -> bool:
        if anime_id.anilist is None:
            return False
        conn = await self._db.connect()
        cur = await conn.execute(
            "SELECT 1 FROM favorites WHERE anilist_id=?", (anime_id.anilist,)
        )
        return await cur.fetchone() is not None

    async def list_favorites(self) -> list[FavoriteItem]:
        conn = await self._db.connect()
        cur = await conn.execute(
            f"SELECT f.anilist_id, f.added_at, f.note, {_ANIME_COLS} "
            "FROM favorites f LEFT JOIN anime a ON a.anilist_id = f.anilist_id "
            "ORDER BY f.added_at DESC"
        )
        rows = await cur.fetchall()
        return [
            FavoriteItem(
                anime=_anime_from_row(row) or _placeholder(row["anilist_id"]),
                added_at=datetime.fromisoformat(row["added_at"]),
                note=row["note"],
            )
            for row in rows
        ]
