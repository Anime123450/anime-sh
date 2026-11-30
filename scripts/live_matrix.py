"""Live provider x title matrix -- hits real sites, one verdict per cell.

For every registered provider and every title in :data:`TITLES` this walks the
same path playback does, with a deadline on each step, and reports where it
ended:

    identify (AniList) -> match -> episodes -> candidates -> resolve + probe

A cell is exactly one of:

    live           a stream resolved and the CDN answered (probe + playlist fetch)
    no_match       the provider found nothing for the show (or errored doing so)
    wrong_show     it matched, but to a show that is not this one / this season
    no_episode     matched, but the episode is not in its list (or listing failed)
    wrong_episode  the "episode" it returned is not the one asked for
    0_candidates   episode listed, no embeds on the page
    unresolved     candidates exist but no host produced a live stream

``wrong_show`` / ``wrong_episode`` are worse than a miss: they play the wrong
thing. The checks are heuristics on what the provider itself says (matched title
vs. AniList titles, number in the episode slug vs. the number asked for).

The app's own classes do the work: the Container builds the providers,
resolvers and stream probe, AniList identity goes through ``c.search``. Nothing
is written to the user's health/breaker store (providers are called directly,
not through ProviderManager), and providers the user disabled in their config
are tested anyway.

Run:
    uv run --all-extras python scripts/live_matrix.py
    uv run --all-extras python scripts/live_matrix.py --providers animepahe-ch,zorotv \\
        --titles frieren,dandadan --json-out matrix.json

Tokens/cookies are never printed or stored: streams are recorded as host + path
only (the query string, where signed tokens live, is dropped).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlsplit

from anime_sh.cli.container import build_container
from anime_sh.config import load_config
from anime_sh.domain.models import Anime, Audio, Episode, Stream
from anime_sh.domain.ranking import pick_stream
from anime_sh.providers._matching import MATCH_THRESHOLD, norm, pair_score, right_season

# (key, AniList query, episode). `anilist` pins an id where a search is known to
# wander; None = take whatever the app's own best_match picks (what `anime play`
# would do), and the chosen id/title is recorded in the JSON.
TITLES: list[dict] = [
    {"key": "frieren", "query": "Frieren", "episode": 1.0},
    {"key": "onepiece", "query": "One Piece", "episode": 1100.0},
    {"key": "reborn", "query": "Reborn as a Space Mercenary", "episode": 9.0},
    {"key": "dandadan", "query": "Dandadan", "episode": 1.0},
    {"key": "kaiju", "query": "Kaiju No. 8", "episode": 3.0},
]

STATUSES = (
    "live", "no_match", "wrong_show", "no_episode", "wrong_episode",
    "0_candidates", "unresolved",
)

# The app's per-host deadline (app.playback._RESOLVE_TIMEOUT_S) and fan-out.
RESOLVE_TIMEOUT_S = 10.0
RESOLVE_CONCURRENCY = 4


@dataclass
class Cell:
    provider: str
    title: str
    episode: float
    status: str = "no_match"
    secs: float = 0.0
    detail: str = ""
    step: str = ""  # last step reached
    steps: dict = field(default_factory=dict)  # step -> seconds
    matched_title: str | None = None
    anime_key: str | None = None
    episode_key: str | None = None
    episodes_listed: int | None = None
    candidates: list[str] = field(default_factory=list)
    hosts: list[dict] = field(default_factory=list)
    stream: str | None = None  # host + path, never the query


def _safe_url(url: str | None) -> str | None:
    if not url:
        return None
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}{p.path}"


def _why(e: BaseException) -> str:
    text = str(e).strip().splitlines()[0] if str(e).strip() else ""
    return f"{type(e).__name__}: {text}"[:160]


async def _bounded(coro, timeout: float, what: str):
    try:
        async with asyncio.timeout(timeout) as scope:
            return await coro
    except TimeoutError as e:
        # Only OUR deadline gets that wording; a provider's own timeout (httpx
        # read timeout, say) keeps its identity, and the elapsed time shows it.
        if scope.expired():
            raise TimeoutError(f"{what} timed out after {timeout:g}s") from None
        raise TimeoutError(f"{what}: provider raised TimeoutError ({e or 'no message'})") from e


# -- verdict helpers --------------------------------------------------------- #
def show_matches(anime: Anime, title: str) -> tuple[bool, float]:
    """Does a provider's title for the matched entry name this show?"""
    names = [
        norm(t) for t in (anime.title.romaji, anime.title.english, *anime.title.synonyms) if t
    ]
    best = max((pair_score(norm(title), n) for n in names), default=0.0)
    return best >= MATCH_THRESHOLD and right_season(anime, title), best


