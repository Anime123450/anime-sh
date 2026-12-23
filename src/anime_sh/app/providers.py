"""ProviderManager — parallel fan-out over providers, done safely.

Guarantees the rest of the app relies on:

* One slow or dead provider can never slow down or crash an operation. Every
  provider call is wrapped in a per-provider timeout + exception guard.
* Identity comes from metadata, never from a provider. Providers are consulted
  only to *attach availability* to an already-known :class:`Anime`.
* A repeatedly-failing provider trips its circuit breaker and is skipped (and
  deprioritised) until a cooldown probe succeeds — so a dead site stops costing
  every search its timeout. Breaker state is persisted, so it survives restarts.

* Playback never runs out of providers while one is left. A walk matches the
  first ``parallel`` providers (tier 1), then -- only if none of those played --
  the rest (tier 2), and finally the ones whose breaker is open (tier 3, a last
  resort: an open breaker is a hint that a site is dead, not proof). See
  :meth:`source_tiers`.

When no :class:`HealthStore` is wired the manager behaves exactly as before
(attempt all in priority order) — the breaker is purely additive.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Collection
from datetime import datetime, timezone

from ..domain.errors import ProviderError, ProviderTimeout
from ..domain.health import CircuitBreaker
from ..domain.models import (
    Anime,
    AnimeId,
    Audio,
    BreakerState,
    Episode,
    ProviderHealth,
    ProviderRef,
    SourceOption,
    StreamCandidate,
)
from ..domain.ports import HealthStore, Provider
from ..domain.titles import conflicts_with_any, season_number

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProviderManager:
    def __init__(
        self,
        providers: list[Provider],
        *,
        parallel: int = 5,
        preferred: list[str] | None = None,
        match_timeout_s: float = 4.0,
        candidates_timeout_s: float = 8.0,
        episodes_timeout_s: float = 8.0,
        health_store: HealthStore | None = None,
        breaker: CircuitBreaker | None = None,
    ) -> None:
        # Order by the user's `providers.preferred` list first, then by each
        # provider's built-in priority. Unlisted providers sort after listed
        # ones; unknown names in the list are simply never matched.
        self._pref_rank = {name: i for i, name in enumerate(preferred or [])}
        self._providers = sorted(providers, key=self._order_key)
        self._parallel = parallel
        self._match_timeout = match_timeout_s
        self._candidates_timeout = candidates_timeout_s
        # Read by PlaybackService, which wraps `provider.episodes` in it.
        self.episodes_timeout_s = episodes_timeout_s
        self._health = health_store
        self._breaker = breaker or CircuitBreaker()
        #: Providers that did not answer when last asked for a show. Not having
        #: a show and not being reachable are different facts, and only one of
        #: them is worth trying again in a minute.
        self.unreachable: set[str] = set()

    def _order_key(self, provider: Provider) -> tuple[int, int]:
        """Base ordering: preferred rank first, then -priority. Providers not in
        the preferred list sort after all listed ones, keeping priority order."""
        rank = self._pref_rank.get(provider.name, len(self._pref_rank))
        return (rank, -provider.priority)

    @property
    def providers(self) -> list[Provider]:
        return list(self._providers)

    async def _plan(
        self, anime: Anime, audio: Audio
    ) -> tuple[list[Provider], list[Provider], list[Provider]]:
        """``(tier 1, tier 2, parked)`` -- who to ask, in order.

        Providers whose breaker is open (and still cooling down) are *parked*
        rather than dropped: the rest are tried healthiest-first, then by
        priority, and parked ones are the last resort. The first ``parallel``
        healthy providers are tier 1; every other healthy one is tier 2. Before
        this, ``eligible[:parallel]`` was all there ever was, so with seven
        providers the last two were never asked and a failed tier 1 was the end
        of the line.
        """
        if self._health is None:
            n = self._parallel
            return self._providers[:n], self._providers[n:], []

        now = _now()
        healths = {p.name: await self._health_for(p.name) for p in self._providers}
        healthy = [
            p for p in self._providers
            if self._breaker.should_attempt(healths[p.name], now)
        ]
        parked = [p for p in self._providers if p not in healthy]
        # Skipping a dead provider is a win only because another one is still
        # standing. With every breaker open there is nothing to fall back to, so
        # skipping saves a few seconds and costs the search outright — and the
        # usual cause is not every anime site dying at once, it is the user's
        # own connection dropping for a minute and failing all of them together.
        # Probe anyway: a search that returns nothing is the same result either
        # way, and if the connection is back this closes the breakers instead of
        # leaving the app dead for the rest of the cooldown.
        if not healthy:
            healthy, parked = parked, []

        def key(p: Provider):
            return (self._breaker.rank(healths[p.name], now), self._order_key(p))

        healthy.sort(key=key)
        parked.sort(key=key)
        return healthy[: self._parallel], healthy[self._parallel:], parked

    async def _match_group(
        self, group: list[Provider], anime: Anime, audio: Audio
    ) -> list[ProviderRef]:
        if not group:
            return []
        if self._health is None:
            results = await asyncio.gather(
                *(self._match_guarded(p, anime, audio) for p in group)
            )
        else:
            results = await asyncio.gather(
                *(self._match_recorded(p, anime, audio) for p in group)
            )
        return [ref for ref in results if ref is not None]

    async def source_tiers(
        self, anime: Anime, audio: Audio = Audio.SUB
    ) -> AsyncIterator[list[ProviderRef]]:
        """Lazily yield the refs of each tier of providers, best tier first.

        Nothing in a later tier is contacted until the consumer asks for it, so
        the common case -- tier 1 plays -- costs exactly what it always did.
        A tier with no match yields ``[]`` (the consumer just asks for the next).
        """
        tier1, tier2, parked = await self._plan(anime, audio)
        for group in (tier1, tier2, parked):
            if group:
                yield await self._match_group(group, anime, audio)

    async def source_tier_matches(
        self, anime: Anime, audio: Audio = Audio.SUB, *,
        asked: Collection[str] = (),
    ) -> AsyncIterator[list[tuple[str, "asyncio.Task[ProviderRef | None]"]]]:
        """:meth:`source_tiers`, with each tier handed over the moment its
        matches *start*: ``(provider name, task)`` per provider, the task
        resolving to its ref or None. A consumer can start on a provider as
        soon as that one has matched, instead of waiting out the tier's slowest
        -- and a provider that does not carry the show takes its full search
        deadline (about 3 s) to say so, while a hit typically takes under one.

        Providers named in ``asked`` are left out (a run that already matched
        them). Tasks the consumer stops waiting for are its to cancel.
        """
        tier1, tier2, parked = await self._plan(anime, audio)
        match = self._match_guarded if self._health is None else self._match_recorded
        for group in (tier1, tier2, parked):
            group = [p for p in group if p.name not in asked]
            if group:
                yield [
                    (p.name, asyncio.ensure_future(match(p, anime, audio)))
                    for p in group
                ]

    async def resolve_sources(
        self, anime: Anime, audio: Audio = Audio.SUB
    ) -> list[ProviderRef]:
        """Map ``anime`` to provider-native refs across *every* usable provider.

        For callers that want the whole picture at once (the episode list shows
        the union of what providers carry); playback walks :meth:`source_tiers`
        instead so it stays lazy. Breaker-open providers are asked only when
        nothing else matched. A provider that times out, errors, or returns
        ``None`` contributes no ref.
        """
        tier1, tier2, parked = await self._plan(anime, audio)
        refs = await self._match_group(tier1 + tier2, anime, audio)
        if not refs:
            refs = await self._match_group(parked, anime, audio)
        return refs

    async def episodes_for(self, ref: ProviderRef, anime_id: AnimeId) -> list[Episode]:
        """The episodes ``ref``'s provider lists, within ``episodes_timeout_s``.

        Raises :class:`ProviderError` (:class:`ProviderTimeout` when it was just
        slow) instead of returning ``[]`` so the playback walk can tell "this
        provider does not have the episode" (move on, healthy) from "this
        provider could not tell me" (move on, and count it against the breaker).
        This call had no deadline at all, so one provider behind a slow mirror
        held the whole walk for the HTTP client's worst case.
        """
        provider = self._by_name(ref.provider)
        if provider is None:
            raise ProviderError(f"provider {ref.provider!r} is not installed")
        try:
            async with asyncio.timeout(self.episodes_timeout_s):
                return list(await provider.episodes(ref, anime_id))
        except TimeoutError as e:
            raise ProviderTimeout(f"no answer in {self.episodes_timeout_s:g}s") from e
        except ProviderError:
            raise
        except Exception as e:  # a plugin bug must never crash the walk  # noqa: BLE001
            log.warning("provider %s episodes crashed: %s", ref.provider, e)
            raise ProviderError(f"{type(e).__name__}: {e}") from e

    async def candidates_for(self, episode: Episode) -> list[StreamCandidate]:
        """Ordered stream candidates for an episode from its owning provider."""
        provider = self._by_name(episode.provider_ref.provider)
        if provider is None:
            return []
        return await self._candidates_guarded(provider, episode)

    async def list_sources(
        self, anime: Anime, audio: Audio = Audio.SUB
    ) -> list[SourceOption]:
        """Every matching entry across all providers (each provider best-first,
        providers in priority order) — the pool the source picker shows."""
        results = await asyncio.gather(
            *(self._sources_guarded(p, anime, audio) for p in self._providers)
        )
        out: list[SourceOption] = []
        for group in results:
            out.extend(group)
        # Keep only sources for *this* season. A provider search returns sequels
        # too, and a sequel's title is nearly identical to its prequel's. If no
        # candidate matches, return none rather than playing a different entry
        # while recording progress against the selected AniList id.
        candidates = self._this_season(anime, out)
        if not candidates:
            return []
        # Similarity scores are comparable (0–1). A 0.10 margin is tighter
        # than provider-internal ranking: live Re:ZERO data showed the related
        # PETIT spin-off at 0.892 beside the exact title at 1.0, close enough to
        # pass 0.15 but not the threshold for a selectable source.
        scored = [o.confidence for o in candidates if o.confidence > 0]
        if scored:
            best = max(scored)
            plausible = [
                o for o in candidates
                if o.confidence > 0 and o.confidence >= best - 0.10
            ]
            if plausible:
                return plausible
        return candidates

    async def _sources_guarded(
        self, provider: Provider, anime: Anime, audio: Audio
    ) -> list[SourceOption]:
        finder = getattr(provider, "find_sources", None)
        try:
            async with asyncio.timeout(self._match_timeout):
                if finder is not None:
                    return await finder(anime, audio)
                ref = await provider.match(anime, audio)
                return (
                    [SourceOption(ref.provider, ref.anime_key,
                                  anime.title.preferred, anime.episode_count,
                                  ref.audio, ref.confidence)]
                    if ref else []
                )
        except (TimeoutError, ProviderError) as e:
            log.debug("provider %s find_sources failed: %s", provider.name, e)
            return []
        except Exception as e:
            log.warning("provider %s find_sources crashed: %s", provider.name, e)
            return []

    async def health_snapshot(self) -> list[dict]:
        """Per-provider breaker status, for ``anime providers health``."""
        now = _now()
        out: list[dict] = []
        for p in self._providers:
            health = await self._health_for(p.name)
            out.append(
                {
                    "provider": p.name,
                    "priority": p.priority,
                    "status": self._breaker.status(health, now),
                    "consecutive_failures": health.consecutive_failures,
                    # A closed breaker's opened_at is only the "one timeout
                    # seen" mark (see CircuitBreaker.record_timeout).
                    "opened_at": (
                        health.opened_at.isoformat()
                        if health.opened_at and health.state is BreakerState.OPEN
                        else None
                    ),
                }
            )
        return out

    async def record_playback(self, provider_name: str, *, playable: bool) -> None:
        """Record whether this provider actually produced something watchable.

        Matching used to be the only thing the breaker heard about, so a
        provider that answered searches promptly and then never yielded a
        playable stream stayed "healthy" for ever and kept being tried first.
        anikoto spent five days from 13/09/2026 in exactly that state: its hosts
        moved to an encrypted payload, every play paid the full fan-out into it,
        and only then fell through to a provider that worked.

        Not carrying a show is still not a failure — that is a miss, and the
        caller only reports an outcome for an episode the provider *does* carry
        and has offered candidates for.
        """
        if self._health is None:
            return
        health = await self._health_for(provider_name)
        now = _now()
        updated = (
            self._breaker.record_success(health, now)
            if playable
            else self._breaker.record_failure(health, now)
        )
        if updated != health:
            await self._health.save(updated)

    # -- health helpers ----------------------------------------------------- #
    async def _health_for(self, name: str) -> ProviderHealth:
        if self._health is None:
            return ProviderHealth(provider=name)
        return await self._health.get(name) or ProviderHealth(provider=name)

    async def _match_recorded(
        self, provider: Provider, anime: Anime, audio: Audio,
    ) -> ProviderRef | None:
        ref, status = await self._match_outcome(provider, anime, audio)
        # Read *after* the match, not before: a tier-2 provider's row may have
        # been written by playback while tier 1 was being walked, and saving a
        # stale copy would erase that.
        health = await self._health_for(provider.name)
        now = _now()
        if status == "ok":
            # Matching only says the site answers: it must not wipe the playback
            # failures that opened (or are about to open) the breaker.
            updated = self._breaker.record_match_ok(health, now)
        elif status == "timeout":
            updated = self._breaker.record_timeout(health, now)
        else:
            updated = self._breaker.record_failure(health, now)
        if updated != health and self._health is not None:
            await self._health.save(updated)
        return ref

    def _this_season(
        self, anime: Anime, options: list[SourceOption]
    ) -> list[SourceOption]:
        """Options whose title names the same season as ``anime``.

        Providers rank by title similarity, and a sequel's title is nearly
        identical to its prequel's — so without this the best "match" for one
        season is regularly the other one.
        """
        titles = [
            t for t in
            (anime.title.english, anime.title.romaji, anime.title.preferred) if t
        ]
        # `max`, not "whichever variant matches": a sequel is often numbered in
        # only one of its titles, and taking the highest keeps that marker rather
        # than letting the unmarked variant wave the wrong season through.
        wanted = max((season_number(t) for t in titles), default=1)
        return [
            o for o in options
            if season_number(o.title) == wanted
            # A sequel marked by subtitle instead of a number — "…: Final
            # Season", "…: Stone Ocean" — carries its prequel's season number,
            # so the number alone lets it through. Conflicting with any known
            # title variant rules an option out. If every provider hit conflicts,
            # failing closed is safer than recording progress against another
            # AniList entry.
            and not conflicts_with_any(titles, o.title)
        ]

    async def _best_ref(
        self, provider: Provider, anime: Anime, audio: Audio
    ) -> ProviderRef | None:
        """The provider's best entry for this show, preferring the right season.

        ``match()`` returns whatever the provider ranked first, which is how
        auto-play (no source picked by hand) could silently start a sequel while
        recording progress against the season you opened.
        """
        finder = getattr(provider, "find_sources", None)
        if finder is None:
            return await provider.match(anime, audio)
        options = await finder(anime, audio)
        if not options:
            return None
        seasonal = self._this_season(anime, options)
        return seasonal[0].ref() if seasonal else None

    async def _match_outcome(
        self, provider: Provider, anime: Anime, audio: Audio
    ) -> tuple[ProviderRef | None, str]:
        """Return ``(ref-or-None, status)`` with status ``ok`` / ``timeout`` /
        ``error``. A provider that responds without an error is ``ok`` even when
        it has no match for this show; only timeouts/errors count against the
        breaker, and a timeout counts for less than an error."""
        try:
            async with asyncio.timeout(self._match_timeout):
                ref = await self._best_ref(provider, anime, audio)
            self.unreachable.discard(provider.name)
            return ref, "ok"
        except TimeoutError as e:
            log.debug("provider %s match timed out: %s", provider.name, e)
            self.unreachable.add(provider.name)
            return None, "timeout"
        except ProviderError as e:
            log.debug("provider %s match failed: %s", provider.name, e)
            self.unreachable.add(provider.name)
            return None, "error"
        except Exception as e:  # a plugin bug must never crash a search
            log.warning("provider %s match crashed: %s", provider.name, e)
            self.unreachable.add(provider.name)
            return None, "error"

    # -- guards (no-health path) -------------------------------------------- #
    async def _match_guarded(
        self, provider: Provider, anime: Anime, audio: Audio
    ) -> ProviderRef | None:
        ref, _ = await self._match_outcome(provider, anime, audio)
        return ref

    async def _candidates_guarded(
        self, provider: Provider, episode: Episode
    ) -> list[StreamCandidate]:
        try:
            async with asyncio.timeout(self._candidates_timeout):
                return await provider.candidates(episode)
        except (TimeoutError, ProviderError) as e:
            log.debug("provider %s candidates failed: %s", provider.name, e)
            return []
        except Exception as e:
            log.warning("provider %s candidates crashed: %s", provider.name, e)
            return []

    def _by_name(self, name: str) -> Provider | None:
        return next((p for p in self._providers if p.name == name), None)
