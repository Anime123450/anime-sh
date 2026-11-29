"""Fetches an HLS playlist's text for playback to inspect.

Used to narrow a master playlist with separate audio renditions down to one
variant plus one audio track before mpv sees it (``domain.hls``). The fetch is
small and bounded: a master is a few KB, so anything past ``max_bytes`` is not a
playlist and is refused rather than read.
"""

from __future__ import annotations

import httpx

from .probe import AGENT


class HttpPlaylistFetcher:
    def __init__(self, timeout: float = 6.0, max_bytes: int = 1_000_000) -> None:
        self._timeout = timeout
        self._max_bytes = max_bytes
        self._client: httpx.AsyncClient | None = None

    async def text(self, url: str, headers: dict[str, str]) -> str:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout, follow_redirects=True)
        sent = {"User-Agent": AGENT, **headers}
        async with self._client.stream("GET", url, headers=sent) as resp:
            resp.raise_for_status()
            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body += chunk
                if len(body) > self._max_bytes:
                    raise ValueError(f"not a playlist: over {self._max_bytes} bytes")
        return body.decode("utf-8", "replace")

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
