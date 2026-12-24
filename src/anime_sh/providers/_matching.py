"""Title matching shared by the HiAnime-family providers.

Both anikoto and hianime search a site by title and have to decide which of a
dozen near-identical results is the show AniList meant. The heuristics below —
particularly the airing-status inversion in :func:`rank_items` — were tuned
against real mismatches, and a second copy of them would drift.

Items are plain dicts because each provider parses a different markup into
them; the keys read here are ``title``, ``jp``, ``titles`` / ``alts`` (extra
names) and ``sub_eps``.

It also owns the one way every provider runs its search terms —
:func:`gather_terms` — because the old "first term that returns anything wins"
loop was copy-pasted into six providers and was wrong in all of them: a term
that returns *something* (a recap, a sequel) hides a later term that would have
returned the right show.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from difflib import SequenceMatcher
from functools import lru_cache

from ..domain.models import Anime, Status
from ..domain.titles import conflicts_with_any, season_number

log = logging.getLogger(__name__)


def norm(s: str) -> str:
    return "".join(ch.lower() for ch in s if ch.isalnum())


def search_terms(anime: Anime) -> list[str]:
    terms = [anime.title.romaji, anime.title.english, *anime.title.synonyms]
    seen, out = set(), []
    for t in terms:
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out or [anime.title.preferred]


# Fuzzy gate: keep near-matches, not just exact titles, so alternate entries
# (a "[Mini]" batch, a slightly different romanisation) still surface.
MATCH_THRESHOLD = 0.55

# Short titles need a much stronger match. SequenceMatcher on 8 characters is
# coarse: "dandadan" vs "wandance" share "andan" and score 0.625, so a search
# for DAN DA DAN on zorotv "matched" an unrelated show and played it. Below this
# many normalised characters a near-match is almost always a different title;
# an exact or all-but-exact one still scores >= 0.75 (one stray character on an
# 8-letter title is 0.875, a changed vowel is 0.875, an extra short word ~0.78).
SHORT_TITLE_LEN = 12
SHORT_TITLE_THRESHOLD = 0.75


# Release wording a site tacks onto a title ("Dandadan English Subbed"). It says
# nothing about the show, so it must not drag a short title under the gate.
_RELEASE_TAIL = re.compile(
    r"(?:englishsubbed|englishdubbed|subtitled|subbed|dubbed|english|dub|sub|tv|hd)+$"
)


def _strip_release(n: str) -> str:
    out = _RELEASE_TAIL.sub("", n)
    return out if len(out) >= 3 else n


def _gated(a: str, b: str) -> float:
    sim = SequenceMatcher(None, a, b).ratio()
    if min(len(a), len(b)) < SHORT_TITLE_LEN and sim < SHORT_TITLE_THRESHOLD:
        return 0.0
    return sim


@lru_cache(maxsize=4096)
def pair_score(a: str, b: str) -> float:
    """Similarity of two *normalised* titles; 0.0 when the pair is short and
    only loosely similar (see :data:`SHORT_TITLE_LEN`). Callers keep gating on
    :data:`MATCH_THRESHOLD`, so a rejected short pair simply never passes.

    Remembered, because the sites all carry the same shows and every search term
    scores them again: on the app's own thread, that was up to a second."""
    if not a or not b:
        return 0.0
    plain = _gated(a, b)
    sa, sb = _strip_release(a), _strip_release(b)
    return max(plain, _gated(sa, sb)) if (sa, sb) != (a, b) else plain


def item_names(item: dict) -> list[str]:
    """Every name an item answers to: ``title``, ``jp``, plus ``titles`` /
    ``alts`` lists some sites ship with the card."""
    names: list[object] = [item.get("title"), item.get("jp")]
    for key in ("titles", "alts"):
        names.extend(item.get(key) or ())
    return [str(n) for n in names if n]


def target_titles(anime: Anime) -> list[str]:
    return [
        norm(t)
        for t in (anime.title.romaji, anime.title.english, *anime.title.synonyms)
        if t
    ]


def scored_matches(anime: Anime, items: list[dict]) -> list[dict]:
    """Items whose title fuzzily matches the show, each tagged with ``_score``
    (title similarity). Not ranked — see :func:`rank_items`."""
    targets = target_titles(anime)
    out: list[dict] = []
    for item in items:
        sim = max(
            (pair_score(norm(n), tgt) for n in item_names(item) for tgt in targets),
            default=0.0,
        )
        if sim >= MATCH_THRESHOLD:
            item = dict(item)
            item["_score"] = round(sim, 3)
            out.append(item)
    return out


