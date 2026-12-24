"""Immutable domain models — the stable vocabulary of anime-sh.

Every I/O boundary above the provider layer speaks these types. A provider
that returns a dict instead of one of these is a bug.

Identity spine: every :class:`Anime` is keyed by an :class:`AnimeId` (AniList
id primary). Providers are *sources* attached to a known identity, never the
source of identity itself. That is what makes cross-provider merging a dict
lookup instead of fuzzy title matching.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from typing import Mapping


# --------------------------------------------------------------------------- #
# Enums
# --------------------------------------------------------------------------- #
class Format(str, Enum):
    TV = "TV"
    MOVIE = "MOVIE"
    OVA = "OVA"
    ONA = "ONA"
    TV_SHORT = "TV_SHORT"
    SPECIAL = "SPECIAL"
    MUSIC = "MUSIC"
    UNKNOWN = "UNKNOWN"

    @property
    def label(self) -> str:
        """For people: "Movie", "TV short". The value is AniList's own spelling."""
        if self in (Format.TV, Format.OVA, Format.ONA):
            return self.value
        return "TV short" if self is Format.TV_SHORT else self.value.capitalize()


class Status(str, Enum):
    FINISHED = "FINISHED"
    RELEASING = "RELEASING"
    NOT_YET_RELEASED = "NOT_YET_RELEASED"
    CANCELLED = "CANCELLED"
    HIATUS = "HIATUS"
    UNKNOWN = "UNKNOWN"

    @property
    def label(self) -> str:
        """For people: "Airing", "Not out yet"."""
        return {
            Status.RELEASING: "Airing",
            Status.NOT_YET_RELEASED: "Not out yet",
            Status.HIATUS: "On hiatus",
        }.get(self, self.value.capitalize())


