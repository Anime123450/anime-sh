"""PlaybackService — the money path.

This is the whole thesis of anime-sh in one place: the user asks for an
episode, and behind the curtain we fan out to providers, resolve stream
candidates, and hand the first playable stream to a player — never surfacing a
broken host or dead provider.

The candidate walk in :meth:`_candidate_streams` + the play loop in
:meth:`_play_episode` are the heart of the project. Two things keep it fast and
honest:

* Within a provider the candidate hosts are **resolved concurrently** (bounded),
  so one slow or dead embed no longer blocks the hosts behind it — but results
  are still yielded best-first, and later providers stay untouched until the
  earlier ones are exhausted.
* Each resolved stream is **pre-flighted** by an optional probe, so a CDN that is
  already dead (403/404/gone) is dropped here instead of costing the player its
  full confirm timeout. The probe only ever rejects a definitive dead response.

Then the player plays the first stream that *actually plays* — skipping anything
that resolves but won't start — instead of freezing. Unit-tested against fakes.

The walk never stops while a provider is left, and always says what it tried:

* Providers are asked in tiers (:meth:`ProviderManager.source_tiers`): the top
  ``providers.parallel`` first, then every other one, then the ones whose
  breaker is open. A later tier is only contacted when the earlier ones played
  nothing.
* Every failed step -- no episode, episode list down, no hosts, nothing
  resolved, player error, no first frame, duplicate stream -- becomes a
  :class:`PlaybackAttempt` on the :class:`NoStreamsFound` that ends the walk, with
  a ``reason`` the UI can act on.
* A provider is credited with a playable stream only when the player confirms a
  first frame. Resolving a URL proves nothing about it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from collections.abc import AsyncGenerator
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Callable

from ..domain.errors import (
    NoDubAvailable,
    NoStreamsFound,
    PlaybackAttempt,
    PlayerError,
    PlayerUnavailable,
    ResolverError,
)
from ..domain.events import PlaybackEvent
from ..domain.models import (
    Anime,
    Audio,
    Episode,
    ProviderRef,
    Quality,
    SourceOption,
    Stream,
    StreamCandidate,
    StreamKind,
    WatchProgress,
)
from ..domain.hls import master_heights, quality_for_height, split_master, subtitle_renditions
from ..domain.ports import (
    DownloadStore,
    Library,
    Player,
    PlaylistFetcher,
    Resolver,
    SessionPlayer,
    Tracker,
)
from ..domain.ranking import (
    height_fit,
    pick_stream,
    pick_variant,
    quality_height,
    target_height,
)
from ..domain.subtitles import (
    SUBS_FULL,
    SUBS_MACHINE,
    SUBS_UNLISTED,
    prioritize_subtitles,
    serves_language,
    subtitle_fit,
)
from .providers import ProviderManager

# Writing progress on every mpv position tick would hammer SQLite; throttle.
_SAVE_INTERVAL_S = 5
# Past this fraction of an episode, count it as completed.
_COMPLETE_FRACTION = 0.9
# How many resolved streams to try before giving up on an episode.
_MAX_STREAM_ATTEMPTS = 8
# How long to wait for a stream to actually start playing before abandoning it.
_CONFIRM_TIMEOUT_S = 25.0
# How long to let one candidate host spend resolving *and* being probed before
# abandoning it — one deadline for the pair, so a host whose embed answers fast
# and whose CDN probe hangs cannot hold the walk for 10 s plus the probe's own.
# A blocked/dead host (e.g. an ISP-blocked embed) must not stall the whole walk.
_RESOLVE_TIMEOUT_S = 10.0
# When a host finishes while a better-ranked one is still in flight, wait this
# long for the better one before settling for what is ready. Short: it only
# decides between two hosts that are both about to work.
_RANK_GRACE_S = 0.5
# The one extra try when every stream the player was handed failed to start:
# the same best stream, given long enough for a slow-starting HLS (megaplay's
# first fetch has taken 13-46 s) that a 25 s window cut off.
_LAST_RESORT_CONFIRM_S = 60.0
# How many of a provider's candidate hosts to resolve at once. Racing them means
# one slow/dead embed no longer blocks the hosts behind it in line.
_RESOLVE_CONCURRENCY = 4
# How long to spend reading an HLS master before giving up on narrowing it and
# handing the player the master as-is (slow to start, but it plays).
_MASTER_FETCH_TIMEOUT_S = 6.0
# Checking that a source's subtitle files in the wanted language are really on
# their host (flixcloud listed English for Magic Repo Man 12 on 2026-12-20 and
# every file 404'd, so the "perfect" source played with no subtitles). Runs
# alongside the master fetch, so it only adds time when the subtitle host is
# slower than the CDN; a check that runs out of time keeps the track.
_SUBTITLE_CHECK_TIMEOUT_S = 3.0
_SUBTITLES_CHECKED = 3
# Comparing sources. Every provider of a tier is walked at once and each stream
# it resolves is measured (its master's real heights, its subtitle languages),
# so the one played is the best of all of them rather than whichever answered
# first -- every provider labels its streams "unknown", so before this the
# race decided, and it often decided 360p or a source with no English subs.
# The budget bounds how long that comparison may hold up the first frame.
_SCOUT_BUDGET_S = 15.0
# Once a source that meets the quality bar is in hand, how much longer to wait
# for one that beats it (a slower provider with the same 1080p plus English
# subtitles where the fast one had none).
_SCOUT_SETTLE_S = 2.0
# The height "best" settles for: nothing these providers serve is taller, so
# waiting the whole budget for a 2160p that never comes only costs time.
_BEST_BAR_HEIGHT = 1080
# Recorded as the "provider" for an episode played off the disk, so history and
# `anime stats` can tell the two apart rather than crediting whichever provider
# happened to fetch it originally.
_LOCAL_PROVIDER = "downloads"

log = logging.getLogger(__name__)


def _anime_key(anime: Anime) -> str:
    return f"{anime.id.anilist}:{anime.id.mal}"


def _describe(height: int, subs: int, language: str | None, *, dubbed: bool) -> str:
    """"1080p · English subs" -- what a source offers, for the status line."""
    parts = [f"{height}p"] if height else []
    code = (language or "").strip().lower().split("-")[0][:3]
    name = {"en": "English", "eng": "English"}.get(code, code.upper())
    if dubbed:
        parts.append("dub")
    elif name:
        if subs >= SUBS_FULL:
            parts.append(f"{name} subs")
        elif subs >= SUBS_MACHINE:
            parts.append(f"machine {name} subs")
        elif subs < SUBS_UNLISTED:
            parts.append(f"no {name} subs")
    return " · ".join(parts)


class ResolvedPlayback:
    """Result of resolving (but not yet playing) an episode — handy for tests
    and for `--json` output that stops short of launching a player."""

    __slots__ = ("episode", "stream", "resume_s")

    def __init__(self, episode: Episode, stream: Stream, resume_s: int) -> None:
        self.episode = episode
        self.stream = stream
        self.resume_s = resume_s


@dataclass(frozen=True, slots=True)
class PlaybackSettings:
    """Everything one playback session reads from settings, fixed at its start.

    A session is one ``play`` / ``play_and_track`` call, including the episodes
    auto-next rolls on to. Settings saved while it runs apply to the next one:
    switching player or quality under a running episode would mean tearing down
    the window the user is watching.
    """

    player: Player
    quality: str = "best"
    subtitle_language: str = "en"
    skip_intro: bool = True
    skip_outro: bool = False
    auto_next: bool = True
    prefer_local: bool = True


# (service, settings) for the session running in the current task. A ContextVar,
# not an attribute, so two sessions on one service never see each other's.
_ACTIVE: "ContextVar[tuple[object, PlaybackSettings] | None]" = ContextVar(
    "anime_sh_playback_session", default=None
)


@dataclass(slots=True)
class _RunMemo:
    """What one run of episodes (``play_and_track`` and the episodes it rolls
    on to) learns once and reuses: which providers carry the show, and each
    one's episode list. Without it every episode searched every provider
    again (about 3 s) before a single source was compared."""

    anime: str
    audio: Audio
    # Each tier as its providers' matches: futures of a ref (or None), done
    # or still in flight, so a later episode can wait on the same search.
    tiers: list[list["asyncio.Future[ProviderRef | None]"]] = field(default_factory=list)
    asked: set[str] = field(default_factory=set)  # providers those tiers hold
    tiers_done: bool = False

    def cancel(self) -> None:
        for group in self.tiers:
            for match in group:
                match.cancel()
    episodes: dict[tuple[str, str, Audio], list[Episode]] = field(default_factory=dict)


_RUN: "ContextVar[_RunMemo | None]" = ContextVar("anime_sh_playback_run", default=None)


@dataclass(slots=True)
class _Walk:
    """What one fallback walk has seen -- shared by the candidate walk and the
    play loop, and turned into a :class:`NoStreamsFound` if nothing plays."""

    episode: float
    attempts: list[PlaybackAttempt] = field(default_factory=list)
    matched: set[str] = field(default_factory=set)       # providers with the show
    listed: set[str] = field(default_factory=set)        # ...that list this episode
    list_failed: set[str] = field(default_factory=set)   # ...whose list errored
    seen: set[tuple[str, str | None]] = field(default_factory=set)  # (url, audio_url)
    charged: set[str] = field(default_factory=set)       # breaker failure recorded
    # Filled while sources are compared, keyed by the resolved stream URL: the
    # master already fetched (with the proxied stream it came from), so it is
    # not fetched twice, and a "1080p · English subs" label for the status line.
    masters: dict[str, tuple[Stream, str]] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    # False for a dry run (`anime streams`): nothing is charged to a breaker.
    record: bool = True


@dataclass(frozen=True, slots=True)
class SourceReport:
    """One measured source for an episode, as `anime streams` shows it."""

    rank: int
    provider: str
    host: str
    height: int          # tallest usable height, 0 when it couldn't be read
    subtitles: str       # "full" | "machine" | "unlisted" | "missing"
    label: str           # "1080p · English subs"
    meets_bar: bool      # would end the comparison early


@dataclass(slots=True)
class _Found:
    """One resolved stream, measured, waiting its turn to be played."""

    episode: Episode
    stream: Stream
    provider: str
    host: str
    height: int   # tallest usable height (0 = unknown)
    fit: int      # height_fit() against the quality setting
    subs: int     # subtitle_fit() score
    order: int    # tier, provider priority, host rank: the tie-break
    sticky: int = 0  # 2 = the host the last episode played from, 1 = its provider

    def key(self) -> tuple[int, int, int, int]:
        """Sort key, best first: a source with real subtitles in your language
        beats one that may be hardsubbed, which beats one whose subtitles are
        all in other languages; then the tallest picture; then the better
        subtitle track; then the provider order the walk always used."""
        if self.subs >= SUBS_FULL:
            subs_class = 2
        elif self.subs >= SUBS_UNLISTED:
            subs_class = 1  # machine-made, or none listed (possibly hardsubbed)
        else:
            subs_class = 0
        return (-subs_class, -self.fit, -self.subs, -self.sticky, self.order)

    @property
    def item(self):
        return self.episode, self.stream, self.provider, self.host


class _Scout:
    """Every provider of one tier walked concurrently; each stream measured as
    it resolves and queued. The consumer takes what has arrived within a budget,
    best first, and can keep drawing late arrivals as fallbacks.

    Cancelled on :meth:`aclose`, so a source picked early costs no orphaned
    work."""

    def __init__(self, svc: "PlaybackService", tier, anime: Anime,
                 episode_number: float, audio: Audio, walk: _Walk, base: int) -> None:
        self._svc = svc
        self._queue: asyncio.Queue[tuple[int, object]] = asyncio.Queue()
        self._live: set[int] = set(range(len(tier)))
        self._reported: set[int] = set()
        # Providers still searching for the show, and when each one's search
        # came back (a ref handed in directly counts as back at the start).
        now = asyncio.get_running_loop().time()
        self._searching: set[int] = {
            i for i, ref in enumerate(tier) if not isinstance(ref, ProviderRef)}
        self._searched_at: dict[int, float] = {
            i: now for i in range(len(tier)) if i not in self._searching}
        self._last_search = now
        self._tasks = [
            asyncio.create_task(self._run(i, ref, anime, episode_number, audio, walk, base))
            for i, ref in enumerate(tier)
        ]

    async def _run(self, i, ref, anime, episode_number, audio, walk, base) -> None:
        n = 0
        try:
            if not isinstance(ref, ProviderRef):
                match = ref
                try:
                    # Shielded: a run may wait on the same search again for its
                    # next episode, so closing this scout must not cancel it.
                    ref = await asyncio.shield(match)
                except asyncio.CancelledError:
                    if match.cancelled():
                        return  # the search was called off, not this walk
                    raise
                finally:
                    self._searched(i)
                if ref is None:
                    return  # this provider doesn't carry the show
            walk.matched.add(ref.provider)
            async with contextlib.aclosing(
                self._svc._walk_ref(ref, anime, episode_number, walk, quiet=True)
            ) as items:
                async for episode, stream, provider, host in items:
                    found = await self._svc._measure(
                        episode, stream, provider, host, audio, walk,
                        order=base + i * 100 + n, anime=anime,
                    )
                    n += 1
                    await self._queue.put((i, found))
        except Exception as e:  # one provider's crash never ends the comparison
            log.debug("comparing %s failed: %s", getattr(ref, "provider", "?"), e)
        finally:
            self._queue.put_nowait((i, None))

    def _searched(self, i: int) -> None:
        if i in self._searching:
            self._searching.discard(i)
            self._last_search = self._searched_at[i] = asyncio.get_running_loop().time()
            self._queue.put_nowait((i, _SEARCHED))  # wakes gather() to re-time its settle

    def _take(self, entry: tuple[int, object]) -> _Found | None:
        i, item = entry
        if item is _SEARCHED:
            return None
        if item is None:
            self._live.discard(i)
            return None
        self._reported.add(i)
        assert isinstance(item, _Found)
        return item

    async def gather(self, satisfied, perfect=lambda _f: False) -> list[_Found]:
        """Everything that arrives until every provider is done or the budget
        runs out -- or sooner: at once on a ``perfect`` source (nothing can
        beat it), and once a ``satisfied`` one is in hand, as soon as every
        provider still working has reported something (a provider's first
        stream is its best ready host) or the short settle time is up.
        Never returns empty while a provider is still working: with nothing
        found yet, waiting is all there is to do.

        Providers are walked as their searches come back, so a fast one starts
        sooner than a slow one. The settle never closes while one is still
        searching, and once all are back it gives the last of them as long to
        resolve as the satisfying source took after its own search: a slower
        provider with real subtitles gets the same chance it had when every
        provider started together, after the slowest search."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _SCOUT_BUDGET_S
        found: list[_Found] = []
        ok: tuple[float, float] | None = None  # (arrived, took after its search)
        while self._live:
            settle: float | None = None
            if ok is not None:
                if self._live <= self._reported:
                    break  # nobody silent is left to beat what we have
                if not self._searching:
                    arrived, took = ok
                    settle = max(arrived, self._last_search + took) + _SCOUT_SETTLE_S
            until = deadline if settle is None else min(deadline, settle)
            timeout = until - loop.time() if found else None
            if timeout is not None and timeout <= 0:
                break
            try:
                entry = await asyncio.wait_for(self._queue.get(), timeout)
            except (TimeoutError, asyncio.TimeoutError):
                break
            item = self._take(entry)
            if item is None:
                continue
            found.append(item)
            if perfect(item):
                break
            if ok is None and satisfied(item):
                now = loop.time()
                ok = (now, now - self._searched_at.get(entry[0], now))
        return found

    def drain(self) -> list[_Found]:
        """Whatever has arrived since, without waiting."""
        out: list[_Found] = []
        while not self._queue.empty():
            item = self._take(self._queue.get_nowait())
            if item is not None:
                out.append(item)
        return out

    async def next(self) -> _Found | None:
        """The next late arrival, or None once every provider is done."""
        while self._live:
            item = self._take(await self._queue.get())
            if item is not None:
                return item
        return None

    async def aclose(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


class PlaybackService:
    def __init__(
        self,
        *,
        providers: ProviderManager,
        resolvers: list[Resolver],
        player: Player,
        library: Library,
        quality: str = "best",
        subtitle_language: str = "en",
        skip_intro: bool = True,
        skip_outro: bool = False,
        auto_next: bool = True,
        stream_proxy=None,
        probe=None,
        skip_source=None,
        downloads: "DownloadStore | None" = None,
        prefer_local: bool = True,
        tracker: "Tracker | None" = None,
        on_event: "Callable[[str], None] | None" = None,
        playlists: "PlaylistFetcher | None" = None,
    ) -> None:
        self._providers = providers
        # Optional: reads an HLS master so a multi-audio one can be narrowed to
        # one variant + one audio track before the player sees it.
        self._playlists = playlists
        self._downloads = downloads
        # An episode already on this disk beats anything on the internet. Off
        # only when the caller explicitly asked to stream (`anime play --stream`)
        # -- usually because the local copy is suspect.
        # Set by the composition root via set_local_source.
        self._local_path = None
        self._on_disk = None
        self._resolvers = resolvers
        self._library = library
        # Optional de-obfuscating proxy for hostile CDNs (PNG-disguised segments).
        self._stream_proxy = stream_proxy
        # Optional liveness probe: skips a resolved stream whose CDN is already
        # dead (403/404/gone) before we ever hand it to the player.
        self._probe = probe
        # Optional intro/outro timestamp source (AniSkip) — fills skip data in
        # when the provider's stream didn't ship any.
        self._skip_source = skip_source
        # Optional list-sync tracker (AniList): progress is pushed on completion.
        self._tracker = tracker
        self._tracker_push_warned = False
        # show -> (provider, host) its last episode started from (sticky source)
        self._last_good: dict[str, tuple[str, str]] = {}
        # What a session uses when nothing re-reads settings (the CLI, tests).
        self._defaults = PlaybackSettings(
            player=player, quality=quality, subtitle_language=subtitle_language,
            skip_intro=skip_intro,
            skip_outro=skip_outro, auto_next=auto_next, prefer_local=prefer_local,
        )
        # Optional: returns fresh PlaybackSettings at the start of each session
        # (the TUI wires this so Settings changes reach the next episode).
        self._session_source: "Callable[[], PlaybackSettings | None] | None" = None
        # Optional UI hook for status lines ("Skipped intro", "Next episode…").
        self._notify = on_event or (lambda _msg: None)

    # -- per-session settings ----------------------------------------------- #
    def set_session_source(
        self, source: "Callable[[], PlaybackSettings | None] | None"
    ) -> None:
        """Late-bind where each new session reads its settings from."""
        self._session_source = source

    def _settings(self) -> PlaybackSettings:
        active = _ACTIVE.get()
        if active is not None and active[0] is self:
            return active[1]
        return self._defaults

    @property
    def _player(self) -> Player:
        return self._settings().player

    @property
    def _quality(self) -> str:
        return self._settings().quality

    @property
    def _skip_intro(self) -> bool:
        return self._settings().skip_intro

    @property
    def _skip_outro(self) -> bool:
        return self._settings().skip_outro

    @property
    def _auto_next(self) -> bool:
        return self._settings().auto_next

    @property
    def _prefer_local(self) -> bool:
        return self._settings().prefer_local

    @contextlib.contextmanager
    def _session(self):
        """Fix this session's settings once; nested calls reuse the outer ones."""
        active = _ACTIVE.get()
        if active is not None and active[0] is self:
            yield active[1]
            return
        settings = self._defaults
        if self._session_source is not None:
            try:
                settings = self._session_source() or self._defaults
            except Exception as e:
                # A hand-broken config file must not stop playback.
                log.warning("couldn't read settings, using launch settings: %s", e)
                self._emit(
                    "Couldn't read your settings — using the ones from launch.", "warning"
                )
        token = _ACTIVE.set((self, settings))
        try:
            yield settings
        finally:
            _ACTIVE.reset(token)

    def set_local_source(
        self, local_path: "Callable[[Anime, float], object] | None",
        on_disk: "Callable[[Anime, list[float]], set[float]] | None" = None,
    ) -> None:
        """Late-bind "where is this episode on disk", which DownloadService owns.

        Late because DownloadService is built *from* this service, so the wiring
        cannot run in the other direction at construction time — the same reason
        `set_on_event` exists.
        """
        self._local_path = local_path
        self._on_disk = on_disk

    def downloaded(self, anime: "Anime", episodes: list[float]) -> set[float]:
        """Which of these episodes are already on disk.

        Deliberately the same authority playback itself consults, so a screen
        cannot mark an episode as available offline while playback disagrees —
        those two answering differently is exactly how you get an episode shown
        as downloaded that then goes to the network anyway.

        Best-effort: no binding, or an unreadable path, answers "none" rather
        than raising. This decorates a list; it does not decide anything.
        """
        if self._on_disk is None:
            return set()
        try:
            return self._on_disk(anime, episodes)
        except Exception:
            return set()

    def set_on_event(self, on_event: "Callable[[str], None] | None") -> None:
        """Late-bind the status hook — the CLI/TUI attach after construction."""
        self._notify = on_event or (lambda _msg: None)

    def _emit(self, message: str, kind: str = "status", episode: float | None = None) -> None:
        """Report progress as a typed event (a ``str`` that knows its kind), so a
        UI can tell \"trying megaplay\" from \"episode finished\"."""
        try:
            self._notify(PlaybackEvent(message, kind, episode))
        except Exception as e:  # a broken status hook must never cost the episode  # noqa: BLE001
            log.debug("status hook failed: %s", e)

    async def resolve(
        self, anime: Anime, episode_number: float, *, audio: Audio = Audio.SUB,
        source: SourceOption | None = None, allow_local: bool = False,
    ) -> ResolvedPlayback:
        """Resolve the first playable stream for an episode (for --json /
        downloads). ``play`` uses the full candidate stream, trying each until
        one actually plays.

        ``allow_local`` defaults to False because the download path calls this:
        handing it a local file would make ffmpeg read and write the same path.

        Never credits a provider with playing anything: a resolved URL is not a
        played stream, and this path never plays one. (Failures it *sees* -- a
        provider with no hosts, nothing resolving -- are still real evidence and
        are recorded.)
        """
        with self._session():
            progress = await self._library.get_progress(anime.id, episode_number)
            resume_s = progress.position_s if progress and not progress.completed else 0
            refs = [source.ref()] if source else None
            walk = _Walk(episode=episode_number)
            async with contextlib.aclosing(
                self._candidate_streams(
                    anime, episode_number, audio, refs,
                    allow_local=allow_local, walk=walk,
                )
            ) as streams:
                async for episode, stream, _provider, _host in streams:
                    return ResolvedPlayback(episode, stream, resume_s)
        raise self._no_streams(anime, episode_number, audio, walk, pinned=source is not None)

    async def list_sources(self, anime: Anime, *, audio: Audio = Audio.SUB):
        """All matching provider entries for the source picker."""
        if not anime.has_released():
            return []  # whatever a search matches, it isn't this show
        return await self._providers.list_sources(anime, audio)

    async def _candidate_streams(
        self, anime: Anime, episode_number: float, audio: Audio, refs=None,
        *, allow_local: bool = False, walk: _Walk | None = None,
    ):
        """Yield ``(episode, stream, provider, host)`` for every host that
        resolves to a live, not-yet-seen stream. Uses the given provider refs (a
        chosen source), or walks every provider in tiers -- the pool the player
        works through looking for the first one that *plays*.

        Within a provider the candidate hosts are resolved concurrently and the
        best-ranked *finished* stream is yielded, so a slow host never blocks a
        fast one behind it. Providers themselves stay lazy: a later provider
        (and a later tier) is only touched if the earlier ones yield nothing that
        plays.

        ``walk`` collects an attempt for every step that went nowhere. This
        generator never raises "nothing worked" itself -- its consumer knows
        whether anything *played* -- only "not released yet".
        """
        # A finished download is the best candidate there is: no provider
        # fan-out, no resolver, no CDN that might be dead by now -- and it works
        # with no network at all. Downloads were write-only before this: you
        # could fetch an episode and anime-sh would still stream it from the
        # internet the next time you asked for it.
        #
        # `allow_local` is opt-in rather than opt-out, and that is a safety
        # property, not a style choice. The *download* path resolves a stream
        # through here too, and dest is the very file this would hand back: with
        # local candidates on by default, re-downloading an episode you already
        # had pointed ffmpeg at its own output, which `-y` truncates before
        # reading. Downloading a file you already have would have destroyed it.
        # Only playback opts in.
        #
        # Skipped when the caller pinned a source, because choosing a provider
        # from the picker is an explicit request for *that* provider.
        walk = walk if walk is not None else _Walk(episode=episode_number)
        if not anime.has_released():
            # Checked first: a provider match here is the previous season, and
            # playing it would record the progress against the new one.
            raise NoStreamsFound(
                f"{anime.title.preferred!r} has not been released yet",
                reason="unreleased",
            )
        if allow_local and refs is None and self._prefer_local:
            local = await self._local_candidate(anime, episode_number, audio)
            if local is not None:
                yield local

        # Each tier's providers are compared, not raced: every stream they
        # resolve is measured and the best is yielded first (see _Found.key).
        # A tier whose best meets the quality bar is played from, best to
        # worst, before the next tier is touched -- the next tier is still
        # lazy. One whose best falls short (720p only, or no English subtitles
        # anywhere) is held while the next tier is compared too, and the
        # combined pool is played best first.
        held: list[_Found] = []
        base = 0
        async with contextlib.aclosing(self._ref_tiers(anime, audio, refs)) as tiers:
            async for tier in tiers:
                if not tier:
                    continue
                if len(tier) > 1:
                    self._emit(
                        f"Episode {_ep_label(anime, episode_number)} — comparing "
                        "sources for the best quality…",
                        "status", episode_number,
                    )
                scout = _Scout(self, tier, anime, episode_number, audio, walk, base)
                base += 10_000
                try:
                    held += await scout.gather(self._satisfies, self._perfect)
                    held.sort(key=_Found.key)
                    if not held or not self._satisfies(held[0]):
                        continue  # a later tier may do better; keep what we have
                    while True:
                        held += scout.drain()
                        held.sort(key=_Found.key)
                        if not held:
                            late = await scout.next()
                            if late is None:
                                break
                            held.append(late)
                        yield held.pop(0).item
                finally:
                    await scout.aclose()
        # Nothing met the bar anywhere: the best of everything that was found,
        # and say why it's less than asked for.
        held.sort(key=_Found.key)
        if held:
            self._warn_short(anime, episode_number, held[0], audio)
        for found in held:
            yield found.item

    def _warn_short(
        self, anime: Anime, episode_number: float, best: _Found, audio: Audio
    ) -> None:
        """The best source falls short of the quality bar or has no subtitles
        in your language: tell the user before the episode starts, rather than
        let a 480p picture or Arabic subtitles look like a bug."""
        language = self._settings().subtitle_language or "en"
        name = {"en": "English", "eng": "English"}.get(language.lower(), language.upper())
        label = _ep_label(anime, episode_number)
        if audio is not Audio.DUB and best.subs < SUBS_UNLISTED:
            msg = f"No source has {name} subtitles for episode {label}"
        elif audio is not Audio.DUB and best.subs == SUBS_MACHINE:
            msg = f"Only machine-made {name} subtitles for episode {label}"
        elif best.fit < self._bar() and best.height:
            msg = f"Best available for episode {label} is {best.height}p"
        else:
            return
        self._emit(f"{msg} — playing the best there is.", "warning", episode_number)

    async def measure_source(
        self, anime: Anime, episode_number: float, source: SourceOption
    ) -> SourceReport | None:
        """The best stream one source offers for an episode, measured ("1080p ·
        English subs") -- what the source picker shows beside each row. None
        when it resolves nothing. Records nothing against the breaker."""
        with self._session():
            walk = _Walk(episode=episode_number, record=False)
            scout = _Scout(self, [source.ref()], anime, episode_number, source.audio, walk, 0)
            try:
                found = await scout.gather(self._satisfies, self._perfect)
            finally:
                await scout.aclose()
            if not found:
                return None
            best = min(found, key=_Found.key)
            names = {SUBS_FULL: "full", SUBS_MACHINE: "machine", SUBS_UNLISTED: "unlisted"}
            return SourceReport(
                rank=1, provider=best.provider, host=best.host, height=best.height,
                subtitles=names.get(best.subs, "missing"),
                label=walk.labels.get(best.stream.url, ""),
                meets_bar=self._satisfies(best),
            )

    def _sticky(self, anime: Anime, provider: str, host: str) -> int:
        """Prefer, all else equal, where the previous episode of this show
        played from: the same encode and subtitle styling across a binge."""
        last = self._last_good.get(_anime_key(anime))
        if last is None:
            return 0
        if last == (provider, host):
            return 2
        return 1 if last[0] == provider else 0

    async def survey(
        self, anime: Anime, episode_number: float, *, audio: Audio = Audio.SUB
    ) -> list[SourceReport]:
        """Every source for an episode, measured and ranked best first: the
        order playback would try them in. Unlike playback this compares every
        tier in full (each within the same budget), and it records nothing
        against a provider's breaker."""
        if not anime.has_released():
            raise NoStreamsFound(
                f"{anime.title.preferred!r} has not been released yet",
                reason="unreleased",
            )
        with self._session():
            walk = _Walk(episode=episode_number, record=False)
            found: list[_Found] = []
            base = 0
            async with contextlib.aclosing(self._ref_tiers(anime, audio, None)) as tiers:
                async for tier in tiers:
                    if not tier:
                        continue
                    scout = _Scout(self, tier, anime, episode_number, audio, walk, base)
                    base += 10_000
                    try:
                        found += await scout.gather(lambda _f: False)
                    finally:
                        await scout.aclose()
            found.sort(key=_Found.key)
            names = {SUBS_FULL: "full", SUBS_MACHINE: "machine", SUBS_UNLISTED: "unlisted"}
            return [
                SourceReport(
                    rank=i, provider=f.provider, host=f.host, height=f.height,
                    subtitles=names.get(f.subs, "missing"),
                    label=walk.labels.get(f.stream.url, ""),
                    meets_bar=self._satisfies(f),
                )
                for i, f in enumerate(found, 1)
            ]

    def _bar(self) -> int:
        """The height_fit() a source must reach to end the comparison early."""
        target = self._quality
        if target == "best":
            return height_fit(_BEST_BAR_HEIGHT, target)
        if target == "worst":
            return height_fit(360, target)
        return height_fit(target_height(target), target)

    def _perfect(self, found: _Found) -> bool:
        """Nothing another source offers could beat it: the quality asked for
        and a real subtitle track in your language."""
        return found.fit >= self._bar() and found.subs >= SUBS_FULL

    def _satisfies(self, found: _Found) -> bool:
        """Good enough to stop looking: the quality asked for, and subtitles in
        your language (or none listed, which may mean hardsubbed)."""
        return found.fit >= self._bar() and found.subs in (SUBS_FULL, SUBS_UNLISTED)

    async def _measure(
        self, episode: Episode, stream: Stream, provider: str, host: str,
        audio: Audio, walk: _Walk, *, order: int, anime: Anime | None = None,
    ) -> _Found:
        """What a resolved stream really offers: the tallest height its master
        declares (labels are "unknown" on every provider) and how well its
        subtitles -- external files and the master's own renditions -- serve
        the subtitle language. Best-effort: a master that can't be fetched in
        time is judged by its label."""
        target = self._quality
        heights: list[int] = []
        checking = self._check_subtitles(stream, audio)
        renditions = []
        try:
            if (
                self._playlists is not None
                and stream.kind is StreamKind.HLS
                and not stream.audio_url
            ):
                proxied = self._stream_proxy.rewrite(stream) if self._stream_proxy else stream
                try:
                    async with asyncio.timeout(_MASTER_FETCH_TIMEOUT_S):
                        text = await self._playlists.text(proxied.url, dict(proxied.headers))
                except Exception as e:  # judged by its label instead
                    log.debug("measuring %s: master fetch failed: %s", host, e)
                else:
                    walk.masters[stream.url] = (proxied, text)
                    heights = master_heights(text)
                    renditions = subtitle_renditions(text, proxied.url)
            gone = await checking if checking is not None else frozenset()
        finally:
            if checking is not None and not checking.done():
                checking.cancel()
        if gone:
            # Never hand the player a file that isn't there, and don't let a
            # listed-but-missing track rank this source as subtitled.
            log.info("measuring %s: %d subtitle file(s) gone from their host", host, len(gone))
            cached = walk.masters.get(stream.url)
            if cached is not None:
                # _prepare plays the proxied copy kept with the master, so drop
                # the same tracks there (the proxy maps subtitles one to one).
                proxied, text = cached
                if len(proxied.subtitles) == len(stream.subtitles):
                    kept = tuple(
                        p for s, p in zip(stream.subtitles, proxied.subtitles)
                        if s.url not in gone
                    )
                    walk.masters[stream.url] = (replace(proxied, subtitles=kept), text)
                else:  # can't tell which is which: fetch the master again
                    del walk.masters[stream.url]
            stream = replace(
                stream, subtitles=tuple(s for s in stream.subtitles if s.url not in gone)
            )
        subs = [*stream.subtitles, *renditions]
        if heights:
            height = max(heights, key=lambda h: height_fit(h, target))
        else:
            height = quality_height(stream.quality)
        if height and stream.quality is Quality.UNKNOWN:
            stream = replace(stream, quality=quality_for_height(height))
        sfit = subtitle_fit(
            subs, self._settings().subtitle_language, dubbed=audio is Audio.DUB
        )
        walk.labels[stream.url] = _describe(height, sfit, self._settings().subtitle_language,
                                            dubbed=audio is Audio.DUB)
        return _Found(
            episode, stream, provider, host, height,
            height_fit(height, target), sfit, order,
            sticky=self._sticky(anime, provider, host) if anime is not None else 0,
        )

    def _check_subtitles(
        self, stream: Stream, audio: Audio
    ) -> "asyncio.Task[frozenset[str]] | None":
        """Start checking the external subtitle files that would decide this
        stream's subtitle score (dialogue tracks in the wanted language, best
        first); the task answers with the URLs whose host says they're gone.
        None when there is nothing to check or no probe that can."""
        check = getattr(self._probe, "subtitle_live", None)
        language = self._settings().subtitle_language
        if check is None or audio is Audio.DUB or not language:
            return None
        wanted = [
            s for s in prioritize_subtitles(stream.subtitles, language)
            if serves_language(s, language)
        ][:_SUBTITLES_CHECKED]
        if not wanted:
            return None
        headers = dict(stream.headers)

        async def one(url: str) -> str | None:
            try:
                async with asyncio.timeout(_SUBTITLE_CHECK_TIMEOUT_S):
                    live = await check(url, headers)
            except Exception as e:  # unknown is not gone: keep the track
                log.debug("subtitle check for %s failed: %r", url, e)
                return None
            log.debug("subtitle check: %s -> %s", url, "live" if live else "gone")
            return None if live else url

        async def run() -> frozenset[str]:
            found = await asyncio.gather(*(one(s.url) for s in wanted))
            return frozenset(u for u in found if u)

        return asyncio.create_task(run())

    async def _ref_tiers(
        self, anime: Anime, audio: Audio, refs
    ) -> AsyncGenerator[list["asyncio.Future[ProviderRef | None]"], None]:
        """Provider matches one tier at a time, each a future of the provider's
        ref (None when it doesn't carry the show) that may still be in flight,
        so a provider can be walked the moment its own match lands. A pinned
        source is its own single tier; a manager that can't tier (old/fake)
        resolves everything at once."""
        if refs is not None:
            yield [_settled(r) for r in refs]
            return
        memo = _RUN.get()
        if memo is not None and (memo.anime, memo.audio) != (_anime_key(anime), audio):
            memo = None
        if memo is not None:
            # Tiers an earlier episode of this run already asked for.
            for group in list(memo.tiers):
                yield list(group)
            if memo.tiers_done:
                return
        streaming = getattr(self._providers, "source_tier_matches", None)
        if streaming is not None:
            unowned: list[asyncio.Future] = []  # no run to hand them on to
            try:
                asked = frozenset(memo.asked) if memo is not None else frozenset()
                async with contextlib.aclosing(streaming(anime, audio, asked=asked)) as groups:
                    async for group in groups:
                        matches = [task for _name, task in group]
                        if memo is not None:
                            memo.asked.update(name for name, _task in group)
                            memo.tiers.append(matches)
                        else:
                            unowned += matches
                        yield matches
                if memo is not None:
                    memo.tiers_done = True
            finally:
                for match in unowned:
                    match.cancel()
            return
        tiers = getattr(self._providers, "source_tiers", None)
        if tiers is None:
            group = [_settled(r) for r in await self._providers.resolve_sources(anime, audio)]
            if memo is not None:
                memo.tiers.append(group)
                memo.tiers_done = True
            yield group
            return
        # A manager that matches a whole tier before answering: asking again
        # repeats the earlier tiers' searches, so drop what was already played.
        async with contextlib.aclosing(tiers(anime, audio)) as groups:
            async for found in groups:
                fresh = [r for r in found if memo is None or r.provider not in memo.asked]
                group = [_settled(r) for r in fresh]
                if memo is not None:
                    memo.asked.update(r.provider for r in fresh)
                    memo.tiers.append(group)
                yield group
            if memo is not None:
                memo.tiers_done = True

    async def _walk_ref(
        self, ref: ProviderRef, anime: Anime, episode_number: float, walk: _Walk,
        *, quiet: bool = False,
    ):
        """One provider's share of the walk: list episodes, find this one, ask
        for its hosts, resolve them. Every dead end is an attempt on ``walk``."""
        remembered = self._remembered(ref)
        try:
            episodes = await self._episodes_for(ref, anime.id)
            episode = _find_episode(episodes, episode_number)
            if episode is None and remembered:
                # Listed earlier in this run; the episode may have aired since.
                episodes = await self._episodes_for(ref, anime.id, fresh=True)
                episode = _find_episode(episodes, episode_number)
        except Exception as e:  # the walk goes on; this provider just can't say  # noqa: BLE001
            walk.list_failed.add(ref.provider)
            self._note(walk, ref.provider, None, "episodes_failed", _why(e), quiet=quiet)
            await self._charge(walk, ref.provider)
            return
        if episode is None:
            # A provider that simply doesn't carry the episode is healthy --
            # otherwise every niche title would trip every breaker.
            self._note(walk, ref.provider, None, "no_episode", quiet=quiet)
            return
        walk.listed.add(ref.provider)
        candidates = await self._providers.candidates_for(episode)
        if not candidates:
            # It claims the episode and offers nothing to play: that is the
            # provider being broken (anikoto after 13/09/2026), not a miss.
            self._note(walk, ref.provider, None, "no_candidates", quiet=quiet)
            await self._charge(walk, ref.provider)
            return
        resolved_any = False
        async with contextlib.aclosing(self._resolve_candidates(candidates)) as found:
            async for stream, host in found:
                resolved_any = True
                key = (stream.url, stream.audio_url)
                if key in walk.seen:
                    # Two hosts (or providers) that resolve to the same URL are
                    # one stream: playing it twice costs a full confirm window.
                    self._note(walk, ref.provider, host, "duplicate", quiet=quiet)
                    continue
                walk.seen.add(key)
                yield episode, stream, ref.provider, host
        if not resolved_any:
            hosts = ", ".join(dict.fromkeys(c.host for c in candidates))
            self._note(walk, ref.provider, None, "unresolved", hosts, quiet=quiet)
            await self._charge(walk, ref.provider)

    def _note(
        self, walk: _Walk, provider: str, host: str | None, outcome: str,
        detail: str = "", *, quiet: bool = False,
    ) -> None:
        """Record one step that went nowhere, and tell the UI the walk moved on.

        ``quiet`` records without a toast: while sources are being compared,
        a provider that lacks the episode is not the walk "trying next"."""
        attempt = PlaybackAttempt(provider, host, outcome, detail)
        walk.attempts.append(attempt)
        if quiet or outcome == "duplicate":
            return  # not worth a toast: nothing was lost
        if outcome == "start_timeout" and host:
            message = f"{host} didn't play, trying next…"
        else:
            message = f"{attempt.label()} — trying next…"
        self._emit(message, "attempt_failed", walk.episode)

    async def _charge(self, walk: _Walk, provider: str) -> None:
        """Count a failure against ``provider``'s breaker -- once per walk, so
        three dead hosts on one provider are one bad play, not three."""
        if not walk.record or provider == _LOCAL_PROVIDER or provider in walk.charged:
            return
        walk.charged.add(provider)
        await self._record_playback(provider, playable=False)

    async def _started(
        self, walk: _Walk, anime: Anime, episode_number: float, provider: str, host: str,
        label: str | None = None,
    ) -> None:
        """The player confirmed a first frame: the only thing that proves a
        provider can play, and so the only thing that credits it. ``label``
        says what was picked ("1080p · English subs")."""
        if provider != _LOCAL_PROVIDER:
            await self._record_playback(provider, playable=True)
            self._last_good[_anime_key(anime)] = (provider, host)
        suffix = f" — {label}" if label else ""
        self._emit(
            f"Playing episode {_ep_label(anime, episode_number)} from {host}{suffix}",
            "started", episode_number,
        )

    def _no_streams(
        self, anime: Anime, episode_number: float, audio: Audio, walk: _Walk,
        last_player_error: PlayerError | None = None, *, pinned: bool = False,
    ) -> NoStreamsFound:
        """The exception that ends a walk, with the reason and what was tried."""
        title = anime.title.preferred
        attempts = tuple(walk.attempts)
        # A pinned source was the user's own pick: "no dub" would send them back
        # to the picker they just came from.
        dub = audio is Audio.DUB and not pinned
        tried_local = any(a.provider == _LOCAL_PROVIDER for a in attempts)
        if not walk.matched and not tried_local:
            if dub:
                return NoDubAvailable(f"no English dub of {title!r} found", attempts=attempts)
            # "No provider has it" is a claim about every provider, so it may only
            # be made when every provider answered. A dropped connection used to
            # be reported as Attack on Titan not existing anywhere.
            silent = sorted(getattr(self._providers, "unreachable", ()))
            if silent:
                return NoStreamsFound(
                    f"couldn't find {title!r}: {', '.join(silent)} did not answer. "
                    "Check your connection, or try again in a minute",
                    reason="unreachable", attempts=attempts,
                )
            return NoStreamsFound(
                f"no provider has {title!r}", reason="no_match", attempts=attempts
            )
        if walk.matched and not walk.listed and not walk.list_failed:
            if dub:
                return NoDubAvailable(
                    f"no English dub of {title!r} has episode {episode_number:g}",
                    attempts=attempts,
                )
            return NoStreamsFound(
                f"{title!r} has no episode {episode_number:g} on "
                f"{', '.join(sorted(walk.matched))}",
                reason="no_episode", attempts=attempts,
            )
        message = (
            f"couldn't play {title!r} ep {episode_number:g} — "
            f"no source worked (your network may be blocking streaming hosts, "
            f"or the hosts are down)"
        )
        tried = NoStreamsFound(attempts=attempts).summary()
        if tried:
            message += f"; tried {tried}"
        if last_player_error:
            message += f"; last player error: {last_player_error}"
        return NoStreamsFound(message, reason="exhausted", attempts=attempts)

    async def _record_playback(self, provider: str, *, playable: bool) -> None:
        """Best-effort: a bookkeeping failure must never cost you the episode."""
        recorder = getattr(self._providers, "record_playback", None)
        if recorder is None:
            return
        try:
            await recorder(provider, playable=playable)
        except Exception as e:
            log.debug("recording playback health for %s failed: %s", provider, e)

    async def _local_candidate(self, anime: Anime, episode_number: float,
                               audio: Audio):
        """``(episode, stream, provider, host)`` for a downloaded copy of this
        episode, or None when there isn't one on disk.

        Shaped exactly like a resolved provider stream on purpose: the play loop,
        progress tracking, intro skipping and auto-next then need no idea that
        this one came from the filesystem.
        """
        path = None
        # The recorded path first: a download may have been written somewhere
        # the current naming rule would not put it.
        if self._downloads is not None:
            try:
                path = await self._downloads.local_episode(anime.id, episode_number)
            except Exception as e:
                # Never let a bookkeeping failure cost you the episode --
                # streaming still works, and that is the path this is trying to
                # save, not replace.
                log.debug("local download lookup failed: %s", e)
        # Then where the downloader would put it today. This is what the
        # download command itself checks, and it is the only one that finds
        # episodes fetched before any of this was recorded -- a `downloads` row
        # is not required to own a file.
        if path is None and self._local_path is not None:
            try:
                found = self._local_path(anime, episode_number)
                path = str(found) if found else None
            except Exception as e:
                log.debug("local path lookup failed: %s", e)
        if path is None:
            return None

        ref = ProviderRef(
            provider=_LOCAL_PROVIDER, anime_key=str(anime.id.anilist), audio=audio
        )
        episode = Episode(
            anime_id=anime.id, number=episode_number,
            provider_ref=ref, episode_key=path,
        )
        # MP4 is what the downloader writes; mpv opens a plain path either way.
        stream = Stream(url=path, kind=StreamKind.MP4)
        return episode, stream, _LOCAL_PROVIDER, "your download"

    async def _resolve_candidates(self, candidates: list[StreamCandidate]):
        """Resolve a provider's candidate hosts concurrently (bounded), yielding
        ``(stream, host)`` for each that produced a live stream.

        Best-ranked *finished* first: hosts race, and whichever has a usable
        stream is offered in the candidates' own preference order among those
        that are ready -- never held behind a slower host that ranks above it.
        (It used to await the tasks in candidate order, so one host that hung
        for its whole 10 s deadline delayed a perfectly good one behind it by
        10 s.) When a better-ranked host is still in flight as the first one
        finishes, it gets a short grace (``_RANK_GRACE_S``) before the ready
        one is taken.

        Tasks for hosts the consumer never reaches (it stopped at a working
        stream) are cancelled on close, so racing costs no orphaned work."""
        if not candidates:
            return
        sem = asyncio.Semaphore(_RESOLVE_CONCURRENCY)

        async def run(candidate: StreamCandidate) -> Stream | None:
            async with sem:
                return await self._resolve_one(candidate)

        tasks = [asyncio.create_task(run(c)) for c in candidates]
        rank = {task: i for i, task in enumerate(tasks)}
        pending: set[asyncio.Task] = set(tasks)
        ready: dict[int, Stream] = {}
        graced = False
        loop = asyncio.get_running_loop()

        def absorb(done: set[asyncio.Task]) -> None:
            for task in done:
                if task.cancelled() or task.exception() is not None:
                    continue  # _resolve_one swallows everything it can recover from
                stream = task.result()
                if stream is not None:
                    ready[rank[task]] = stream

        try:
            while True:
                if not ready:
                    if not pending:
                        return
                    done, pending = await asyncio.wait(
                        pending, return_when=asyncio.FIRST_COMPLETED
                    )
                    absorb(done)
                    continue
                if not graced:
                    graced = True
                    until = loop.time() + _RANK_GRACE_S
                    while pending and any(rank[t] < min(ready) for t in pending):
                        remaining = until - loop.time()
                        if remaining <= 0:
                            break
                        done, pending = await asyncio.wait(
                            pending, timeout=remaining,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        absorb(done)
                best = min(ready)
                yield ready.pop(best), candidates[best].host
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _resolve_one(self, candidate: StreamCandidate) -> Stream | None:
        """Resolve one embed candidate to a live, playable stream, or None.

        Resolving *and* pre-flighting share one deadline: the probe used to sit
        outside the timeout, so a host whose embed answered and whose CDN never
        did stalled the walk for as long as the probe client felt like."""
        try:
            async with asyncio.timeout(_RESOLVE_TIMEOUT_S):
                return await self._resolve_and_probe(candidate)
        except TimeoutError:
            # A blocked/dead host must not stall the walk — bound it and move on.
            log.debug("host %s timed out after %.0fs", candidate.host, _RESOLVE_TIMEOUT_S)
            return None

    async def _resolve_and_probe(self, candidate: StreamCandidate) -> Stream | None:
        for resolver in self._resolvers:
            if not resolver.handles(candidate):
                continue
            try:
                streams = await resolver.resolve(candidate)
            except (ResolverError, TimeoutError) as e:
                log.debug("resolver %s failed on %s: %s", resolver.name, candidate.host, e)
                continue
            except Exception as e:
                log.warning("resolver %s crashed on %s: %s", resolver.name, candidate.host, e)
                continue
            chosen = pick_stream(streams, self._quality)
            if chosen is None:
                continue
            if await self._is_live(chosen):
                return chosen
            log.debug("pre-flight: %s not serving media, skipping", candidate.host)
        return None

    async def _is_live(self, stream: Stream) -> bool:
        """Whether the stream's CDN is actually serving media. With no probe
        wired this is always True (the pre-cache behaviour). The probe only ever
        rejects on a definitive dead response, so a good stream is never dropped."""
        if self._probe is None:
            return True
        try:
            return await self._probe.is_live(stream)
        except Exception as e:  # a probe failure must never block playback
            log.debug("stream probe errored, assuming live: %s", e)
            return True

    async def _single_variant(
        self, stream: Stream, audio: Audio, *, master: str | None = None
    ) -> Stream:
        """Hand the player one video variant plus one audio track instead of a
        master playlist that carries separate audio renditions.

        Given such a master, mpv (through ffmpeg) opens and probes every
        variant and every audio rendition before the first frame. On megaplay
        (anikoto, hianime) that measured 13-46 s against the 25 s
        did-it-start window, so a stream that plays fine was killed and the walk
        ended in "no source worked". One variant plus its audio started in
        3.3 s. The zoko resolver already did this for its own masters; this
        does it for every other host, after the proxy rewrite, so obfuscated
        and XOR-encoded playlists are read already decoded.

        A master with audio muxed into the variants is pinned to one variant
        too. Handed the whole master, the player's adaptive logic picks the
        resolution -- VLC starts low and steps down whenever its bandwidth
        estimate dips, which is the "it switched to 360p" complaint -- so the
        variant the quality setting asks for is the only one it gets. (A muxed
        master that carries its own subtitle renditions is left whole: one
        variant alone would lose them. The players are told to hold the top
        bitrate in that case.)

        Best-effort: any failure returns the stream unchanged. ``master`` is the
        playlist text when it was already fetched while comparing sources.
        """
        if (
            self._playlists is None
            or stream.kind is not StreamKind.HLS
            or stream.audio_url
        ):
            return stream
        text = master
        if text is None:
            try:
                async with asyncio.timeout(_MASTER_FETCH_TIMEOUT_S):
                    text = await self._playlists.text(stream.url, dict(stream.headers))
            except Exception as e:  # never block playback on this
                log.debug("master fetch failed, playing it as-is: %s", e)
                return stream
        # Original-language audio for sub, English for dub. split_master falls
        # back to the playlist's DEFAULT rendition when the language is absent.
        prefer = "en" if audio is Audio.DUB else "ja"
        variants = split_master(text, stream.url, prefer_lang=prefer, include_muxed=True)
        chosen = pick_variant(variants, self._quality)
        if chosen is None:
            return stream
        log.debug(
            "pinned master to %s (%sp, %s b/s)%s", chosen.quality, chosen.height,
            chosen.bandwidth, " + separate audio" if chosen.audio_url else "",
        )
        return replace(
            stream, url=chosen.url, quality=chosen.quality, audio_url=chosen.audio_url
        )

    async def _augment_skips(
        self, stream: Stream, anime: Anime, episode_number: float
    ) -> Stream:
        """Fill intro/outro timestamps from the skip source when the resolved
        stream shipped none, so auto-skip works on every provider. The provider's
        own skip data always wins; a lookup miss leaves the stream untouched."""
        if stream.skip_times is not None:
            return stream
        skips = await self._lookup_skips(anime, episode_number)
        return replace(stream, skip_times=skips) if skips else stream

    async def _lookup_skips(self, anime: Anime, episode_number: float):
        """Intro/outro times from the skip source, or None. Best-effort."""
        if (
            self._skip_source is None
            or not (self._skip_intro or self._skip_outro)
            or anime.id.mal is None
        ):
            return None
        length = (anime.duration_min or 24) * 60
        try:
            return await self._skip_source.for_episode(
                anime.id.mal, episode_number, episode_length=length
            )
        except Exception as e:  # best-effort — never disturb playback
            log.debug("skip-times lookup errored: %s", e)
            return None

    async def play(
        self, anime: Anime, episode_number: float, *, audio: Audio = Audio.SUB
    ):
        """Resolve then launch the player. Returns a PlaybackHandle."""
        with self._session():
            resolved = await self.resolve(
                anime, episode_number, audio=audio, allow_local=True
            )
            title = _window_title(anime, episode_number)
            return await self._player.play(
                resolved.stream, title=title, start_s=resolved.resume_s
            )

    async def play_and_track(
        self, anime: Anime, episode_number: float, *, audio: Audio = Audio.SUB,
        source: SourceOption | None = None,
    ) -> None:
        """Play an episode (persisting progress + history), auto-skipping the
        intro/outro, and — when the episode plays out naturally — rolling on to
        the next one, until the season ends or the user quits mpv.

        ``source`` pins playback to one chosen provider entry (from the picker);
        otherwise it fans out across providers.
        """
        number = episode_number
        memo = _RunMemo(_anime_key(anime), audio)
        run = _RUN.set(memo)
        try:
            await self._play_run(anime, number, audio=audio, source=source)
        finally:
            _RUN.reset(run)
            memo.cancel()  # searches nobody waited for

    async def _play_run(
        self, anime: Anime, number: float, *, audio: Audio, source: SourceOption | None,
    ) -> None:
        with self._session():  # one player and one set of settings throughout
            player = self._player
            # A player that can keep its window open plays the run like a
            # playlist: one window from the first episode to the last, instead
            # of closing and reopening it between episodes.
            held = player.hold() if isinstance(player, SessionPlayer) \
                else contextlib.nullcontext()
            async with held:
                while True:
                    step = await self._play_episode(
                        anime, number, audio=audio, source=source)
                    if step == "next" or (
                        step == "eof" and self._auto_next and self._has_next(anime, number)
                    ):
                        number += 1
                    elif step == "prev":
                        number = _previous(number)
                    else:
                        break
                    lead = "Back to episode" if step == "prev" else "Next episode:"
                    self._emit(f"{lead} {_ep_label(anime, number)}", "next_episode", number)
                    await self._show(player, f"Loading episode {_ep_label(anime, number)}…")

    @staticmethod
    async def _show(player, text: str) -> None:
        """A line on the player's own screen, where it has one (best-effort)."""
        if isinstance(player, SessionPlayer):
            try:
                await player.show_message(text)
            except Exception as e:  # noqa: BLE001 -- cosmetic
                log.debug("player message failed: %s", e)

    def _can_go(self, anime: Anime, number: float, direction: str) -> bool:
        if direction == "next":
            return self._has_next(anime, number)
        return number >= 2

    async def _play_episode(
        self, anime: Anime, episode_number: float, *, audio: Audio,
        source: SourceOption | None = None,
    ) -> str | None:
        """Play one episode, trying each resolved stream until one actually
        plays (ani-cli-style "first working stream"). Returns what comes next:
        ``"eof"`` if it played out naturally to completion (the signal to
        auto-advance), ``"next"``/``"prev"`` if the user asked the player for
        another episode, else None.

        A stream that resolves but won't play (dead host, obfuscated CDN, a
        player that exits on a load error) is skipped and the next is tried,
        with a status line per attempt, so the terminal never just freezes.

        A provider is credited only when the player shows a first frame, and
        charged (once per walk) when a stream it offered never started. If
        *every* stream the player was handed simply never started, the best one
        gets one more try with a much longer window before giving up: a slow
        HLS start is indistinguishable from a dead one at 25 s.
        """
        progress = await self._library.get_progress(anime.id, episode_number)
        resume_s = progress.position_s if progress and not progress.completed else 0
        await self._library.save_anime(anime)

        refs = [source.ref()] if source else None
        walk = _Walk(episode=episode_number)
        title = _window_title(anime, episode_number)
        # The intro/outro lookup (a web request, about a second) runs while the
        # player starts; tracking picks it up whenever it lands.
        skips = asyncio.ensure_future(self._lookup_skips(anime, episode_number))
        try:
            return await self._play_episode_streams(
                anime, episode_number, audio=audio, source=source, refs=refs,
                walk=walk, title=title, resume_s=resume_s, skips=skips,
            )
        finally:
            skips.cancel()

    async def _play_episode_streams(
        self, anime: Anime, episode_number: float, *, audio: Audio,
        source: SourceOption | None, refs, walk: _Walk, title: str,
        resume_s: int, skips: asyncio.Future,
    ) -> str | None:
        tried = 0
        last_player_error: PlayerError | None = None
        # Outcomes of the streams the player was actually handed, and the first
        # (best-ranked) of them, kept ready for the last-resort retry.
        handed: list[str] = []
        best: tuple[str, str, Stream] | None = None
        player = self._player
        async with contextlib.aclosing(
            self._candidate_streams(
                anime, episode_number, audio, refs, allow_local=True, walk=walk
            )
        ) as streams:
            async for _episode, stream, provider, host in streams:
                tried += 1
                self._emit(
                    f"Episode {_ep_label(anime, episode_number)} — trying {host}…",
                    "status", episode_number,
                )
                if tried > 1:
                    await self._show(player, f"Episode {_ep_label(anime, episode_number)}"
                                             f" — trying {host}…")
                play_stream = await self._prepare(
                    stream, audio, anime, episode_number, walk=walk, with_skips=False
                )
                label = walk.labels.get(stream.url)
                if best is None:
                    best = (provider, host, play_stream)
                try:
                    handle = await player.play(
                        play_stream, title=title, start_s=resume_s
                    )
                except PlayerUnavailable:
                    raise  # no player at all: another stream won't help
                except PlayerError as e:  # the player gave up before playback started
                    log.debug("player failed on %s: %s", host, e)
                    last_player_error = e
                    handed.append("player_error")
                    self._note(walk, provider, host, "player_error", _why(e))
                    await self._charge(walk, provider)
                else:
                    played, last_event = await self._track(
                        handle, anime, episode_number, provider, play_stream,
                        on_started=lambda p=provider, h=host, lb=label: self._started(
                            walk, anime, episode_number, p, h, lb
                        ),
                        skips=skips,
                    )
                    if played:
                        return _next_step(last_event)
                    handed.append("start_timeout")
                    self._note(
                        walk, provider, host, "start_timeout",
                        f"no frame in {_CONFIRM_TIMEOUT_S:g}s",
                    )
                    await self._charge(walk, provider)
                if tried >= _MAX_STREAM_ATTEMPTS:
                    break

        if best is not None and handed and all(o == "start_timeout" for o in handed):
            provider, host, play_stream = best
            self._emit(
                f"Nothing started in time — giving {host} one more go "
                f"(up to {_LAST_RESORT_CONFIRM_S:g}s)…",
                "status", episode_number,
            )
            try:
                handle = await player.play(play_stream, title=title, start_s=resume_s)
            except PlayerUnavailable:
                raise
            except PlayerError as e:
                last_player_error = e
                self._note(walk, provider, host, "player_error", _why(e))
            else:
                played, last_event = await self._track(
                    handle, anime, episode_number, provider, play_stream,
                    confirm_timeout_s=_LAST_RESORT_CONFIRM_S,
                    on_started=lambda: self._started(walk, anime, episode_number, provider, host),
                    skips=skips,
                )
                if played:
                    return _next_step(last_event)
                self._note(
                    walk, provider, host, "start_timeout",
                    f"retried: still no frame in {_LAST_RESORT_CONFIRM_S:g}s",
                )

        raise self._no_streams(
            anime, episode_number, audio, walk, last_player_error,
            pinned=source is not None,
        )

    async def _prepare(
        self, stream: Stream, audio: Audio, anime: Anime, episode_number: float,
        *, walk: _Walk | None = None, with_skips: bool = True,
    ) -> Stream:
        """Everything done to a resolved stream between "found it" and "hand it
        to the player": proxy rewrite, HLS narrowing, intro/outro times, the
        subtitle language. A master already fetched while comparing sources is
        reused, with the proxied stream it was fetched through."""
        cached = walk.masters.pop(stream.url, None) if walk is not None else None
        if cached is not None:
            proxied, master = cached
            play_stream = replace(proxied, quality=stream.quality)
        else:
            master = None
            play_stream = self._stream_proxy.rewrite(stream) if self._stream_proxy else stream
        play_stream = await self._single_variant(play_stream, audio, master=master)
        if self._stream_proxy is not None:
            # The player is launched next; its first requests are these
            # playlists, so they are on their way before it asks.
            self._stream_proxy.warm(play_stream)
        if with_skips:
            play_stream = await self._augment_skips(play_stream, anime, episode_number)
        return replace(
            play_stream,
            preferred_subtitle_language=self._settings().subtitle_language,
        )

    async def _track(
        self, handle, anime, episode_number, provider, stream, *,
        confirm_timeout_s: float | None = None, on_started=None,
        skips: asyncio.Future | None = None,
    ):
        """Consume playback events: skip intro/outro, persist progress, and
        record history — but only once playback has actually started. Returns
        ``(played, last_event)`` where ``played`` means a positive position was
        ever seen.

        Until playback is confirmed, each event is awaited with a timeout: a
        host that connects but never actually delivers video (obfuscated CDN,
        stuck buffering) is abandoned instead of hanging the terminal.
        ``confirm_timeout_s`` overrides how long that wait is (the last-resort
        retry gives a slow start longer); ``on_started`` is awaited once, the
        moment the first frame is seen -- not when the episode ends, which may
        be half an hour (or never, if the user closes the app) later.
        ``skips`` is a lookup still in flight; its times apply once it lands,
        unless the stream brought its own.
        """
        lookup = skips
        skips = stream.skip_times
        last_saved = 0.0
        last_event = None
        played = False
        skipped_op = skipped_ed = False
        events = handle.events()
        try:
            while True:
                try:
                    timeout = None if played else (confirm_timeout_s or _CONFIRM_TIMEOUT_S)
                    ev = await asyncio.wait_for(events.__anext__(), timeout)
                except StopAsyncIteration:
                    break
                except (asyncio.TimeoutError, TimeoutError):
                    break  # never started playing → give up on this stream
                if not ev.eof and getattr(ev, "reason", None) in ("next", "prev"):
                    # The user asked the player for another episode.
                    if self._can_go(anime, episode_number, ev.reason):
                        last_event = ev
                        break
                    await self._show(self._player, "No next episode" if ev.reason == "next"
                                     else "No previous episode")
                    continue
                last_event = ev
                if skips is None and lookup is not None and lookup.done() \
                        and not lookup.cancelled() and lookup.exception() is None:
                    skips = lookup.result()
                if ev.position_s > 0 and not played:
                    played = True
                    if on_started is not None:
                        try:
                            await on_started()
                        except Exception as e:  # bookkeeping must not stop playback  # noqa: BLE001
                            log.debug("start hook failed: %s", e)
                now = time.monotonic()
                if played and (ev.eof or (now - last_saved) >= _SAVE_INTERVAL_S):
                    await self._save(anime, episode_number, ev)
                    last_saved = now
                if not skipped_op and self._skip_intro and skips and skips.op:
                    if skips.op.start_s <= ev.position_s < skips.op.end_s:
                        await handle.seek(skips.op.end_s)
                        skipped_op = True
                        self._emit("Skipped intro", "skip", episode_number)
                if not skipped_ed and self._skip_outro and skips and skips.ed:
                    if skips.ed.start_s <= ev.position_s < skips.ed.end_s:
                        await handle.seek(skips.ed.end_s)
                        skipped_ed = True
                        self._emit("Skipped outro", "skip", episode_number)
                if ev.eof:
                    break
        finally:
            with contextlib.suppress(Exception):
                await events.aclose()
            with contextlib.suppress(Exception):
                await handle.stop()  # ensure mpv is closed if we gave up
            if played and last_event is not None:
                await self._save(anime, episode_number, last_event)
                await self._library.add_history(
                    anime.id, episode_number,
                    provider=provider,
                    seconds_watched=max(last_event.position_s, 0),
                )
                if _is_complete(last_event):
                    self._emit(
                        f"Finished episode {_ep_label(anime, episode_number)}",
                        "completed", episode_number,
                    )
                    await self._sync_progress(anime, episode_number)
        return played, last_event

    async def _sync_progress(self, anime: Anime, episode_number: float) -> None:
        """Push a completed episode to the list tracker (AniList). Best-effort:
        a sync failure must never disrupt playback."""
        if self._tracker is None or anime.id.anilist is None:
            return
        try:
            await self._tracker.push(
                WatchProgress(
                    anime_id=anime.id,
                    episode=episode_number,
                    position_s=0,
                    duration_s=0,
                    updated_at=datetime.now(timezone.utc),
                    completed=True,
                ),
                total=anime.episode_count,
            )
            self._emit(
                f"Synced to {self._tracker.name}: episode {episode_number:g}",
                "sync", episode_number,
            )
        except Exception as e:  # pragma: no cover - network best-effort
            log.warning(
                "AniList progress sync failed; completed progress remains local: %s", e
            )
            if not self._tracker_push_warned:
                self._tracker_push_warned = True
                self._emit(
                    "AniList sync failed; progress is saved locally. Reconnect with "
                    "`anime auth login` if needed, then retry with `anime sync push`.",
                    "warning", episode_number,
                )

    def _has_next(self, anime: Anime, number: float) -> bool:
        # The airing schedule goes first, because it is the better authority and
        # sometimes the only one. For a show still airing, episode_count is
        # AniList's *planned* total, so it runs ahead of what has actually been
        # released — auto-next must stop at the last aired episode or finishing
        # the newest one rolls into an episode that does not exist yet. And for a
        # long-runner with no announced total AniList leaves `episodes` null, so
        # testing that first answered "no next episode" from episode 1 of One
        # Piece onwards: auto-next was silently off for the shows people binge.
        aired = anime.aired_through()
        if aired is not None:
            return number < aired
        # Nothing airing and no total: there is nothing to advance *into*, and
        # guessing would send the next play at an episode that isn't out.
        if anime.episode_count is None:
            return False
        return number < anime.episode_count

    async def available_episodes(
        self, anime: Anime, *, audio: Audio = Audio.SUB,
        source: SourceOption | None = None,
    ) -> list[float]:
        """Episode numbers actually available — for one chosen source, or the
        union across providers. For an airing series this is usually fewer than
        AniList's planned total, so the episode list stays honest."""
        # Nothing has aired, so nothing is available, whatever a source says:
        # an announced sequel's search lands on the season before it.
        if not anime.has_released():
            return []
        # Every usable provider, not just the first tier: an episode one of the
        # last providers carries is still an episode you can watch. Asked at
        # once -- each has its own deadline -- so more providers is not slower.
        refs = [source.ref()] if source else await self._providers.resolve_sources(anime, audio)
        lists = await asyncio.gather(*(self._episodes(ref, anime.id) for ref in refs))
        return sorted({episode.number for episodes in lists for episode in episodes})

    async def _save(self, anime: Anime, episode_number: float, ev) -> None:
        duration = max(ev.duration_s, 0)
        completed = duration > 0 and (ev.position_s / duration) >= _COMPLETE_FRACTION
        await self._library.save_progress(
            WatchProgress(
                anime_id=anime.id,
                episode=episode_number,
                position_s=max(ev.position_s, 0),
                duration_s=duration,
                updated_at=datetime.now(timezone.utc),
                completed=completed,
            )
        )

    async def _episodes_for(self, ref, anime_id, *, fresh: bool = False) -> list[Episode]:
        """A provider's episodes within its deadline; raises when it can't say.
        Within a run a list is fetched once (``fresh`` fetches it again)."""
        memo = _RUN.get()
        key = (ref.provider, ref.anime_key, ref.audio)
        if memo is not None and not fresh and key in memo.episodes:
            return memo.episodes[key]
        episodes = await self._providers.episodes_for(ref, anime_id)
        if memo is not None:
            memo.episodes[key] = list(episodes)
        return episodes

    def _remembered(self, ref) -> bool:
        memo = _RUN.get()
        return memo is not None and (ref.provider, ref.anime_key, ref.audio) in memo.episodes

    async def _episodes(self, ref, anime_id) -> list[Episode]:
        """Like :meth:`_episodes_for`, but a provider that can't say lists none."""
        try:
            return await self._episodes_for(ref, anime_id)
        except Exception as e:
            log.warning("provider %s episodes failed: %s", ref.provider, e)
            return []


def _why(error: BaseException) -> str:
    """A short, plain reason for an attempt's ``detail`` (never a traceback)."""
    text = str(error).strip().splitlines()[0] if str(error).strip() else ""
    return (text or type(error).__name__)[:120]


def _ep_label(anime: Anime, number: float) -> str:
    """"5/12" when the planned total is known, else "5" — so every status
    line and window title says where you are in the season."""
    total = anime.episode_count
    return f"{number:g}/{total}" if total else f"{number:g}"


def _window_title(anime: Anime, number: float) -> str:
    return f"{anime.title.preferred} - Episode {_ep_label(anime, number)}"


def _is_complete(ev) -> bool:
    """Whether a playback event crossed the completion threshold."""
    duration = max(getattr(ev, "duration_s", 0), 0)
    return duration > 0 and (ev.position_s / duration) >= _COMPLETE_FRACTION


def _find_episode(episodes: list[Episode], number: float) -> Episode | None:
    return next((e for e in episodes if e.number == number), None)


# Queued by a scout when a provider's search comes back (see _Scout._searched).
_SEARCHED = object()


def _settled(ref: "ProviderRef | None") -> "asyncio.Future[ProviderRef | None]":
    """A match that is already known, in the shape of one still in flight."""
    future: asyncio.Future[ProviderRef | None] = asyncio.get_running_loop().create_future()
    future.set_result(ref)
    return future


def _previous(number: float) -> float:
    """The episode before ``number``: 12 before 13, and 13 before 13.5."""
    return float(math.ceil(number) - 1)


def _next_step(ev) -> str | None:
    """What a played episode leads to: ``"eof"`` when it played out (auto-next
    may advance), ``"next"``/``"prev"`` when the user asked for it, else None."""
    reason = getattr(ev, "reason", None)
    if ev is not None and reason in ("next", "prev"):
        return reason
    return "eof" if _finished_naturally(ev) else None


def _finished_naturally(ev) -> bool:
    """True when the episode played to its end (mpv EOF) and was watched to
    completion — the gate for auto-advancing. A user quitting mpv early has
    reason != 'eof' (or an incomplete position), so it won't roll on."""
    if ev is None or not ev.eof:
        return False
    if getattr(ev, "reason", None) not in (None, "eof"):
        return False
    duration = max(ev.duration_s, 0)
    return duration > 0 and (ev.position_s / duration) >= _COMPLETE_FRACTION
