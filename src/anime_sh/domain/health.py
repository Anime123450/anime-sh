"""Circuit breaker — pure, I/O-free decision logic over ProviderHealth.

A provider that fails ``threshold`` times in a row trips OPEN for ``cooldown``
seconds; the manager stops calling it and stops paying its timeout. Once the
cooldown elapses, one *half-open* probe is allowed (derived from OPEN + elapsed
time, not a stored state): if it succeeds the breaker closes, otherwise it
re-opens. This is what delivers "the user never thinks about providers" — a dead
site is skipped instead of slowing every search.

Two kinds of evidence feed it, and they are deliberately not equal:

* **Playback** (a first frame confirmed, or a stream that never started) is the
  evidence that matters: ``record_success`` / ``record_failure``. A confirmed
  first frame is the only thing that wipes the failure counter.
* **Matching** (the title search every play starts with) only says the site
  answers. ``record_match_ok`` never erases playback failures -- a provider
  that answers searches instantly and plays nothing must still trip -- it only
  closes an open breaker, as the half-open probe it is. ``record_timeout`` is
  weaker evidence than an error: see its docstring.

There is no schema for any of this beyond ``(state, consecutive_failures,
opened_at)``, so the "one timeout seen" mark lives in ``opened_at`` while the
breaker is CLOSED (an open breaker's ``opened_at`` is its trip time; a closed
one has no use for the column).

Kept pure so it is trivially unit-testable and deterministic.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from .models import BreakerState, ProviderHealth


class CircuitBreaker:
    def __init__(self, *, threshold: int = 3, cooldown_s: float = 600.0) -> None:
        self._threshold = threshold
        self._cooldown = timedelta(seconds=cooldown_s)

    def should_attempt(self, health: ProviderHealth, now: datetime) -> bool:
        """Whether to call this provider now. Closed → yes; open → only once the
        cooldown has elapsed (the half-open probe)."""
        if health.state is BreakerState.CLOSED:
            return True
        if health.opened_at is None:
            return True
        return (now - health.opened_at) >= self._cooldown

    def is_probe(self, health: ProviderHealth, now: datetime) -> bool:
        """True when this attempt is a half-open probe of an open breaker."""
        return health.state is BreakerState.OPEN and self.should_attempt(health, now)

    def record_success(self, health: ProviderHealth, now: datetime) -> ProviderHealth:
        """The provider *played* something: forget every failure. Only playback
        should call this -- a search answering says nothing about whether the
        provider can play anything (see :meth:`record_match_ok`)."""
        return ProviderHealth(
            provider=health.provider,
            state=BreakerState.CLOSED,
            consecutive_failures=0,
            opened_at=None,
        )

    def record_match_ok(self, health: ProviderHealth, now: datetime) -> ProviderHealth:
        """The provider answered a title search without an error.

        Unlike :meth:`record_success` this keeps the failure counter: a provider
        that matches instantly and then never starts a stream used to have its
        playback failures erased by the very next search, so it never tripped
        (anikoto, 2026-09). What a good match *does* do is close an open breaker
        -- the half-open probe succeeded -- leaving it one failure short of
        re-opening, so a provider that still cannot play is parked again by its
        next failure rather than after three more.
        """
        if health.state is BreakerState.OPEN:
            return ProviderHealth(
                provider=health.provider,
                state=BreakerState.CLOSED,
                consecutive_failures=min(health.consecutive_failures, self._threshold - 1),
                opened_at=None,
            )
        if health.opened_at is not None:  # an answer ends a run of timeouts
            return replace(health, opened_at=None)
        return health

    def record_timeout(self, health: ProviderHealth, now: datetime) -> ProviderHealth:
        """A search timed out. Counts as half a failure: the first timeout is
        only remembered, the second inside the cooldown window counts as one.

        A cold-start site (first request after hours of idle takes 6 s) used to
        be tripped for 600 s by three slow searches in a row, while the same
        site was fine on the fourth. Two timeouts in a row is a pattern; one is
        weather. A probe of an open breaker that times out re-opens it at once.
        """
        if health.state is BreakerState.OPEN:
            return self.record_failure(health, now)
        first = health.opened_at
        if first is not None and (now - first) < self._cooldown:
            return self.record_failure(replace(health, opened_at=None), now)
        return replace(health, opened_at=now)

    def record_failure(self, health: ProviderHealth, now: datetime) -> ProviderHealth:
        failures = health.consecutive_failures + 1
        if failures >= self._threshold:
            return ProviderHealth(
                provider=health.provider,
                state=BreakerState.OPEN,
                consecutive_failures=failures,
                opened_at=now,
            )
        return ProviderHealth(
            provider=health.provider,
            state=health.state,
            consecutive_failures=failures,
            # A closed breaker's opened_at is the "one timeout seen" mark; a
            # real failure supersedes it.
            opened_at=health.opened_at if health.state is BreakerState.OPEN else None,
        )

    def status(self, health: ProviderHealth, now: datetime) -> str:
        """Human/UX-facing state including the derived half-open probe."""
        if health.state is BreakerState.CLOSED:
            return "closed"
        return "half-open" if self.should_attempt(health, now) else "open"

    def rank(self, health: ProviderHealth, now: datetime) -> int:
        """Ordering key (lower = try first): healthy providers before probes
        before still-open ones."""
        status = self.status(health, now)
        return {"closed": 0, "half-open": 1, "open": 2}[status]