_SLUG_EP = re.compile(r"(?:episode|ep)[-_ ]?(\d+(?:[.-]\d+)?)(?=[-_/ ]|$)", re.IGNORECASE)


def slug_episode(key: str) -> float | None:
    """The episode number a slug-style key *says* (``...-episode-2-english-subbed``)."""
    found = _SLUG_EP.findall(key or "")
    if not found:
        return None
    try:
        return float(found[-1].replace("-", "."))
    except ValueError:
        return None


def wrong_episode_reason(ep: Episode, wanted: float) -> str | None:
    if ep.number != wanted:
        return f"episode number {ep.number:g} != {wanted:g}"
    said = slug_episode(ep.episode_key)
    if said is not None and said != wanted:
        return f"episode key {ep.episode_key!r} says {said:g}, asked {wanted:g}"
    return None


# -- stream liveness --------------------------------------------------------- #
async def playlist_serves(stream: Stream) -> str | None:
    """``None`` if the playlist actually loads, else why not (canary's check)."""
    from anime_sh.infra.http import HttpClient, HttpError

    if ".m3u8" not in stream.url or stream.obfuscated:
        return None  # direct file, or one only the app's proxy can read
    http = HttpClient(headers=dict(stream.headers), retries=0)
    try:
        body = await http.get_text(stream.url)
    except HttpError as e:
        return f"HTTP {e.status}" if e.status else f"unreachable ({type(e).__name__})"
    except Exception as e:  # noqa: BLE001
        return type(e).__name__
    finally:
        await http.aclose()
    return None if "#EXTM3U" in body[:64] else "not a playlist"


async def resolve_host(c, candidate, quality: str) -> dict:
    """The app's `_resolve_and_probe`, reporting instead of swallowing."""
    out: dict = {"host": candidate.host, "url": _safe_url(candidate.url), "ok": False}
    t0 = time.monotonic()
    try:
        async with asyncio.timeout(RESOLVE_TIMEOUT_S):
            handled = False
            for resolver in c.resolvers:
                if not resolver.handles(candidate):
                    continue
                handled = True
                out["resolver"] = resolver.name
                try:
                    streams = await resolver.resolve(candidate)
                except Exception as e:  # noqa: BLE001
                    out["error"] = _why(e)
                    continue
                chosen = pick_stream(streams, quality)
                if chosen is None:
                    out["error"] = "resolver returned no streams"
                    continue
                if not await c.stream_probe.is_live(chosen):
                    out["error"] = "probe: CDN answered dead"
                    continue
                dead = await playlist_serves(chosen)
                if dead:
                    out["error"] = f"playlist: {dead}"
                    continue
                out.update(ok=True, stream=_safe_url(chosen.url), kind=chosen.kind.value,
                           quality=chosen.quality.value)
                out.pop("error", None)
                break
            if not handled:
                out["error"] = "no resolver handles this host"
    except TimeoutError:
        out["error"] = f"timed out after {RESOLVE_TIMEOUT_S:g}s"
    out["secs"] = round(time.monotonic() - t0, 2)
    return out


async def unsupported_embeds(provider, ep: Episode) -> str:
    """For blogger-style sites: which embed hosts exist but no resolver opens
    (so "0 candidates" reads as "site only embeds X", not "scraper broke")."""
    parse = getattr(sys.modules.get(type(provider).__module__), "parse_other_iframes", None)
    base = getattr(provider, "_base", None)
    if parse is None or base is None:
        return ""
    try:
        page = await provider._get(f"/{ep.episode_key}/")
    except Exception:  # noqa: BLE001
        return ""
    hosts = sorted({urlsplit(u).hostname or "?" for u in parse(page)})
    return f" (page embeds only unsupported hosts: {', '.join(hosts)})" if hosts else ""


