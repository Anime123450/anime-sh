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

The HLS host (``s-NN.megavid.*``) is a separate CDN. When it is down the
resolver still succeeds — it cannot know — and the playback probe is what
rejects the stream, so the fan-out moves on instead of hanging on mpv.
"""

from __future__ import annotations

import html
import json
import logging
import re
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


class MegavidResolver:
    name = "megavid"
    api_version = 1

    def __init__(self, http: HttpClient | None = None) -> None:
        self._http = http or HttpClient(headers={"User-Agent": AGENT})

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