def rank_items(anime: Anime, items: list[dict]) -> list[dict]:
    """Order matches best-first: among genuinely-similar titles, prefer the one
    whose available episode count is closest to AniList's planned total (or the
    most complete when unknown) — so a full "[Mini]" batch outranks a same-named
    TV run that Anikoto has stalled on.

    While the show is still AIRING that heuristic inverts: no entry can have the
    planned total yet, so one that does (e.g. a finished "[Mini]" spin-off with
    the same name) is a *different* production. There the closest title wins,
    tie-broken by the most-stocked entry within the planned total."""
    if not items:
        return []
    best_sim = max(it["_score"] for it in items)
    releasing = anime.status is Status.RELEASING

    def rank(item: dict) -> tuple:
        strong = item["_score"] >= best_sim - 0.15
        eps = item.get("sub_eps")
        want = anime.episode_count
        if releasing:
            within = eps if strong and eps and (want is None or eps <= want) else 0
            return (-item["_score"], -within)
        if strong and want and eps:
            ep_key = abs(eps - want)
        elif strong and eps:
            ep_key = -eps
        else:
            ep_key = 10_000
        return (ep_key, -item["_score"])

    return sorted(items, key=rank)


def to_float(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Running the search terms
# --------------------------------------------------------------------------- #
# The app gives ``find_sources`` 4 s (``match_timeout_s``). Terms run
# concurrently and the whole fan-out stops at this deadline with whatever has
# arrived, so one slow term cannot turn a good answer into a timeout.
SEARCH_DEADLINE_S = 3.0
MAX_SEARCH_TERMS = 4
# A right-season title this close is the answer; waiting for the other terms
# would only cost time.
NEAR_EXACT = 0.85


def right_season(anime: Anime, title: str | None) -> bool:
    """Whether ``title`` names the same season of the same show as ``anime``
    (the rule ``ProviderManager._this_season`` applies, repeated here because
    providers cannot import the app layer)."""
    names = [
        t for t in (anime.title.english, anime.title.romaji, anime.title.preferred) if t
    ]
    wanted = max((season_number(t) for t in names), default=1)
    return season_number(title) == wanted and not conflicts_with_any(names, title)


def season_first(anime: Anime, items: list[dict]) -> list[dict]:
    """Best match first, right-season entries ahead of wrong-season ones.

    A sequel's title is nearly its prequel's, so by score alone the wrong
    season can lead; the app filters seasons later, but a provider that returns
    the right one first is correct on its own (``match`` takes the head)."""
    return sorted(
        items, key=lambda i: (not right_season(anime, i.get("title")), -i["_score"])
    )


def _decisive(anime: Anime, item: dict) -> bool:
    return item["_score"] >= NEAR_EXACT and right_season(anime, item.get("title"))


async def gather_terms(
    anime: Anime,
    fetch: Callable[[str], Awaitable[list[dict]]],
    *,
    key: str = "id",
    clean: Callable[[str], str] | None = None,
    score: Callable[[Anime, list[dict]], list[dict]] = scored_matches,
    decisive: Callable[[Anime, dict], bool] = _decisive,
    deadline_s: float = SEARCH_DEADLINE_S,
    max_terms: int = MAX_SEARCH_TERMS,
) -> list[dict]:
    """Search every term at once; merge by ``key``; return scored items.

    ``fetch(term)`` returns a site's parsed result items. Terms are tried
    concurrently rather than in turn because the first term that returns
    *anything* is not the first that returns the *right thing*: Kaiju No. 8's
    romaji returned only the season-2 entry on zorotv and only a recap on
    anizone, while its English title found the show. Results merge in term
    order (first sighting of an id wins). The search stops early only when a
    near-exact right-season item is in hand, and at ``deadline_s`` with
    whatever arrived; a term that errors is skipped unless every term errors,
    in which case the first error is raised so the breaker still sees it.
    """
    terms: list[str] = []
    seen_terms: set[str] = set()
    for raw in search_terms(anime):
        term = clean(raw) if clean else raw
        marker = norm(term)
        if marker and marker not in seen_terms:
            seen_terms.add(marker)
            terms.append(term)
    terms = terms[:max_terms]
    if not terms:
        return []

    tasks = {asyncio.ensure_future(fetch(t)): i for i, t in enumerate(terms)}
    results: dict[int, list[dict]] = {}
    errors: dict[int, BaseException] = {}
    pending = set(tasks)
    loop = asyncio.get_running_loop()
    stop_at = loop.time() + deadline_s
    scored: list[dict] = []
    try:
        while pending:
            remaining = stop_at - loop.time()
            if remaining <= 0:
                break
            done, pending = await asyncio.wait(
                pending, timeout=remaining, return_when=asyncio.FIRST_COMPLETED
            )
            if not done:
                break
            for task in done:
                idx = tasks[task]
                if task.cancelled():
                    continue
                exc = task.exception()
                if exc is not None:
                    errors[idx] = exc
                    log.debug("search term %r failed: %s", terms[idx], exc)
                else:
                    results[idx] = task.result()
            scored = score(anime, _merge(results, key))
            if any(decisive(anime, it) for it in scored):
                break
    finally:
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    if not results:
        if errors:
            raise errors[min(errors)]
        raise TimeoutError(f"no search term answered within {deadline_s:g}s")
    if pending:
        log.debug("search stopped with %d of %d terms unanswered", len(pending), len(terms))
    return scored


def _merge(results: dict[int, list[dict]], key: str) -> list[dict]:
    merged: dict[str, dict] = {}
    for idx in sorted(results):
        for item in results[idx]:
            merged.setdefault(item[key], item)
    return list(merged.values())