async def run_cell(c, provider, anime: Anime, title: dict, args) -> Cell:
    wanted = title["episode"]
    cell = Cell(provider=provider.name, title=title["key"], episode=wanted)
    t_start = time.monotonic()

    def mark(step: str, t0: float) -> None:
        cell.step = step
        cell.steps[step] = round(time.monotonic() - t0, 2)

    try:
        # 1. match -- the way the app picks a source: find_sources, then only
        #    this season's entries (a sequel's title is nearly its prequel's).
        t0 = time.monotonic()
        options: list = []
        try:
            options = await _bounded(
                provider.find_sources(anime, Audio.SUB), args.match_timeout, "find_sources")
        except Exception as e:  # noqa: BLE001
            cell.status, cell.detail = "no_match", _why(e)
            mark("match", t0)
            return cell
        mark("match", t0)
        seasonal = c.provider_manager._this_season(anime, options)
        if not seasonal:
            cell.status = "no_match"
            cell.detail = ("provider returned nothing" if not options else
                           "only other seasons/shows: "
                           + "; ".join(repr(o.title) for o in options[:3]))
            return cell
        opt = seasonal[0]
        ref = opt.ref()
        cell.anime_key, cell.matched_title = opt.anime_key, opt.title
        ok, score = show_matches(anime, opt.title)
        if not ok:
            cell.status = "wrong_show"
            cell.detail = (f"matched {opt.title!r} (score {score:.2f}) for "
                           f"{anime.title.preferred!r}")
            return cell

        # 2. episodes
        t0 = time.monotonic()
        try:
            episodes = await _bounded(
                provider.episodes(ref, anime.id), args.episodes_timeout, "episodes")
        except Exception as e:  # noqa: BLE001
            cell.status, cell.detail = "no_episode", f"listing failed: {_why(e)}"
            mark("episodes", t0)
            return cell
        mark("episodes", t0)
        cell.episodes_listed = len(episodes)
        ep = next((e for e in episodes if e.number == wanted), None)
        if ep is None:
            have = f"{episodes[0].number:g}..{episodes[-1].number:g}" if episodes else "none"
            cell.status = "no_episode"
            cell.detail = f"{len(episodes)} listed ({have}), no episode {wanted:g}"
            return cell
        cell.episode_key = ep.episode_key
        bad = wrong_episode_reason(ep, wanted)
        if bad:
            cell.status, cell.detail = "wrong_episode", bad
            return cell

        # 3. candidates
        t0 = time.monotonic()
        try:
            cands = await _bounded(provider.candidates(ep), args.candidates_timeout, "candidates")
        except Exception as e:  # noqa: BLE001
            cell.status, cell.detail = "0_candidates", f"candidates failed: {_why(e)}"
            mark("candidates", t0)
            return cell
        mark("candidates", t0)
        cell.candidates = [f"{k.host}:{_safe_url(k.url)}" for k in cands]
        if not cands:
            cell.status, cell.detail = "0_candidates", "episode page has no embeds"
            cell.detail += await unsupported_embeds(provider, ep)
            return cell

        # 4. resolve + probe, racing hosts like the app does
        t0 = time.monotonic()
        sem = asyncio.Semaphore(RESOLVE_CONCURRENCY)

        async def one(k):
            async with sem:
                return await resolve_host(c, k, args.quality)

        tasks = [asyncio.create_task(one(k)) for k in cands]
        try:
            for fut in asyncio.as_completed(tasks):
                res = await fut
                cell.hosts.append(res)
                if res["ok"] and not args.all_hosts:
                    break
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        mark("resolve", t0)
        live = next((h for h in cell.hosts if h["ok"]), None)
        if live:
            cell.status = "live"
            cell.stream = live["stream"]
            cell.detail = f"{live['host']} via {live.get('resolver')} {live.get('quality', '')}".strip()
        else:
            cell.status = "unresolved"
            cell.detail = "; ".join(
                f"{h['host']}: {h.get('error', '?')}" for h in cell.hosts)[:300]
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001  -- a cell must never take the matrix down
        cell.detail = f"harness error: {_why(e)}"
    finally:
        cell.secs = round(time.monotonic() - t_start, 2)
    return cell


