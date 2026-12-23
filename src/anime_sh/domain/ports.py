"""Ports — the contracts every adapter implements.

These are structural (:class:`typing.Protocol`) so an adapter satisfies a port
just by having the right shape; it never needs to import from here at runtime.
All boundary methods are async because every real implementation does I/O.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import AsyncContextManager, AsyncIterator, Protocol, runtime_checkable

from .models import (
    AiringEvent,
    Anime,
    AnimeId,
    Audio,
    Episode,
    FavoriteItem,
    HistoryItem,
    PlayerInfo,
    ProviderHealth,
    ProviderRef,
    ResumeItem,
    Season,
    SkipTimes,
    SourceOption,
    Stream,
    StreamCandidate,
    Undone,
    WatchProgress,
)

# The interface version an adapter is built against. The registry refuses to
# load a plugin whose declared api_version does not match. Bump on breaks.
API_VERSION = 1


@runtime_checkable
class MetadataSource(Protocol):
    """Identity + catalog. AniList is the reference implementation."""

    name: str

    async def search(self, query: str, *, limit: int = 20) -> list[Anime]: ...

    async def get(self, id: AnimeId) -> Anime: ...

    async def trending(self, *, limit: int = 30) -> list[Anime]: ...

    async def popular(self, *, limit: int = 500) -> list[Anime]:
        """A broad popularity-ranked catalog snapshot, for building a local
        search index. Optional in practice: SearchService degrades to AniList's
        strict word search if a source doesn't provide it."""

    async def seasonal(self, season: Season, year: int) -> list[Anime]: ...

    async def airing_schedule(
        self, start: date, end: date
    ) -> list[AiringEvent]:
        """Episodes airing from the start of ``start`` to the start of ``end``.

        Both are *local* calendar dates, bounded at local midnight: callers get
        them from `date.today()` and show the results in local time, so a UTC
        boundary here slides the window by the user's UTC offset and drops real
        events off whichever edge the offset moves.
        """
        ...


@runtime_checkable
class ProviderCapabilities(Protocol):
    dub: bool
    downloads: bool
    subtitles: bool


class PlaylistFetcher(Protocol):
    """Downloads an HLS playlist's text, so playback can look inside a master
    before handing it to the player. Raises on any failure; callers treat a
    failure as "play the master as-is"."""

    async def text(self, url: str, headers: dict[str, str]) -> str: ...


@runtime_checkable
class Provider(Protocol):
    """A streaming source. Knows how to find episodes, not video URLs."""

    name: str
    priority: int
    api_version: int

    async def match(self, anime: Anime, audio: Audio) -> ProviderRef | None:
        """Map an identity to this provider's native id (the single best entry).
        Cached forever."""

    async def find_sources(self, anime: Anime, audio: Audio) -> list["SourceOption"]:
        """Every entry on this provider that fuzzily matches the show, best
        first — for the source picker. ``match`` is just the top of this list."""

    async def episodes(self, ref: ProviderRef, anime_id: AnimeId) -> list[Episode]:
        """List episodes for a matched show. ``anime_id`` is passed in because
        the provider knows only its own show key, not the identity spine; it
        stamps the supplied id onto each returned Episode."""

    async def candidates(self, episode: Episode) -> list[StreamCandidate]: ...


@runtime_checkable
class Resolver(Protocol):
    """Turns an embed candidate into playable streams. Knows hosts, not anime."""

    name: str
    api_version: int

    def handles(self, candidate: StreamCandidate) -> bool: ...

    async def resolve(self, candidate: StreamCandidate) -> list[Stream]: ...


@runtime_checkable
class PlaybackHandle(Protocol):
    """A live playback session. The seam that keeps resume / skip / presence
    ignorant of which player is running."""

    def events(self) -> AsyncIterator["PlaybackEvent"]: ...

    async def seek(self, seconds: int) -> None: ...

    async def stop(self) -> None: ...


@runtime_checkable
class Player(Protocol):
    name: str

    def available(self) -> bool: ...

    async def play(
        self, stream: Stream, *, title: str, start_s: int = 0
    ) -> PlaybackHandle: ...


