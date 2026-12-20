"""Parallel, deadline-bound read-ahead of HLS segments for the local proxy.

mpv's HLS demuxer asks for one segment at a time and waits for it. Through the
proxy that meant one upstream request at a time, so a single segment the CDN sat
on stopped the whole episode however much was already buffered behind it — and
mpv's ``--network-timeout`` does not apply to these requests, so it waited for as
long as the CDN did (91 s in one measured run). It also capped the download rate
at what one connection gets: on reanime's CDN that was well under the video's
own bitrate, so the buffer drained instead of filling.

This keeps a window of segments in flight ahead of the one mpv last asked for,
on several connections at once. A segment mpv is waiting on that is still not
done after ``hedge_after_s`` gets a second, parallel attempt, and every attempt
has a wall-clock deadline, so no one request can hold playback for long.

Nothing is fetched until mpv asks for a segment: playlists are registered as
they pass through the proxy (including ones fetched only to compare sources),
and a playlist nobody plays costs nothing.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

Fetch = Callable[[str, "dict | None"], tuple[int, bytes]]

# Six connections took reanime's CDN from 0.04 MiB/s (one at a time) to
# 0.65 MiB/s, past the ~0.5 MiB/s its 1080p video needs; hianime went from
# ~1.5 to ~6 MiB/s. More than this starts to look like abuse to a CDN.
WORKERS = 6
# Segments kept in flight or ready ahead of mpv: about 1.5-2 minutes of video.
# mpv itself is told to buffer the whole episode, so it drains this as fast as
# it fills, and the window just keeps moving until the episode is downloaded.
AHEAD = 24
HEDGE_AFTER_S = 8.0
MAX_ATTEMPTS = 4


@dataclass(eq=False)
class _Entry:
    url: str
    playlist: str
    index: int
    headers: dict | None
    done: threading.Event = field(default_factory=threading.Event)
    result: tuple[int, bytes] | None = None
    attempts: int = 0    # started so far
    running: int = 0     # in flight right now
    queued: bool = False  # handed to the read-ahead pool


class SegmentPrefetcher:
    """Fetches registered playlists' segments ahead of the player, in parallel."""

    def __init__(
        self,
        fetch: Fetch,
        *,
        workers: int = WORKERS,
        ahead: int = AHEAD,
        hedge_after_s: float = HEDGE_AFTER_S,
        max_attempts: int = MAX_ATTEMPTS,
    ) -> None:
        self._fetch = fetch
        self._ahead = ahead
        self._hedge_after_s = hedge_after_s
        self._max_attempts = max_attempts
        self._lock = threading.Lock()
        self._order: dict[str, list[str]] = {}            # playlist -> segment urls
        self._where: dict[str, tuple[str, int]] = {}      # segment url -> (playlist, index)
        self._entries: dict[str, _Entry] = {}
        self._pool = ThreadPoolExecutor(workers, thread_name_prefix="anime-sh-prefetch")
        self._closed = False

    # -- public API --------------------------------------------------------- #
    def register(self, playlist: str, segments: list[str]) -> None:
        """Remember a media playlist's segment order. Nothing is fetched yet."""
        if not segments:
            return
        with self._lock:
            self._order[playlist] = list(segments)
            for i, url in enumerate(segments):
                self._where[url] = (playlist, i)

    def get(self, url: str, headers: dict | None) -> tuple[int, bytes] | None:
        """The upstream ``(status, body)`` of a registered segment, or None for
        a URL that is not one (the caller fetches it itself).

        Asking for segment *i* moves that playlist's window to *i*: everything
        from *i* to *i + ahead* is started if it is not already, and anything
        left over from before a seek is dropped. Blocks until segment *i* is in
        -- or has failed every attempt, which comes back as a 502.
        """
        with self._lock:
            entry = self._move(url, headers)
            if entry is None:
                return None
        while not entry.done.wait(self._hedge_after_s):
            with self._lock:
                if self._closed:
                    return None
                # Still nothing: race a second request against the slow one
                # rather than wait on it. Never more than two at once.
                if entry.running < 2 and entry.attempts < self._max_attempts:
                    log.debug("prefetch: segment %d slow, hedging", entry.index)
                    self._start_now(entry)
        with self._lock:
            if self._entries.get(url) is entry:
                del self._entries[url]  # handed to mpv; it keeps its own copy
        return entry.result

    def touch(self, url: str, headers: dict | None) -> bool | None:
        """``get`` without the wait: move the window to this segment and start
        it, and say whether it is already in (None: not a registered segment).
        For a caller that fetches the segment itself, sharing the fetch."""
        with self._lock:
            entry = self._move(url, headers)
            return None if entry is None else entry.done.is_set()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            entries = list(self._entries.values())
            self._entries.clear()
            self._order.clear()
            self._where.clear()
        for e in entries:
            e.done.set()  # wake anyone waiting; they see _closed and return None
        self._pool.shutdown(wait=False, cancel_futures=True)

    # -- internals ---------------------------------------------------------- #
    def _move(self, url: str, headers: dict | None) -> _Entry | None:
        """Move the window to *url*'s segment. Caller holds the lock."""
        if self._closed or url not in self._where:
            return None
        playlist, index = self._where[url]
        self._evict(playlist, index)
        entry = self._entry(playlist, index, headers)
        if entry.attempts == 0 and entry.running == 0:
            self._start_now(entry)  # queued behind others: mpv is waiting now
        order = self._order[playlist]
        for j in range(index + 1, min(index + 1 + self._ahead, len(order))):
            nxt = self._entry(playlist, j, headers)
            if nxt.attempts == 0 and not nxt.queued:
                nxt.queued = True
                self._pool.submit(self._work, nxt, False)
        return entry

    def _entry(self, playlist: str, index: int, headers: dict | None) -> _Entry:
        url = self._order[playlist][index]
        entry = self._entries.get(url)
        if entry is None:
            entry = self._entries[url] = _Entry(url, playlist, index, headers)
        return entry

    def _evict(self, playlist: str, index: int) -> None:
        """Drop this playlist's segments behind *index* or past the window —
        what is left of the old window after a seek. In-flight attempts finish
        into an entry nobody holds, and are garbage."""
        hi = index + self._ahead
        for url, e in list(self._entries.items()):
            if e.playlist == playlist and not (index <= e.index <= hi):
                del self._entries[url]

    def _start_now(self, entry: _Entry) -> None:
        """Start an attempt on its own thread. The caller holds the lock.

        The attempt is counted here, before the thread exists. Counted by the
        thread instead, a queued read-ahead task for the same segment could run
        first, still see it unstarted, and fetch it too: the CDN was asked
        twice for the segment mpv was waiting on.
        """
        entry.attempts += 1
        entry.running += 1
        threading.Thread(
            target=self._work, args=(entry, True), daemon=True,
            name="anime-sh-prefetch-urgent",
        ).start()

    def _work(self, entry: _Entry, claimed: bool) -> None:
        """Run attempts for *entry* until one lands or they are used up.

        ``claimed``: ``_start_now`` already counted the first attempt (a hedge
        or an urgent start). A queued read-ahead task, which claims nothing,
        does nothing if it finds the segment already started or no longer
        wanted.
        """
        first = True
        while True:
            with self._lock:
                if first and claimed:
                    if self._closed or entry.done.is_set():
                        entry.running -= 1
                        return
                else:
                    if self._closed or entry.done.is_set():
                        return
                    if first and (
                        entry.attempts > 0 or self._entries.get(entry.url) is not entry
                    ):
                        return
                    if entry.attempts >= self._max_attempts:
                        return
                    entry.attempts += 1
                    entry.running += 1
            first = False
            try:
                result: tuple[int, bytes] | None = self._fetch(entry.url, entry.headers)
            except Exception as e:  # noqa: BLE001 -- timeout, reset, deadline...
                log.debug("prefetch: segment %d attempt %d failed: %s",
                          entry.index, entry.attempts, e)
                result = None
            with self._lock:
                entry.running -= 1
                if entry.done.is_set():
                    return
                # A 4xx will say the same thing again; a 5xx, a 429 or a dead
                # connection may not.
                if result is not None and result[0] < 500 and result[0] != 429:
                    entry.result = result
                    entry.done.set()
                    return
                if entry.attempts >= self._max_attempts and entry.running == 0:
                    entry.result = result if result is not None else (502, b"")
                    entry.done.set()
                    return
                if entry.attempts >= self._max_attempts:
                    return  # another attempt is still running; it decides
