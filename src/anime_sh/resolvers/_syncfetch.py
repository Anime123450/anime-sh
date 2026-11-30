"""Blocking ``fetch(url, headers) -> (status, text)`` for the decryptors.

The crypto modules are synchronous pure functions over a fetch callback (that is
what keeps them testable from fixtures); resolvers run them in a worker thread.

A thread cannot be cancelled, and the app gives a resolve ~10 s, so the fetch
carries its own budget: every call is capped at ``FETCH_TIMEOUT_S`` and, inside
``fetch_budget(total)``, at whatever is left of the total. A resolver that is
cancelled by the app therefore leaves a thread that ends within seconds, not 25.
"""

from __future__ import annotations

import contextlib
import contextvars
import time
import urllib.error
import urllib.request
from collections.abc import Iterator

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:150.0) Gecko/20100101 Firefox/150.0"

FETCH_TIMEOUT_S = 8.0
# Whole-resolve ceiling for the chained fetches (page, api, player JS …).
RESOLVE_BUDGET_S = 8.0

_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "syncfetch_deadline", default=None
)


@contextlib.contextmanager
def fetch_budget(total_s: float = RESOLVE_BUDGET_S) -> Iterator[None]:
    """Cap every :func:`urllib_fetch` made under this block (and in threads
    started from it with ``asyncio.to_thread``, which copies the context) to a
    shared total."""
    token = _deadline.set(time.monotonic() + total_s)
    try:
        yield
    finally:
        _deadline.reset(token)


def _timeout() -> float:
    deadline = _deadline.get()
    if deadline is None:
        return FETCH_TIMEOUT_S
    left = deadline - time.monotonic()
    if left <= 0.05:
        raise TimeoutError("resolve time budget exhausted")
    return min(FETCH_TIMEOUT_S, left)


def urllib_fetch(url: str, headers: dict) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