@runtime_checkable
class SessionPlayer(Protocol):
    """A player that can keep one window open across a run of episodes.

    Inside ``async with player.hold():`` every ``play`` loads into the same
    window, like a playlist, and the window closes when the block ends.
    Outside it ``play`` behaves as on any ``Player``. A handle from a held
    window may report an event with reason ``"next"`` or ``"prev"`` (and
    ``eof`` False) when the user asks the player itself for another episode;
    playback goes on until the caller stops the handle.
    """

    def hold(self) -> AsyncContextManager[None]: ...

    async def show_message(self, text: str) -> None: ...


@runtime_checkable
class PlayerProvider(Protocol):
    """Builds the player for one playback session from the current settings.

    The composition root owns the concrete players; services and screens ask
    this port instead, so a backend chosen in Settings takes effect on the next
    play without anything above the infra layer importing mpv or VLC code.
    Implementations must not silently substitute another backend: when the
    chosen one is unavailable, ``create`` raises and ``status`` says why.
    """

    def status(self, name: str, *, path_override: str = "") -> PlayerInfo: ...

    def create(
        self, name: str, *, path_override: str = "", args: list[str] | None = None
    ) -> Player: ...


@runtime_checkable
class Tracker(Protocol):
    """AniList / MAL / local-only progress sync."""

    name: str

    async def push(
        self, progress: WatchProgress, *, total: int | None = None, lower: bool = False
    ) -> bool:
        """Push one show's progress, and return whether anything was written.
        ``total`` (the planned episode count, when known) lets the tracker mark
        an entry COMPLETED on its finale.

        Progress is the only thing a push owns, and it only moves forward unless
        ``lower`` says the user asked for less: the episode you just watched says nothing about how far you
        are overall, so rewatching an early episode must not report you as
        being back at it. A status the user chose — dropped, paused,
        rewatching — is theirs, and an implementation must leave it alone."""

    async def pull(self) -> list[WatchProgress]: ...


@runtime_checkable
class Library(Protocol):
    """Local, never-expiring user state: progress, history, favorites, plus a
    cache of the AniList metadata for anything the user has touched.

    This is the sacred store — distinct from the disposable cache. Clearing
    the cache must never be able to touch anything behind this port. Cached
    metadata lives here (not in cache.db) so history/favorites/continue-watching
    render offline.
    """

    # progress
    async def get_progress(
        self, anime_id: AnimeId, episode: float
    ) -> WatchProgress | None: ...

    async def save_progress(self, progress: WatchProgress) -> None: ...

    async def edit(
        self, anime_id: AnimeId, label: str, *,
        save: Sequence[WatchProgress] = (), clear: bool = False,
        favorite: bool | None = None, tracker_progress: int | None = None,
    ) -> int:
        """Change one show because the user asked to: save progress rows, clear
        them all, or set whether it is a favorite. Returns how many rows of
        progress were saved, or cleared.

        All of it happens or none of it, and what it replaced is remembered
        under ``label`` for :meth:`undo`. Playback does not come through here;
        watching an episode is not something to undo."""

    async def undo(self) -> Undone | None:
        """Put back what the latest :meth:`edit` replaced. Anything watched since
        then stays. None when there is nothing left to undo."""

    async def dump(self) -> dict[str, list[dict]]:
        """Everything that makes this library the user's, as plain rows."""

    async def merge(self, tables: Mapping[str, list[dict]]) -> dict[str, int]:
        """Add rows from :meth:`dump`, here or on another machine. Deletes nothing
        and never replaces a row with an older one. Returns the number of rows
        added or updated, by table."""

    async def all_progress(self, anime_id: AnimeId) -> list[WatchProgress]: ...

    async def all_progress_rows(self) -> list[WatchProgress]:
        """Every show's latest progress row — for pushing local state to a
        tracker in one pass."""

    async def continue_watching(self, *, limit: int = 20) -> list["ResumeItem"]: ...

    # metadata cache (identity spine kept warm for the library)
    async def save_anime(self, anime: "Anime") -> None: ...

    async def get_anime(self, anime_id: AnimeId) -> "Anime | None": ...

    async def find_anime_by_title(
        self, query: str, *, limit: int = 10
    ) -> list["Anime"]: ...
    """Shows already saved locally whose title matches, best first.

    The offline answer to "which show did you mean". Every show you have played
    or downloaded is in here, so it can name a title with no network at all.
    """

    # history
    async def add_history(
        self, anime_id: AnimeId, episode: float, *, provider: str | None,
        seconds_watched: int,
    ) -> None: ...

    async def list_history(self, *, limit: int = 50) -> list["HistoryItem"]: ...

    # favorites
    async def is_favorite(self, anime_id: AnimeId) -> bool: ...

    async def list_favorites(self) -> list["FavoriteItem"]: ...