async def run_provider(c, provider, animes: dict, titles: list[dict], args, out: list[Cell]):
    for t in titles:
        anime = animes.get(t["key"])
        if anime is None:
            out.append(Cell(provider.name, t["key"], t["episode"], "no_match",
                            detail="AniList identity failed"))
            continue
        cell = await run_cell(c, provider, anime, t, args)
        out.append(cell)
        print(f"  {provider.name:13} {t['key']:9} {cell.status:13} {cell.secs:6.1f}s  {cell.detail[:110]}",
              file=sys.stderr, flush=True)


def _write(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def render(cells: list[Cell], providers: list[str], titles: list[dict]) -> str:
    by = {(c.provider, c.title): c for c in cells}
    w = 22
    head = f"{'provider':14}" + "".join(f"{t['key'] + ' e' + format(t['episode'], 'g'):<{w}}" for t in titles)
    lines = [head, "-" * len(head)]
    for p in providers:
        row = f"{p:14}"
        for t in titles:
            c = by.get((p, t["key"]))
            row += f"{(f'{c.status} {c.secs:.1f}s' if c else '-'):<{w}}"
        lines.append(row)
    return "\n".join(lines)


async def main_async(args) -> int:
    config = load_config()
    config.providers.disabled = []  # test every provider, whatever the user turned off
    config.resolvers.disabled = []
    c = build_container(config)
    titles = [t for t in TITLES if not args.titles or t["key"] in args.titles]
    providers = [p for p in c.providers if not args.providers or p.name in args.providers]
    if not providers or not titles:
        print("nothing to run", file=sys.stderr)
        return 2
    started = datetime.now(UTC)
    cells: list[Cell] = []
    try:
        animes: dict[str, Anime | None] = {}
        for t in titles:
            try:
                animes[t["key"]] = await _bounded(c.search.best_match(t["query"]), 25, "anilist")
            except Exception as e:  # noqa: BLE001
                print(f"AniList identity failed for {t['query']!r}: {_why(e)}", file=sys.stderr)
                animes[t["key"]] = None
            a = animes[t["key"]]
            if a:
                print(f"{t['key']:9} -> AniList {a.id.anilist} {a.title.preferred!r}", file=sys.stderr)
        await asyncio.gather(*(
            run_provider(c, p, animes, titles, args, cells) for p in providers
        ))
    finally:
        await c.aclose()

    names = [p.name for p in providers]
    table = render(cells, names, titles)
    print("\n" + table)
    counts = {s: sum(1 for x in cells if x.status == s) for s in STATUSES}
    print("\n" + "  ".join(f"{s}={n}" for s, n in counts.items() if n))
    payload = {
        "generated_at": started.isoformat(),
        "titles": [
            {**t, "anilist": animes[t["key"]].id.anilist if animes.get(t["key"]) else None,
             "resolved_title": animes[t["key"]].title.preferred if animes.get(t["key"]) else None}
            for t in titles
        ],
        "counts": counts,
        "cells": [c.__dict__ for c in sorted(cells, key=lambda x: (x.provider, x.title))],
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    await asyncio.to_thread(_write, args.json_out, text)
    print(f"\nwrote {args.json_out}", file=sys.stderr)
    return 0 if all(x.status == "live" for x in cells) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--providers", type=lambda s: set(s.split(",")), default=None)
    ap.add_argument("--titles", type=lambda s: set(s.split(",")), default=None,
                    help="keys: " + ",".join(t["key"] for t in TITLES))
    ap.add_argument("--json-out", default="live-matrix.json")
    ap.add_argument("--quality", default="best")
    ap.add_argument("--all-hosts", action="store_true",
                    help="resolve every host instead of stopping at the first live one")
    ap.add_argument("--match-timeout", type=float, default=20.0)
    ap.add_argument("--episodes-timeout", type=float, default=15.0)
    ap.add_argument("--candidates-timeout", type=float, default=15.0)
    args = ap.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
