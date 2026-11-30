"""Resolve megavid.buzz ("KissKH Player") embeds — zorotv.ba's other server.

zorotv.ba puts one of two things in front of an episode:

* ``/wp-content/themes/animestream-child/player/?source=blogger&url=…`` — the
  Blogger path, handled by :mod:`anime_sh.resolvers.blogger`;
* the same wrapper with ``source=embed``, whose body is a 1 KB page holding one
  ``<iframe src="https://megavid.buzz/mal/<MAL id>/<episode>/<sub|dub>">``.

That player page is a JS shell; the stream itself comes from a JSON endpoint it
calls first, ``<player url>/source``::

    {"status": "ok", "source": "<HLS master>", "tracks": [{"file", "label",
     "kind": "captions", "default"}], "chapters": [{"title": "Intro", "start",
     "end"}, ...], "type": "hls"}

``status`` may also be ``missing`` (no such episode — final) or ``countdown``
(not released yet). No cipher, no token to mint; the answer is plain HLS, so
this resolver is a fetch, a JSON read and a Referer.

The HLS host (``s-NN.megavid.*``) is a separate CDN and has been seen NXDOMAIN
while the player page and ``/source`` still answered. The shared playback probe
treats network errors as "ambiguous, let the player try", so a dead name would
reach mpv and hang there. The resolver therefore looks the host up itself and
raises :class:`ResolverError` when it does not resolve, letting the fallback
walk move to the next provider within milliseconds.
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import re
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from ...domain.errors import ResolverError
from ...domain.models import (
    Quality,
    SkipRange,
    SkipTimes,
    Stream,
    StreamCandidate,
    StreamKind,
    Subtitle,
)
from ...infra.http import HttpClient, HttpError
from .._hosts import host_in, hostname

log = logging.getLogger(__name__)

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:150.0) Gecko/20100101 Firefox/150.0"
_HOSTS = ("megavid.buzz",)
_IFRAME_RE = re.compile(r"<iframe\b[^>]*?\bsrc=\"([^\"]+)\"", re.IGNORECASE)


def is_wrapper(url: str) -> bool:
    """A zorotv-style ``/player/?source=embed&url=…`` page (any host: the
    sites that use this theme come and go)."""
    low = url.lower()
    return bool(hostname(low)) and "/player/?" in low and "source=embed" in low


def embed_url(wrapper_page: str) -> str | None:
    """The megavid player URL inside a wrapper page, or None."""
    for src in _IFRAME_RE.findall(wrapper_page):
        src = html.unescape(src).strip()
        if host_in(src, *_HOSTS) and urlsplit(src).scheme in ("http", "https"):
            return src
    return None


def parse_source(payload: str) -> dict:
    """Validate the ``/source`` JSON and return it. Raises ResolverError with
    the site's own message for ``missing`` / ``countdown`` / anything else."""
    try:
        data = json.loads(payload)
    except ValueError as e:
        raise ResolverError("megavid: source endpoint did not return JSON") from e
    if not isinstance(data, dict):
        raise ResolverError("megavid: unexpected source payload")
    status = data.get("status")
    if status == "ok" and isinstance(data.get("source"), str) and data["source"]:
        return data
    if status == "missing":
        raise ResolverError(f"megavid: {data.get('message') or 'episode not found'}")
    if status == "countdown":
        raise ResolverError("megavid: episode is not released yet")
    raise ResolverError(f"megavid: source unavailable ({data.get('message') or status})")


def _subtitles(tracks) -> tuple[Subtitle, ...]:
    out = []
    for t in tracks if isinstance(tracks, list) else ():
        if not isinstance(t, dict) or t.get("kind", "captions") != "captions":
            continue
        url = t.get("file")
        if not url:
            continue
        label = t.get("label") or "und"
        out.append(Subtitle(url=url, lang=label, label=t.get("label"),
                            default=bool(t.get("default"))))
    return tuple(out)


def _skips(chapters) -> SkipTimes | None:
    ranges: dict[str, SkipRange] = {}
    for c in chapters if isinstance(chapters, list) else ():
        if not isinstance(c, dict):
            continue
        name = str(c.get("title", "")).lower()
        try:
            start, end = int(c["start"]), int(c["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if end > start and name in ("intro", "outro", "opening", "ending"):
            ranges["op" if name in ("intro", "opening") else "ed"] = SkipRange(start, end)
    return SkipTimes(op=ranges.get("op"), ed=ranges.get("ed")) if ranges else None


async def _host_resolves(host: str) -> bool:
    """True when ``host`` has a DNS record (or the lookup is merely slow)."""
    try:
        await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM),
            timeout=4.0,
        )
    except socket.gaierror:
        return False
    except (TimeoutError, OSError):
        return True  # ambiguous — leave it to the player
    return True


class MegavidResolver:
    name = "megavid"
    api_version = 1

    def __init__(
        self,
        http: HttpClient | None = None,
        host_resolves: Callable[[str], Awaitable[bool]] = _host_resolves,
    ) -> None:
        self._http = http or HttpClient(headers={"User-Agent": AGENT})
        self._host_resolves = host_resolves

    async def aclose(self) -> None:
        await self._http.aclose()

    def handles(self, candidate: StreamCandidate) -> bool:
        return host_in(candidate.url, *_HOSTS) or is_wrapper(candidate.url)

    async def resolve(self, candidate: StreamCandidate) -> list[Stream]:
        player = candidate.url
        if not host_in(player, *_HOSTS):
            player = await self._unwrap(candidate)
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(player))
        source_url = player.split("?", 1)[0].rstrip("/") + "/source"
        try:
            payload = await self._http.get_text(
                source_url,
                headers={"Accept": "application/json", **dict(candidate.headers)},
            )
        except HttpError as e:
            raise ResolverError(f"megavid source fetch failed: {e}") from e
        data = parse_source(payload)
        src = data["source"]
        cdn = hostname(src)
        if cdn and not await self._host_resolves(cdn):
            raise ResolverError(f"megavid: HLS host {cdn} does not resolve (CDN down)")
        return [
            Stream(
                url=src,
                kind=StreamKind.HLS if ".m3u8" in src or data.get("type") == "hls"
                else StreamKind.MP4,
                quality=Quality.UNKNOWN,  # a master; mpv picks the variant
                headers={"Referer": f"{origin}/", "User-Agent": AGENT},
                subtitles=_subtitles(data.get("tracks")),
                skip_times=_skips(data.get("chapters")),
            )
        ]

    async def _unwrap(self, candidate: StreamCandidate) -> str:
        try:
            page = await self._http.get_text(
                candidate.url, headers=dict(candidate.headers) or None
            )
        except HttpError as e:
            raise ResolverError(f"megavid wrapper fetch failed: {e}") from e
        found = embed_url(page)
        if not found:
            raise ResolverError("megavid: wrapper page holds no megavid player")
        return found