@runtime_checkable
class HealthStore(Protocol):
    """Persists circuit-breaker / health state so it survives restarts."""

    async def get(self, provider: str) -> ProviderHealth | None: ...

    async def save(self, health: ProviderHealth) -> None: ...

    async def all(self) -> list[ProviderHealth]: ...


@runtime_checkable
class StreamProxy(Protocol):
    """Rewrites a resolved stream so a player/downloader can consume it — e.g.
    routing an obfuscated-CDN stream through a local de-obfuscating proxy.
    Returns the stream unchanged when no rewrite is needed."""

    def rewrite(self, stream: "Stream") -> "Stream": ...

    def warm(self, stream: "Stream") -> None:
        """Start fetching what the player will ask for first, in the
        background, for a stream ``rewrite`` returned. Returns at once; a
        no-op for a stream that is not proxied."""
        ...

    def stop(self) -> None: ...


class SubtitleProbe(Protocol):
    """Whether an external subtitle file is still on its host. Optional, and
    as conservative as StreamProbe: False only when the host says the file is
    gone, True on anything ambiguous. A source can list an English track whose
    file 404s (flixcloud, 2026-12-20); judged by the list alone it wins the
    comparison and plays with no subtitles."""

    async def subtitle_live(self, url: str, headers: dict[str, str]) -> bool: ...


@runtime_checkable
class StreamProbe(Protocol):
    """Cheap liveness check for a resolved stream, so a dead CDN is dropped
    before the player is launched. Conservative by contract: returns False only
    on a definitive dead response, True on anything ambiguous."""

    async def is_live(self, stream: "Stream") -> bool: ...

    async def aclose(self) -> None: ...


@runtime_checkable
class SkipTimesSource(Protocol):
    """Community intro/outro timestamps for an episode, so auto-skip works even
    when a provider ships no skip data. Best-effort: returns None on any miss."""

    async def for_episode(
        self, mal_id: int | None, episode: float, *, episode_length: int
    ) -> "SkipTimes | None": ...

    async def aclose(self) -> None: ...


@runtime_checkable
class Downloader(Protocol):
    """Fetches a resolved stream to a local file (ffmpeg for HLS)."""

    def available(self) -> bool: ...

    async def download(
        self, stream: "Stream", dest: "Path", *,
        on_line: "Callable[[str], None] | None" = None,
    ) -> None: ...


@runtime_checkable
class DownloadStore(Protocol):
    """Records downloads in the sacred store."""

    async def add(self, anime_id: AnimeId, episode: float, path: str) -> int: ...

    async def set_status(
        self, download_id: int, status: "DownloadStatus", *, path: str | None = None
    ) -> None: ...

    async def list(self, *, limit: int = 50) -> list["DownloadItem"]: ...

    async def local_episode(
        self, anime_id: AnimeId, episode: float
    ) -> str | None: ...
    """Path to a finished download of this episode that is still on disk, or
    None. Playback asks before touching the network, so an episode you already
    have plays from disk instead of being fetched again."""


class PlaybackEvent(Protocol):
    """Emitted by a PlaybackHandle. Concrete kinds live in infra/players."""

    position_s: int
    duration_s: int
    paused: bool
    eof: bool
    reason: str | None  # end-file reason: "eof" vs "quit"/"stop"
