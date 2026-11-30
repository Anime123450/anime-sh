"""Circuit breaker: pure state-machine logic + persisted health round-trip +
ProviderManager gating/ordering/recording."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from anime_sh.app.providers import ProviderManager
from anime_sh.domain.health import CircuitBreaker
from anime_sh.domain.models import Audio, BreakerState, ProviderHealth
from anime_sh.infra.db.database import Database
from anime_sh.infra.db.health import SqliteHealthStore

from .fakes import FakeProvider, make_anime

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


# -- pure state machine ----------------------------------------------------- #
def test_closed_attempts_and_stays_closed_on_success():
    b = CircuitBreaker(threshold=3)
    h = ProviderHealth(provider="p")
    assert b.should_attempt(h, NOW)
    h2 = b.record_success(h, NOW)
    assert h2.state is BreakerState.CLOSED and h2.consecutive_failures == 0


def test_trips_open_after_threshold():
    b = CircuitBreaker(threshold=3)
    h = ProviderHealth(provider="p")
    for _ in range(2):
        h = b.record_failure(h, NOW)
        assert h.state is BreakerState.CLOSED
    h = b.record_failure(h, NOW)
    assert h.state is BreakerState.OPEN
    assert h.opened_at == NOW
    assert not b.should_attempt(h, NOW)  # cooling down


def test_open_allows_probe_after_cooldown():
    b = CircuitBreaker(threshold=1, cooldown_s=600)
    h = b.record_failure(ProviderHealth(provider="p"), NOW)
    assert h.state is BreakerState.OPEN
    assert not b.should_attempt(h, NOW + timedelta(seconds=300))
    later = NOW + timedelta(seconds=601)
    assert b.should_attempt(h, later)  # half-open probe
    assert b.is_probe(h, later)
    assert b.status(h, later) == "half-open"
    # a successful probe closes it
    assert b.record_success(h, later).state is BreakerState.CLOSED


def test_rank_orders_healthy_first():
    b = CircuitBreaker(threshold=1, cooldown_s=600)
    closed = ProviderHealth(provider="a")
    open_h = b.record_failure(ProviderHealth(provider="b"), NOW)
    assert b.rank(closed, NOW) < b.rank(open_h, NOW)


# -- persistence ------------------------------------------------------------ #
@pytest.fixture
async def store(tmp_path: Path):
    db = Database(tmp_path / "anime.db", migrations_dir="migrations")
    await db.connect()
    yield SqliteHealthStore(db)
    await db.close()


async def test_health_round_trip(store):
    assert await store.get("allanime") is None
    h = ProviderHealth("allanime", BreakerState.OPEN, 4, NOW)
    await store.save(h)
    got = await store.get("allanime")
    assert got == h
    # upsert
    await store.save(ProviderHealth("allanime"))
    assert (await store.get("allanime")).state is BreakerState.CLOSED


# -- manager integration ---------------------------------------------------- #
class MemHealthStore:
    def __init__(self):
        self.data: dict[str, ProviderHealth] = {}
        self.saves = 0

    async def get(self, provider):
        return self.data.get(provider)

    async def save(self, health):
        self.data[health.provider] = health
        self.saves += 1

    async def all(self):
        return list(self.data.values())


async def test_manager_records_failure_and_opens_after_threshold():
    store = MemHealthStore()
    provider = FakeProvider("boom", priority=10, raise_on="match")
    mgr = ProviderManager(
        [provider], match_timeout_s=1, health_store=store,
        breaker=CircuitBreaker(threshold=2),
    )
    await mgr.resolve_sources(make_anime())  # failure 1
    assert store.data["boom"].state is BreakerState.CLOSED
    await mgr.resolve_sources(make_anime())  # failure 2 -> open
    assert store.data["boom"].state is BreakerState.OPEN


async def test_manager_skips_open_provider():
    store = MemHealthStore()
    # Pre-open the breaker within cooldown.
    store.data["dead"] = ProviderHealth(
        "dead", BreakerState.OPEN, 5,
        datetime.now(timezone.utc),
    )
    dead = FakeProvider("dead", priority=20, raise_on="match")
    alive = FakeProvider("alive", priority=10)
    mgr = ProviderManager([dead, alive], match_timeout_s=1, health_store=store)
    refs = await mgr.resolve_sources(make_anime())
    # 'dead' is skipped entirely; only 'alive' contributes.
    assert [r.provider for r in refs] == ["alive"]
    assert "match" not in dead.calls  # never called


# -- every breaker open at once --------------------------------------------- #
# Skipping a dead provider is only a win because another one is still standing.
# When all of them are open there is nothing left to fall back to, so skipping
# buys nothing and costs the search entirely: `resolve_sources` returned [] for
# the whole cooldown without making a single request. The usual cause is not
# that every anime site died at the same moment — it is the user's own
# connection dropping for a minute, which fails every provider together.
async def test_all_breakers_open_still_probes_rather_than_giving_up():
    store = MemHealthStore()
    just_now = datetime.now(timezone.utc)
    for name in ("a", "b"):
        store.data[name] = ProviderHealth(name, BreakerState.OPEN, 5, just_now)
    # Both are fine now — the outage was the connection, and it is back.
    a = FakeProvider("a", priority=20)
    b = FakeProvider("b", priority=10)
    mgr = ProviderManager([a, b], match_timeout_s=1, health_store=store)
    refs = await mgr.resolve_sources(make_anime())
    assert [r.provider for r in refs] == ["a", "b"], "gave up without trying"


async def test_a_successful_forced_probe_closes_the_breakers():
    """Otherwise the app stays dead for the rest of the cooldown anyway."""
    store = MemHealthStore()
    store.data["a"] = ProviderHealth("a", BreakerState.OPEN, 5, datetime.now(timezone.utc))
    mgr = ProviderManager([FakeProvider("a")], match_timeout_s=1, health_store=store)
    await mgr.resolve_sources(make_anime())
    assert store.data["a"].state is BreakerState.CLOSED


async def test_one_healthy_provider_is_enough_to_keep_skipping_the_open_one():
    """The fallback must not become a way for dead providers to sneak back in
    on every search — that would undo the breaker."""
    store = MemHealthStore()
    store.data["dead"] = ProviderHealth(
        "dead", BreakerState.OPEN, 5, datetime.now(timezone.utc)
    )
    dead = FakeProvider("dead", priority=20, raise_on="match")
    alive = FakeProvider("alive", priority=10)
    mgr = ProviderManager([dead, alive], match_timeout_s=1, health_store=store)
    await mgr.resolve_sources(make_anime())
    assert "match" not in dead.calls


async def test_a_match_success_does_not_reset_playback_failures():
    """Matching only says the site answers. Resetting the counter on it meant a
    provider that matched instantly and never played anything had its failures
    erased by the next search, so it never tripped (anikoto, 2026-09)."""
    store = MemHealthStore()
    store.data["p"] = ProviderHealth("p", BreakerState.CLOSED, 2, None)
    mgr = ProviderManager([FakeProvider("p")], health_store=store)
    await mgr.resolve_sources(make_anime())
    assert store.data["p"].consecutive_failures == 2


async def test_a_confirmed_playback_resets_failures():
    store = MemHealthStore()
    store.data["p"] = ProviderHealth("p", BreakerState.CLOSED, 2, None)
    mgr = ProviderManager([FakeProvider("p")], health_store=store)
    await mgr.record_playback("p", playable=True)
    assert store.data["p"].consecutive_failures == 0


# -- providers.preferred ordering ------------------------------------------- #
def test_preferred_order_overrides_priority():
    # 'low' has the worse built-in priority but is listed first in preferred,
    # so it must sort ahead of the higher-priority 'high'.
    low = FakeProvider("low", priority=1)
    high = FakeProvider("high", priority=99)
    mgr = ProviderManager([high, low], preferred=["low", "high"])
    assert [p.name for p in mgr.providers] == ["low", "high"]


def test_unlisted_providers_fall_back_to_priority_after_listed():
    a = FakeProvider("a", priority=1)     # listed
    b = FakeProvider("b", priority=50)    # unlisted, high priority
    c = FakeProvider("c", priority=10)    # unlisted, lower priority
    mgr = ProviderManager([b, c, a], preferred=["a"])
    # 'a' first (preferred), then the unlisted ones by -priority.
    assert [p.name for p in mgr.providers] == ["a", "b", "c"]


def test_no_preferred_keeps_priority_order():
    lo = FakeProvider("lo", priority=1)
    hi = FakeProvider("hi", priority=9)
    mgr = ProviderManager([lo, hi])
    assert [p.name for p in mgr.providers] == ["hi", "lo"]
