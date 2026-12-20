"""Fetching a segment as parallel byte ranges, for CDNs that cap each connection.

anizone's CDNs hand one connection 30-100 KB/s -- about a 1080p video's own
bitrate -- but many connections together much more (measured: 1 -> 72 KB/s,
8 -> 343, 16 -> 776). So a segment is fetched as a first range, whose
Content-Range gives the full size, plus the rest in pieces on a shared set of
connections.

Two things keep the segment mpv is waiting on from queueing behind read-ahead:
its pieces are taken first (a read-ahead segment that mpv starts waiting on
moves up), and read-ahead never holds the last few connections, so those
pieces start at once instead of after whatever is running. And mpv does not
wait for the whole segment: ``open()`` hands its pieces over in order as they
land, so the first bytes go out as soon as the first range is in.
"""

from __future__ import annotations

import itertools
import re
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass, field
from typing import Any

import httpx

_CONTENT_RANGE_RE = re.compile(r"bytes 0-(\d+)/(\d+)")
# A piece is dropped after this long and the rest of it asked for again on
# another connection, keeping what came in: one stalled connection held mpv's
# first segment for 14 s. A piece is ~4 s at the slowest rate seen (30 KB/s).
_PIECE_ATTEMPTS = 4


class _Slow(Exception):
    """A connection that has not finished its range in time."""


@dataclass(eq=False)
class _Task:
    key: Callable[[], tuple]
    seq: int
    fut: Future
    fn: Callable[..., Any]
    args: tuple


class PriorityPool:
    """Worker threads that run the queued task whose key is lowest right now.

    Keys are callables, read each time a worker picks, so a task's rank can
    change while it waits. A key whose first element is 0 is urgent; anything
    else is background and may hold at most ``workers - reserve`` threads, so
    urgent work never waits for background work to finish. ``close()`` cancels
    whatever has not started.
    """

    def __init__(self, workers: int, name: str, *, reserve: int = 0) -> None:
        self._workers = workers
        self._background_max = max(1, workers - reserve)
        self._name = name
        self._queue: list[_Task] = []
        self._seq = itertools.count()
        self._cv = threading.Condition()
        self._threads = 0
        self._idle = 0
        self._background = 0
        self._closed = False

    def submit(self, key: Callable[[], tuple], fn: Callable[..., Any], *args: Any) -> Future:
        fut: Future = Future()
        with self._cv:
            if self._closed:
                fut.cancel()
                return fut
            self._queue.append(_Task(key, next(self._seq), fut, fn, args))
            if self._idle < len(self._queue) and self._threads < self._workers:
                self._threads += 1
                threading.Thread(target=self._run, daemon=True, name=self._name).start()
            self._cv.notify_all()
        return fut

    def poke(self) -> None:
        """A key changed: let idle workers look again."""
        with self._cv:
            self._cv.notify_all()

    def close(self) -> None:
        with self._cv:
            self._closed = True
            pending, self._queue = self._queue, []
            self._cv.notify_all()
        for task in pending:
            task.fut.cancel()

    def _pick(self) -> tuple[_Task, bool] | None:
        """The next task to run and whether it is background. Caller holds the lock."""
        self._queue = [t for t in self._queue if not t.fut.cancelled()]
        if not self._queue:
            return None
        best = min(self._queue, key=lambda t: (t.key(), t.seq))
        background = best.key()[0] != 0
        if background and self._background >= self._background_max:
            return None  # the rest are kept for urgent work
        self._queue.remove(best)
        if background:
            self._background += 1
        return best, background

    def _run(self) -> None:
        while True:
            with self._cv:
                while True:
                    if self._closed:
                        self._threads -= 1
                        return
                    picked = self._pick()
                    if picked is not None:
                        break
                    self._idle += 1
                    self._cv.wait()
                    self._idle -= 1
            task, background = picked
            try:
                if task.fut.set_running_or_notify_cancel():
                    try:
                        task.fut.set_result(task.fn(*task.args))
                    except BaseException as exc:  # noqa: BLE001 -- handed to the waiter
                        task.fut.set_exception(exc)
            finally:
                if background:
                    with self._cv:
                        self._background -= 1
                        self._cv.notify_all()


