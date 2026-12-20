"""A cheap liveness probe for resolved streams.

Streaming CDNs rotate and die constantly; a resolved URL that 403s or 404s will
never play, but the player only discovers that after it launches and waits.
This probe does a single ranged request and reads *only* the status line — never
the body — so a dead CDN is dropped in well under a second instead of costing the
player its full confirm timeout.

Conservative by design: it rejects a stream **only** on a definitive dead
response. A 2xx/3xx, an origin-side 5xx, or any network error/timeout is treated
as live (except a host that does not resolve in DNS at all), so a good-but-slow or transiently-erroring host is never wrongly
skipped — mpv still gets its chance.

The exception is Cloudflare's 52x family, which is not the origin answering
badly but Cloudflare saying it could not reach the origin at all. On 17/09/2026
hianime's CDN answered 522 for every episode of every show, the probe waved it
through because "5xx means live", and mpv was handed a URL that could not
possibly play while a working provider sat one place behind it in the fan-out.
"""

from __future__ import annotations

import logging
import socket

import httpx

from ...domain.models import Stream

log = logging.getLogger(__name__)

# "This resource is not going to play." Everything else is treated as live.
#
# 520-527 are Cloudflare's own edge-to-origin failures (522 is "connection timed
# out"), not the origin rejecting us. Nothing behind that edge is serving media,
# so trying the next host beats handing the player a URL that cannot work. They
# are deliberately kept separate from a generic 5xx, which really can be one
# overloaded moment on a host that plays fine a second later.
_CLOUDFLARE_ORIGIN_DOWN = frozenset(range(520, 528))
_DEAD_STATUSES = frozenset({401, 402, 403, 404, 410, 451}) | _CLOUDFLARE_ORIGIN_DOWN

# A subtitle file that is not there. Narrower than _DEAD_STATUSES on purpose:
# dropping a track that would have loaded costs the subtitles it was checked for.
_GONE_SUBTITLE_STATUSES = frozenset({404, 410})

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:150.0) Gecko/20100101 Firefox/150.0"


_DNS_MESSAGES = (
    "getaddrinfo failed",  # Windows
    "name or service not known",  # glibc
    "nodename nor servname",  # macOS / BSD
    "no address associated with hostname",
    "temporary failure in name resolution",
)


def _is_dns_failure(exc: BaseException) -> bool:
    """True when ``exc`` (or anything it wraps) is a failed hostname lookup."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, socket.gaierror):
            return True
        if any(m in str(cur).lower() for m in _DNS_MESSAGES):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


class HttpStreamProbe:
    """Ranged, header-only GET that rejects only definitively-dead CDNs."""

    def __init__(self, timeout: float = 4.0) -> None:
        self._timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def is_live(self, stream: Stream) -> bool:
        client = self._ensure_client()
        headers = {"User-Agent": AGENT, **dict(stream.headers), "Range": "bytes=0-1"}
        try:
            # stream(): open the connection, read the status, close — the body
            # (which for a direct MP4 could be huge) is never downloaded.
            async with client.stream("GET", stream.url, headers=headers) as resp:
                status = resp.status_code
        except Exception as e:
            if _is_dns_failure(e):
                # The CDN host has no DNS record (megavid's s-90.megavid.se on
                # 30/11/2026): not slow, gone. mpv would only burn its whole
                # confirm window before the walk could move on.
                log.debug("probe: %s -> host does not resolve (dead)", stream.url[:60])
                return False
            log.debug("probe network error for %s: %s", stream.url[:60], e)
            return True  # ambiguous — let the player try
        if status in _DEAD_STATUSES:
            log.debug("probe: %s -> HTTP %s (dead)", stream.url[:60], status)
            return False
        return True

    async def subtitle_live(self, url: str, headers: dict[str, str]) -> bool:
        """Whether a subtitle file is still on its host. Sends what the player
        sends for a subtitle (its User-Agent and Referer, nothing else) and
        reads only the status. Dead only on "not here" (404/410) or a host
        with no DNS record: a 403 can be a header the player would have sent
        differently, so it is left for the player to try."""
        client = self._ensure_client()
        sent = {"User-Agent": AGENT}
        for key, value in headers.items():
            if key.lower() == "user-agent":
                sent["User-Agent"] = value
            elif key.lower() == "referer":
                sent["Referer"] = value
        try:
            async with client.stream("GET", url, headers=sent) as resp:
                status = resp.status_code
        except Exception as e:
            if _is_dns_failure(e):
                log.debug("subtitle probe: %s -> host does not resolve (dead)", url[:60])
                return False
            log.debug("subtitle probe network error for %s: %s", url[:60], e)
            return True
        if status in _GONE_SUBTITLE_STATUSES:
            log.debug("subtitle probe: %s -> HTTP %s (gone)", url[:60], status)
            return False
        log.debug("subtitle probe: %s -> HTTP %s", url[:60], status)
        return True

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._timeout, follow_redirects=True
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