class Season(str, Enum):
    WINTER = "WINTER"
    SPRING = "SPRING"
    SUMMER = "SUMMER"
    FALL = "FALL"

    @classmethod
    def on(cls, day: date) -> tuple[Season, int]:
        """The season on the air on ``day``, and the year it belongs to.

        Calendar quarters. AniList's reference puts December in winter, but what
        it files there starts in January, as the others do in April, July and
        October. Going by the reference, "this season" was for one month in
        every three a list of shows that had not begun.
        """
        return tuple(cls)[(day.month - 1) // 3], day.year


class Audio(str, Enum):
    SUB = "SUB"
    DUB = "DUB"


class StreamKind(str, Enum):
    HLS = "HLS"
    MP4 = "MP4"
    DASH = "DASH"


class Quality(str, Enum):
    Q2160 = "2160p"
    Q1080 = "1080p"
    Q720 = "720p"
    Q480 = "480p"
    Q360 = "360p"
    UNKNOWN = "unknown"


class BreakerState(str, Enum):
    """Persisted circuit-breaker state for a provider. The transient
    ``half-open`` probe is derived from OPEN + elapsed cooldown, not stored."""

    CLOSED = "closed"
    OPEN = "open"


# --------------------------------------------------------------------------- #
# Identity + metadata
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class AnimeId:
    anilist: int | None
    mal: int | None = None

    def __post_init__(self) -> None:
        if self.anilist is None and self.mal is None:
            raise ValueError("AnimeId needs at least one of anilist/mal")

    @property
    def key(self) -> str:
        """Stable string key for maps and DB rows."""
        if self.anilist is not None:
            return f"anilist:{self.anilist}"
        return f"mal:{self.mal}"


@dataclass(frozen=True, slots=True)
class Title:
    romaji: str | None
    english: str | None = None
    native: str | None = None
    synonyms: tuple[str, ...] = ()

    @property
    def preferred(self) -> str:
        return self.english or self.romaji or self.native or "Unknown"


@dataclass(frozen=True, slots=True)
class Anime:
    id: AnimeId
    title: Title
    format: Format = Format.UNKNOWN
    status: Status = Status.UNKNOWN
    episode_count: int | None = None
    season: Season | None = None
    year: int | None = None
    genres: tuple[str, ...] = ()
    synopsis: str | None = None
    cover_url: str | None = None
    duration_min: int | None = None
    # Richer catalog fields (populated by AniList; all optional so cached rows
    # and providers that don't supply them still construct cleanly).
    average_score: int | None = None  # 0-100
    popularity: int | None = None
    studio: str | None = None
    banner_url: str | None = None
    next_airing_episode: int | None = None
    next_airing_at: datetime | None = None
    # First air date. Optional: rows cached before it existed, and providers
    # that do not know it, simply leave it None (year is the fallback).
    start_date: date | None = None
    # Episodes AniList has scheduled but not yet aired, as (episode, air time),
    # in episode order. Only the single-show fetch asks for it; everywhere else
    # it is empty and the weekly projection from ``next_airing_*`` stands in.
    airing_schedule: tuple[tuple[int, datetime], ...] = ()

    @property
    def is_airing(self) -> bool:
        return self.status is Status.RELEASING

    def has_released(self, now: datetime | None = None) -> bool:
        """False only for a show that has not aired a single episode yet.

        Provider search matches titles, and an announced sequel's title is
        nearly the previous season's, so "the sources have 24 episodes" proves
        nothing for a show that has not started: Slime 4th Season Part 3 (2027)
        was matched to Parts 1 & 2 and offered all 24 of them. AniList's status
        is the authority, except that it flips a while after episode 1 airs, so
        a schedule that has already come true wins over a stale status.
        """
        if self.status is not Status.NOT_YET_RELEASED:
            return True
        return (self.aired_through(now) or 0) >= 1

    def aired_through(self, now: datetime | None = None) -> int | None:
        """The highest episode number that has actually been released, or None
        when there is no schedule to tell.

        ``next_airing_episode`` is the first episode *not* out yet, so the
        released count is one less — but only while its air time is still ahead.
        Once that time passes, the episode it names has aired and the count is
        the number itself. Five readers each did the `- 1` inline and so each
        kept believing a schedule an hour after it came true.

        Nothing refetches the cached ``anime`` row on the Continue Watching
        path, so a schedule sits there past its date for as long as the user
        does not open that show, and the episode the stale arithmetic hides is
        always the newest one. That showed up as "caught up" on a show with an
        episode waiting (dimmed and sorted to the bottom, which is how it
        stayed hidden), auto-next halting one episode short of what was
        available, and ``play`` refusing an episode that had already aired.
        """
        if self.next_airing_episode is None:
            return None
        if self.next_airing_at is not None and self.next_airing_at <= (
            now or datetime.now(timezone.utc)
        ):
            return self.next_airing_episode
        return max(self.next_airing_episode - 1, 0)


# --------------------------------------------------------------------------- #
# Provider-facing
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class ProviderRef:
    """A resolved mapping: one identity, as seen by one provider."""

    provider: str
    anime_key: str  # provider-native id
    audio: Audio = Audio.SUB
    confidence: float = 1.0


@dataclass(frozen=True, slots=True)
class SourceOption:
    """One provider entry that matches a show — shown in the source picker so
    the user can choose (e.g. a complete "[Mini]" batch vs a just-aired TV run,
    or the same show on a different provider)."""

    provider: str
    anime_key: str
    title: str
    episode_count: int | None
    audio: Audio = Audio.SUB
    confidence: float = 0.0

    def ref(self) -> ProviderRef:
        return ProviderRef(
            provider=self.provider, anime_key=self.anime_key,
            audio=self.audio, confidence=self.confidence,
        )


@dataclass(frozen=True, slots=True)
class Episode:
    anime_id: AnimeId
    number: float  # float handles 13.5 specials
    provider_ref: ProviderRef
    episode_key: str
    title: str | None = None
    aired_at: datetime | None = None
    absolute_number: int | None = None


@dataclass(frozen=True, slots=True)
class StreamCandidate:
    """What a provider hands you: usually an embed page a resolver must unwrap.

    A provider that already knows the direct media URL (and any subtitle tracks)
    can attach them here; the generic passthrough resolver carries them onto the
    :class:`Stream` unchanged."""

    host: str  # "mp4upload"
    url: str
    audio: Audio = Audio.SUB
    headers: Mapping[str, str] = field(default_factory=dict)
    quality_hint: str | None = None
    subtitles: "tuple[Subtitle, ...]" = ()


# --------------------------------------------------------------------------- #
# Resolver + player facing
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class Subtitle:
    url: str
    lang: str
    label: str | None = None
    default: bool = False
    # A forced track carries only signs/songs/foreign-language lines, not the
    # dialogue. Providers that flag it set this; labels are checked as well.
    forced: bool = False


@dataclass(frozen=True, slots=True)
class SkipRange:
    start_s: int
    end_s: int


@dataclass(frozen=True, slots=True)
class SkipTimes:
    op: SkipRange | None = None
    ed: SkipRange | None = None


@dataclass(frozen=True, slots=True)
class Stream:
    """What a resolver hands you: something a player can open."""

    url: str
    kind: StreamKind
    quality: Quality = Quality.UNKNOWN
    headers: Mapping[str, str] = field(default_factory=dict)
    subtitles: tuple[Subtitle, ...] = ()
    preferred_subtitle_language: str = "en"
    skip_times: SkipTimes | None = None
    # Segments arrive disguised (e.g. a fake PNG header) and need stripping
    # before a player can read them. Set by the resolver, which knows the host
    # family it just talked to — CDN hostnames rotate, that knowledge doesn't.
    obfuscated: bool = False
    # A separate audio rendition to play alongside ``url``. Set when a resolver
    # split an HLS master playlist into one video variant plus one audio track,
    # because opening the master makes ffmpeg probe *every* rendition first —
    # 15 dub tracks took mpv 31 s to start, past the point playback gives up.
    audio_url: str | None = None
    # Some hosts (flixcloud) serve playlists as base64(XOR(text, key)); the
    # base64 key rides here so the local proxy can decode them for mpv.
    playlist_key: str | None = None


# --------------------------------------------------------------------------- #
# User state
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class WatchProgress:
    anime_id: AnimeId
    episode: float
    position_s: int
    duration_s: int
    updated_at: datetime
    completed: bool = False

    @property
    def fraction(self) -> float:
        if self.duration_s <= 0:
            return 0.0
        return min(1.0, self.position_s / self.duration_s)

    @property
    def resumable(self) -> bool:
        """Stopped in the middle of *this* episode, so this is the one to open.

        A completed episode is exactly what keeps a show in Continue Watching once
        you have finished its latest one, so "has a row" does not mean "is
        half-watched" — which is the mistake that had `anime resume` replaying the
        episode you had just finished.

        **Deliberately does not require a known duration.** Whether a percentage
        can be drawn and which episode to open are two different questions, and
        the first one's answer was briefly used for both: with a position but no
        duration — mpv quitting before it reported one — a row that should resume
        where you stopped was sent to the next episode instead, losing your place.
        That is worse than the bug it came from. Sites that need a percentage ask
        `fraction`, which is already 0.0 when the duration is unknown.
        """
        return not self.completed and self.position_s > 0

    @property
    def next_episode(self) -> float:
        """The episode to play next: this one if you stopped part-way through it,
        otherwise the one after.

        `anime resume` played `episode` unconditionally, so in the ordinary case —
        the show whose latest episode you have just finished — it replayed the
        episode you finished and announced it "at 0s". The TUI worked this out
        correctly for its own rows; the CLI did not, and the two disagreed about
        the same database.
        """
        # floor, because 5.5 is a recap between 5 and 6: after it comes 6, and
        # there is no episode 6.5 for "one more" to find.
        return self.episode if self.resumable else float(math.floor(self.episode) + 1)


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    """Circuit-breaker + health record for one provider, persisted across runs
    so a dead provider stays deprioritised without re-paying its timeout."""

    provider: str
    state: BreakerState = BreakerState.CLOSED
    consecutive_failures: int = 0
    opened_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AiringEvent:
    anime: Anime
    episode: float
    airing_at: datetime


@dataclass(frozen=True, slots=True)
class SearchResult:
    anime: Anime
    # Availability is resolved lazily at selection time, never during search.
    availability: str = "UNKNOWN"  # UNKNOWN | AVAILABLE | UNAVAILABLE


# --------------------------------------------------------------------------- #
# Library views — a progress/history/favorite row joined with cached metadata,
# so history and favorites render even when every provider is down.
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class ResumeItem:
    anime: Anime
    progress: WatchProgress


@dataclass(frozen=True, slots=True)
class Undone:
    """A change to the library that `undo` has just put back."""

    label: str
    anime_id: AnimeId
    #: Where the tracker stood before the change, if the change was sent there
    #: too. 0 when the show was not on it.
    tracker_progress: int | None = None


@dataclass(frozen=True, slots=True)
class HistoryItem:
    anime: Anime
    episode: float
    watched_at: datetime
    provider: str | None
    seconds_watched: int


@dataclass(frozen=True, slots=True)
class WatchStats:
    """Aggregate view of the user's watch history — for ``anime stats``."""

    episodes_completed: int
    #: Shows with *any* progress row — including ones started and abandoned.
    shows: int
    sessions: int
    total_seconds: int
    #: Shows with at least one finished episode. Kept separate from ``shows``
    #: because pairing ``episodes_completed`` with ``shows`` read as "137
    #: episodes finished across 76 shows", which was not true: those 137
    #: spanned 59 shows, and the other 17 were started and never finished.
    shows_completed: int = 0
    #: Distinct episodes actually played through anime-sh. Kept separate from
    #: ``episodes_completed`` because that counts progress rows, which include
    #: everything `anime mark` wrote and everything an AniList pull imported --
    #: on a real library 142 of 142 "finished" episodes had arrived that way and
    #: none had been watched here, while the hours beside them came only from
    #: playback. Dividing one by the other gave six minutes an episode.
    episodes_here: int = 0
    top_providers: tuple[tuple[str, int], ...] = ()
    top_genres: tuple[tuple[str, int], ...] = ()

    @property
    def hours(self) -> float:
        return round(self.total_seconds / 3600, 1)


@dataclass(frozen=True, slots=True)
class FavoriteItem:
    anime: Anime
    added_at: datetime
    note: str | None = None


@dataclass(frozen=True, slots=True)
class ListEntry:
    """One entry on the user's external tracker list (AniList), with its status
    and score — the vocabulary of the My-List manager."""

    anime: Anime
    status: str  # AniList MediaListStatus: CURRENT/PLANNING/COMPLETED/…
    progress: int
    score: float = 0.0  # out of 10; 0 = unrated
    updated_at: datetime | None = None


class DownloadStatus(str, Enum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class DownloadItem:
    anime: Anime
    episode: float
    path: str | None
    status: DownloadStatus
    created_at: datetime


@dataclass(frozen=True, slots=True)
class PlayerInfo:
    """What a player backend looks like on this machine, for the Settings
    screen and for a clear error before playback starts.

    ``path`` is the executable that would be launched (None when not found);
    ``detail`` is a short human reason, e.g. why it is unavailable.
    """

    name: str
    available: bool
    path: str | None = None
    detail: str = ""