@dataclass(eq=False)
class _Job:
    """One segment being fetched, shared by everyone who wants it."""

    url: str
    headers: dict
    seq: int
    urgent: bool = False
    sized: threading.Event = field(default_factory=threading.Event)
    status: int = 0
    length: int = 0
    parts: list[Future] = field(default_factory=list)
    users: int = 0
    failed: bool = False

    def key(self) -> tuple:
        return (0 if self.urgent else 1, self.seq)


class RangedSegment:
    """A segment from ``RangedFetcher.open``: its status and length once the
    first range is back, then its bytes in order as each piece lands."""

    def __init__(self, fetcher: RangedFetcher, job: _Job, deadline: float) -> None:
        self._fetcher = fetcher
        self._job = job
        self._deadline = deadline
        self._open = True

    @property
    def status(self) -> int:
        return self._job.status

    @property
    def length(self) -> int:
        return self._job.length

    def parts(self) -> Iterator[bytes]:
        for fut in self._job.parts:
            try:
                yield fut.result(timeout=max(0.0, self._deadline - time.monotonic()))
            except FuturesTimeout:
                raise TimeoutError("segment not done before its deadline") from None
            except BaseException:
                self._job.failed = True
                raise

    def close(self) -> None:
        if self._open:
            self._open = False
            self._fetcher._leave(self._job)

    def __enter__(self) -> RangedSegment:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class RangedFetcher:
    """Fetches segments as parallel byte ranges on a shared set of connections."""

    def __init__(
        self,
        client: Callable[[], httpx.Client],
        *,
        connections: int,
        reserve: int,
        piece: int,
        piece_deadline_s: float,
        connect_timeout_s: float,
    ) -> None:
        self._client = client
        self._piece = piece
        self._deadline_s = piece_deadline_s
        # No read may stall past the piece's own deadline either.
        self._timeout = httpx.Timeout(piece_deadline_s, connect=connect_timeout_s)
        self._pool = PriorityPool(connections, "anime-sh-range", reserve=reserve)
        self._jobs: dict[str, _Job] = {}
        self._lock = threading.Lock()
        self._seq = itertools.count()
        self._closed = False

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._jobs.clear()
        self._pool.close()

    def fetch(self, url: str, headers: dict | None, deadline: float) -> tuple[int, bytes]:
        """The whole segment as ``(status, body)``, for the read-ahead. Raises
        when a piece fails every attempt or ``deadline`` passes."""
        with self.open(url, headers, deadline, urgent=False) as seg:
            return seg.status, b"".join(seg.parts())

    def open(
        self, url: str, headers: dict | None, deadline: float, *, urgent: bool = True
    ) -> RangedSegment:
        """The segment, once its first range has answered. ``urgent``: mpv is
        waiting on it, so its pieces go before any read-ahead. A fetch of the
        same URL already under way is joined, not repeated. A server that
        ignores Range answers the first request with the whole body, which
        comes back as one part. Close the result when done with it."""
        job = self._join(url, headers, urgent)
        seg = RangedSegment(self, job, deadline)
        if not job.sized.wait(max(0.0, deadline - time.monotonic())):
            seg.close()
            raise TimeoutError("segment not started before its deadline")
        head = job.parts[0]
        exc = head.exception() if head.done() else None
        if exc is not None:  # the first range itself failed: nothing to relay
            seg.close()
            raise exc
        return seg

    # -- internals ---------------------------------------------------------- #
    def _join(self, url: str, headers: dict | None, urgent: bool) -> _Job:
        with self._lock:
            if self._closed:
                raise OSError("proxy stopped")
            job = self._jobs.get(url)
            if job is None or job.failed:
                # httpx decodes gzip on the way in: byte ranges of an encoded
                # body would not line up, so ask for the bytes as stored.
                h = {**(headers or {}), "Accept-Encoding": "identity"}
                job = self._jobs[url] = _Job(url, h, next(self._seq), urgent=urgent)
                threading.Thread(
                    target=self._start, args=(job,), daemon=True, name="anime-sh-range-head"
                ).start()
            elif urgent and not job.urgent:
                job.urgent = True
                self._pool.poke()
            job.users += 1
            return job

    def _leave(self, job: _Job) -> None:
        with self._lock:
            job.users -= 1
            if job.users > 0:
                return
            if self._jobs.get(job.url) is job:
                del self._jobs[job.url]
        for fut in job.parts:
            fut.cancel()  # nobody wants it any more: free the queued pieces

    def _start(self, job: _Job) -> None:
        head: Future = Future()
        head.set_running_or_notify_cancel()
        job.parts = [head]
        try:
            client = self._client()
            got = bytearray()
            t_end = time.monotonic() + self._deadline_s
            sizeless = False
            try:
                with client.stream(
                    "GET", job.url,
                    headers={**job.headers, "Range": f"bytes=0-{self._piece - 1}"},
                    timeout=self._timeout,
                ) as resp:
                    m = _CONTENT_RANGE_RE.fullmatch(resp.headers.get("Content-Range", ""))
                    if resp.status_code == 206 and m is None:
                        # A part with no total ("bytes 0-131071/*") cannot be
                        # split up, and relayed as the segment it would cut it
                        # short: hang up on it and ask for the whole thing.
                        sizeless = True
                    elif resp.status_code != 206:
                        body = resp.read()
                        job.status, job.length = resp.status_code, len(body)
                        head.set_result(body)
                        return
                    else:
                        first_end, total = int(m.group(1)), int(m.group(2))
                        job.status, job.length = 200, total
                        job.parts = [head] + [
                            self._pool.submit(
                                lambda lo=lo: (*job.key(), lo), self._get_piece, client, job, lo,
                                min(total, lo + self._piece) - 1,
                            )
                            for lo in range(first_end + 1, total, self._piece)
                        ]
                        job.sized.set()
                        self._take(resp, got, first_end + 1, t_end)
            except (httpx.TransportError, _Slow):
                if not job.sized.is_set():
                    raise  # not even sized: the caller retries the whole segment
                # Sized, then stalled: the rest of the head on a fresh request.
                got = bytearray(self._fill(client, job, 0, first_end, got))
            if sizeless:
                whole = client.get(job.url, headers=job.headers, timeout=self._timeout)
                job.status, job.length = whole.status_code, len(whole.content)
                head.set_result(whole.content)
                return
            if len(got) != first_end + 1:
                raise OSError(f"range 0-{first_end}: {len(got)} bytes")
            head.set_result(bytes(got))
        except BaseException as exc:  # noqa: BLE001 -- handed to whoever reads the part
            job.failed = True
            if not head.done():
                head.set_exception(exc)
        finally:
            job.sized.set()

    def _get_piece(self, client: httpx.Client, job: _Job, lo: int, hi: int) -> bytes:
        return self._fill(client, job, lo, hi, bytearray())

    def _fill(
        self, client: httpx.Client, job: _Job, lo: int, hi: int, got: bytearray
    ) -> bytes:
        """Bytes lo..hi, ``got`` already holding the first of them. A request
        that stalls, crawls past the piece deadline or drops is replaced by one
        for what is still missing."""
        want = hi - lo + 1
        err: BaseException | None = None
        for _ in range(_PIECE_ATTEMPTS):
            if len(got) >= want or job.users <= 0 or job.failed:
                break
            start = lo + len(got)
            t_end = time.monotonic() + self._deadline_s
            try:
                with client.stream(
                    "GET", job.url, headers={**job.headers, "Range": f"bytes={start}-{hi}"},
                    timeout=self._timeout,
                ) as resp:
                    if resp.status_code != 206:
                        err = OSError(f"range {start}-{hi}: HTTP {resp.status_code}")
                        if resp.status_code < 500:
                            break  # the server said no; asking again will not change it
                        continue
                    self._take(resp, got, want, t_end)
            except (httpx.TransportError, _Slow) as e:
                err = e
        if len(got) == want:
            return bytes(got)
        job.failed = True
        if err is None:
            err = OSError(f"range {lo}-{hi}: {len(got)} of {want} bytes")
        raise err

    @staticmethod
    def _take(resp: httpx.Response, got: bytearray, want: int, t_end: float) -> None:
        """Read *resp* into *got* up to *want* bytes; _Slow once past *t_end*."""
        for chunk in resp.iter_bytes():
            got += chunk
            if len(got) > want:
                raise OSError(f"range answered with more than the {want} bytes asked for")
            if len(got) < want and time.monotonic() > t_end:
                raise _Slow()
