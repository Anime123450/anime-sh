"""A tiny localhost HLS proxy that un-hides PNG-disguised video segments.

Some hosts (anikoto's megaplay/nekostream CDN) serve each ``.ts`` segment with a
fake PNG header prepended and ``Content-Type: image/png``; the browser player
strips the prefix in JS, so mpv/ffmpeg — which see a PNG — can't play it. This
proxy sits on ``127.0.0.1``: mpv fetches the playlist and segments from it, and
for every segment it strips the decoy prefix (everything before the first
MPEG-TS sync run) and serves clean ``video/mp2t``. Playlists are rewritten so
their child URLs point back through the proxy, carrying the CDN referer.

``strip_media_prefix`` is a pure function and unit-tested directly; the server
is a stdlib ``ThreadingHTTPServer`` in a daemon thread.
"""

from __future__ import annotations

import base64
import contextlib
import logging
import re
import secrets
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urljoin, urlsplit

import httpx

from ...domain.models import Stream
from .prefetch import SegmentPrefetcher
from .ranged import RangedFetcher

log = logging.getLogger(__name__)

AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:150.0) Gecko/20100101 Firefox/150.0"

# CDN hosts known to serve PNG-disguised segments (the megaplay family).
#
# This list is only a fallback for streams that arrive without the flag —
# these hostnames rotate (nekostream → kotocdn → …), so the authoritative
# signal is ``Stream.obfuscated``, set by the resolver that fetched them.
_OBFUSCATED_HOSTS = ("nekostream", "mewstream", "lostproject", "kotocdn")

# anizone's CDNs give each connection 30-100 KB/s, about the video's own
# bitrate. mpv fetches one segment at a time on one connection, so its first
# frame waited on that rate and every dip after it was a stall: 35-41 s of
# buffering in 60 s at 1080p. Their streams go through the proxy, and the
# read-ahead fetches their segments as byte ranges on parallel connections
# (see ranged.py): _RANGE_PIECE bytes a piece, _RANGE_CONNECTIONS at once
# across every segment in flight, the last _RANGE_RESERVE of them kept for the
# segment mpv is waiting on. 16 connections measured 776 KB/s, past the
# ~300 KB/s their 1080p needs. A piece is ~2 s at one connection's rate, so
# that is the longest mpv's segment can wait for a connection to come free.
_RANGED_HOSTS = ("vid-cdn.xyz", "xin-cdn.xyz")
_RANGE_CONNECTIONS = 16
_RANGE_RESERVE = 6
_RANGE_PIECE = 128 * 1024
_RANGE_PIECE_DEADLINE_S = 4.0

_TS_PACKET = 188
_TS_SYNC = 0x47

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# Enough of a segment to locate the decoy prefix — the scan below reaches 64 KiB,
# plus room for the two-packet confirmation — without holding the whole segment.
_HEAD_BYTES = 96 * 1024
_STREAM_CHUNK = 64 * 1024

# One read-ahead attempt at a segment: how long it may take in all, and how long
# any one wait for bytes may be. The proxy's client otherwise waits 25 s per
# read with no overall limit, so a CDN that trickled a segment out could hold it
# for minutes. A slow attempt is also raced by a second one long before this
# (see prefetch.HEDGE_AFTER_S); the deadline only bounds how long it lingers.
_SEGMENT_DEADLINE_S = 60.0
# Connecting to these CDNs is 0.2 s of TCP and usually 0.4-0.7 s of TLS, but
# about one handshake in four takes over 2 s and a few stall for 10-20 s. A
# fresh connection is almost always quick, so a connect -- TCP and TLS -- not
# done in _CONNECT_TIMEOUT_S is given up; the proxy's own retry (a playlist's
# direct fetch, the prefetcher's next attempt, mpv asking again) then starts a
# new one, instead of playback waiting out the whole request timeout. 6 s lets
# through every slow handshake measured that did finish.
_CONNECT_TIMEOUT_S = 6.0
_SEGMENT_TIMEOUT = httpx.Timeout(10.0, connect=_CONNECT_TIMEOUT_S)

# Playlists (and AES keys) fetched once and shared. mpv works through a stream
# one request at a time: the video playlist, its key, a segment, then the audio
# playlist, its key, a segment. On flixcloud each playlist or key is 0.3-0.5 s
# of server time (plus ~0.5 s of TLS on a new connection), so the audio half
# alone cost 0.7-1.7 s before the first frame. ``warm`` and the key warming in
# _fetch_playlist start those fetches early; this cache is where they land, and
# what makes a second ask for the same URL free. Only finished (VOD) and master
# playlists are kept; a live one changes between reads.
_PLAYLIST_TTL_S = 120.0
_PLAYLIST_CACHE_MAX = 64
# How long a request waits on someone else's fetch of the same playlist before
# giving up on it and asking the CDN itself.
_PLAYLIST_WAIT_S = 30.0
# AES keys are kept the same way. Only the first few a playlist names are sent
# for ahead of mpv -- one that rotates keys per segment names hundreds.
_KEYS_WARMED = 2
# Connections opened to a ranged host as soon as one of its media playlists is
# in, before mpv asks for a segment. Each is a TLS handshake (0.3 s at best)
# that mpv's first piece otherwise waits on: traced, the first segment's first
# range spent 0.28 of its 0.45 s opening a connection. Kept open by the pool
# (httpx drops an idle one after 5 s), so not redone sooner than that.
_CONNS_WARMED = 8
_CONNS_WARM_EVERY_S = 4.0
_KEY_MAX_BYTES = 64


def _find_ts_offset(data: bytes, scan: int = 65536) -> int:
    """Offset of the first MPEG-TS packet (0x47 sync repeating every 188 bytes),
    or 0 if the data already starts clean / has no detectable prefix."""
    limit = min(len(data), scan)
    i = 0
    while i < limit:
        off = data.find(bytes([_TS_SYNC]), i, limit)
        if off < 0:
            return 0
        if (
            off + 2 * _TS_PACKET < len(data)
            and data[off + _TS_PACKET] == _TS_SYNC
            and data[off + 2 * _TS_PACKET] == _TS_SYNC
        ):
            return off
        i = off + 1
    return 0


def _subtitle_content_type(url: str) -> str:
    path = urlsplit(url).path.lower()
    if path.endswith(".vtt"):
        return "text/vtt"
    if path.endswith(".srt"):
        return "application/x-subrip"
    if path.endswith(".ass") or path.endswith(".ssa"):
        return "text/x-ssa"
    return "text/plain"


def decode_xor_playlist(body: str, key: bytes) -> str:
    """Undo flixcloud's playlist wrapping: base64(XOR(text, key)).

    Clear playlists (already ``#EXTM3U``) pass through untouched.
    """
    if body.lstrip().startswith("#EXTM3U") or not key:
        return body
    raw = base64.b64decode(body.strip())
    return bytes(c ^ key[i % len(key)] for i, c in enumerate(raw)).decode("utf-8")


def _decoded(body: bytes, pk: str) -> str | None:
    """A playlist body as text, XOR-unwrapped with *pk* when it is wrapped.
    None when the unwrapping fails."""
    text = body.decode("utf-8", "replace")
    if not pk:
        return text
    try:
        return decode_xor_playlist(text, base64.b64decode(pk))
    except Exception:  # noqa: BLE001
        return None


_TAG_URI_RE = re.compile(r'URI="([^"]+)"')


def _key_uris(text: str, base_url: str) -> list[str]:
    """The distinct http(s) AES key URLs a playlist names, in order."""
    found: list[str] = []
    for line in text.splitlines():
        if not line.startswith(("#EXT-X-KEY", "#EXT-X-SESSION-KEY")):
            continue
        m = _TAG_URI_RE.search(line)
        if not m:
            continue
        url = urljoin(base_url, m.group(1))
        if url.startswith(("http://", "https://")) and url not in found:
            found.append(url)
    return found


def _first_segment(text: str, base_url: str) -> str | None:
    """The first segment URL of a media playlist; None for a master playlist
    (its lines name playlists) or one with no http(s) segment."""
    if "#EXTINF" not in text:
        return None
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            url = urljoin(base_url, s)
            return url if url.startswith(("http://", "https://")) else None
    return None


def strip_media_prefix(data: bytes) -> bytes:
    """Strip a decoy prefix (e.g. a fake PNG header) before real MPEG-TS.

    Idempotent: clean TS (offset 0) and non-TS payloads are returned unchanged.
    """
    if data[:8] == _PNG_MAGIC:
        off = _find_ts_offset(data)
        return data[off:] if off > 0 else data
    # Not a PNG wrapper — leave it alone (already clean, or fMP4 we don't touch).
    return data


class _QuietServer(ThreadingHTTPServer):
    """``ThreadingHTTPServer`` whose handler errors go to the log, not stderr.

    The stock ``handle_error`` prints a full traceback to stderr. mpv drops
    keep-alive connections whenever it seeks or stops (``ConnectionAbortedError``
    / WinError 10053 on Windows), and that text landed on the terminal under the
    TUI and corrupted the screen. A dropped connection is routine; anything else
    is a bug worth a traceback -- in the log file, where it can be found.
    """

    daemon_threads = True

    def handle_error(self, request, client_address) -> None:  # noqa: ARG002
        exc = sys.exc_info()[1]
        if isinstance(exc, OSError):  # ConnectionError and friends
            log.debug("proxy: connection from %s dropped: %s", client_address, exc)
        elif getattr(self, "closing", False):
            log.debug("proxy: request abandoned while stopping: %r", exc)
        else:
            log.warning("proxy: unhandled error serving %s", client_address,
                        exc_info=True)

    def server_close(self) -> None:
        self.closing = True
        super().server_close()


@dataclass(eq=False)
class _PlaylistSlot:
    """One playlist fetch, shared by everyone who asks for that URL meanwhile."""

    done: threading.Event = field(default_factory=threading.Event)
    result: tuple[int, bytes] | None = None
    at: float = 0.0  # when it landed (monotonic)


def _keepable(text: str) -> bool:
    """A playlist that reads the same next time: a master, or a finished
    media playlist. A live one grows, so it is never kept."""
    return "#EXT-X-ENDLIST" in text or "#EXT-X-STREAM-INF" in text


def _matches(host: str, names: tuple[str, ...]) -> bool:
    return any(name in host for name in names)


class DeobfuscatingProxy:
    """Rewrites obfuscated-CDN streams to play through a local strip-proxy."""

    def __init__(self) -> None:
        self._server: _QuietServer | None = None
        self._thread: threading.Thread | None = None
        self._base: str | None = None
        self._client = self._new_client()
        self._prefetch = SegmentPrefetcher(self._fetch_segment)
        self._ranged = self._new_ranged()
        self._lock = threading.Lock()
        self._playlists: dict[str, _PlaylistSlot] = {}  # upstream url -> fetch
        self._playlists_lock = threading.Lock()
        self._conns_warmed: dict[str, float] = {}  # host -> when, see _warm_connections
        # The URL to fetch comes from the query string, so without this the
        # proxy is a forwarding proxy on loopback with no door on it: while an
        # episode plays, any other process on the machine could point it at a
        # router page, a metadata endpoint or anything else that trusts
        # localhost, and read the response back. One secret per process, handed
        # out only inside the URLs we generate. The random port is not a
        # control — enumerating listening ports is not an obstacle.
        #
        # What this does and does not buy, stated plainly: it shuts out anyone
        # who has only found the port, which is the whole of the scanning and
        # browser-originated case. It does not shut out a local user who can
        # read our process list, because the proxied URL is passed to mpv as a
        # command-line argument and the token rides along in it. Closing that
        # too means not putting the URL in argv at all, which is a larger
        # change than this one.
        self._token = secrets.token_urlsafe(32)

    @staticmethod
    def _new_client() -> httpx.Client:
        return httpx.Client(
            headers={"User-Agent": AGENT}, follow_redirects=True,
            timeout=httpx.Timeout(25.0, connect=_CONNECT_TIMEOUT_S),
            # Ranged fetches keep up to _RANGE_CONNECTIONS pieces in flight plus
            # one first range per segment; kept open, the next piece skips the
            # TLS handshake (0.4 s at best, 2-20 s for one in four).
            limits=httpx.Limits(max_keepalive_connections=_RANGE_CONNECTIONS + 16),
        )

    def _new_ranged(self) -> RangedFetcher:
        return RangedFetcher(
            lambda: self._client, connections=_RANGE_CONNECTIONS, reserve=_RANGE_RESERVE,
            piece=_RANGE_PIECE, piece_deadline_s=_RANGE_PIECE_DEADLINE_S,
            connect_timeout_s=_CONNECT_TIMEOUT_S,
        )

    # -- public API --------------------------------------------------------- #
    def rewrite(self, stream: Stream) -> Stream:
        """Return a proxied Stream if its host needs de-obfuscation, else the
        stream unchanged."""
        host = urlsplit(stream.url).netloc
        if not (stream.obfuscated or _matches(host, _OBFUSCATED_HOSTS + _RANGED_HOSTS)):
            return stream
        self._ensure_started()
        referer = stream.headers.get("Referer") or stream.headers.get("referer") or ""
        # Subtitle files on this CDN are referer-gated (403 without one). Since
        # the proxied stream carries no headers, route the subtitle URLs through
        # the proxy too so they inherit the referer — otherwise mpv silently
        # fails to load them and no subs appear.
        subs = tuple(
            replace(sub, url=self._proxy_url(sub.url, referer, kind="sub"))
            for sub in stream.subtitles
        )
        # Headers are baked into the proxy now, so mpv needs none.
        kind = "pl" if stream.playlist_key else None
        pk = stream.playlist_key or ""
        audio_url = (
            self._proxy_url(stream.audio_url, referer, kind=kind, pk=pk)
            if stream.audio_url else None
        )
        return replace(
            stream,
            url=self._proxy_url(stream.url, referer, kind=kind, pk=pk),
            headers={}, subtitles=subs, audio_url=audio_url,
        )

    def warm(self, stream: Stream) -> None:
        """Start fetching a proxied stream's playlists now, in the background,
        so they are in hand when the player asks.

        The player fetches the video playlist, then the audio one, each only
        after the one before it is done; fetched here they arrive together, and
        start while the player is still being launched. Returns at once. A
        stream that is not routed through this proxy is left alone.
        """
        base = self._base
        if base is None:
            return
        for url in (stream.url, stream.audio_url):
            if not url or not url.startswith(base + "/"):
                continue
            try:
                qs = parse_qs(urlsplit(url).query)
                real = base64.urlsafe_b64decode(qs["u"][0]).decode()
                referer = base64.urlsafe_b64decode(qs.get("r", [""])[0] or "").decode()
                pk = base64.urlsafe_b64decode(qs.get("x", [""])[0] or "").decode()
            except Exception:  # noqa: BLE001 -- not one of ours after all
                continue
            headers = {"Referer": referer} if referer else None
            threading.Thread(
                target=self._warm_one, args=(real, headers, pk), daemon=True,
                name="anime-sh-proxy-warm",
            ).start()

    def _warm_one(self, real: str, headers: dict | None, pk: str) -> None:
        try:
            self._fetch_playlist(real, headers, pk)
        except Exception as e:  # noqa: BLE001 -- the player will ask again
            log.debug("warming %s failed: %s", real[:60], e)

    def stop(self) -> None:
        """Stop serving and release everything. Safe to call twice, and a later
        ``rewrite()`` starts a fresh server (its URLs are valid, not dead)."""
        with self._lock:
            server, thread = self._server, self._thread
            self._server = self._thread = None
            self._base = None  # rewrite() after this must not hand out dead URLs
            client = self._client
            prefetch = self._prefetch
            ranged = self._ranged
        with self._playlists_lock:
            slots = list(self._playlists.values())
            self._playlists.clear()  # they point at this server's URLs
        for slot in slots:
            slot.done.set()  # anyone still waiting fetches for itself
        prefetch.close()  # no more read-ahead; anyone waiting on it is released
        ranged.close()  # queued pieces are dropped
        if server is not None:
            server.closing = True  # type: ignore[attr-defined]  # quiet in-flight failures
            # shutdown() waits for serve_forever() to notice, so only call it
            # for a loop that is running -- on a server whose thread never
            # started it would wait forever.
            if thread is not None and thread.is_alive():
                server.shutdown()
            server.server_close()  # release the listening socket
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2)
        # Closing the client also aborts handler threads still reading from a
        # stalled origin, rather than leaving them for the 25 s read timeout.
        # Those handlers log at debug and finish; nothing waits on them.
        client.close()

    # -- server ------------------------------------------------------------- #
    def _ensure_started(self) -> str:
        with self._lock:
            if self._base is not None:
                return self._base
            proxy = self
            if self._client.is_closed:  # restarting after stop()
                self._client = self._new_client()
                self._prefetch = SegmentPrefetcher(self._fetch_segment)
                self._ranged = self._new_ranged()

            class Handler(BaseHTTPRequestHandler):
                # HTTP/1.0 — the default — closes the socket after every
                # response, so mpv paid a fresh TCP handshake for every segment
                # of the episode. Every response path here sets Content-Length,
                # which is what makes keep-alive safe to turn on.
                protocol_version = "HTTP/1.1"

                def log_message(self, *a):  # silence access log
                    pass

                def do_GET(self):
                    # mpv routinely aborts connections when it seeks or stops;
                    # swallow the resulting socket errors so no traceback prints.
                    try:
                        proxy._handle(self)
                    except OSError:  # BrokenPipe / ConnectionReset / Aborted ...
                        self.close_connection = True

            server = _QuietServer(("127.0.0.1", 0), Handler)
            server.closing = False  # type: ignore[attr-defined]
            self._server = server
            port = server.server_address[1]
            self._base = f"http://127.0.0.1:{port}"
            # A short poll interval keeps stop() from waiting half a second.
            self._thread = threading.Thread(
                target=lambda: server.serve_forever(poll_interval=0.05),
                daemon=True, name="anime-sh-proxy",
            )
            self._thread.start()
            log.debug("de-obfuscating proxy started at %s", self._base)
            return self._base

    def _proxy_url(
        self, real_url: str, referer: str, kind: str | None = None, pk: str = ""
    ) -> str:
        base = self._base
        if base is None:  # stopped while a request was in flight
            raise RuntimeError("proxy stopped")
        u = base64.urlsafe_b64encode(real_url.encode()).decode()
        r = base64.urlsafe_b64encode(referer.encode()).decode()
        suffix = f"&k={kind}" if kind else ""
        if pk:  # playlist XOR key, needed again for every child playlist
            suffix += "&x=" + base64.urlsafe_b64encode(pk.encode()).decode()
        # Every proxied URL is built here — including the children of a
        # rewritten playlist — so carrying the token here is what makes the
        # check in _handle safe to apply to all of them.
        return f"{base}/s?u={u}&r={r}{suffix}&t={self._token}"

    def _handle(self, req: BaseHTTPRequestHandler) -> None:
        try:
            qs = parse_qs(urlsplit(req.path).query)
            # Checked before anything is decoded, and with compare_digest so a
            # wrong token cannot be narrowed down by timing. 404 rather than 403:
            # a caller who does not have the token learns nothing about what is
            # listening here.
            if not secrets.compare_digest(qs.get("t", [""])[0], self._token):
                req.send_error(404)
                return
            real = base64.urlsafe_b64decode(qs["u"][0]).decode()
            referer = base64.urlsafe_b64decode(qs.get("r", [b""])[0] or "").decode()
            kind = qs.get("k", [""])[0]
            pk = base64.urlsafe_b64decode(qs.get("x", [""])[0] or "").decode()
        except Exception:
            req.send_error(400)
            return
        headers = {"Referer": referer} if referer else None

        # Playlists and subtitles are small and have to be read whole — one is
        # rewritten, the other sniffed. A media segment is neither: it is the
        # thing being watched, and buffering all of it before sending a byte
        # added a full segment of latency to every segment, which is what turned
        # a fast connection into a stalling one.
        fetched: tuple[int, bytes] | None = None
        if kind == "pl" or (kind not in ("sub", "key") and self._is_known_playlist(real)):
            # A clear (unwrapped) playlist carries no kind; it is known once it
            # has been fetched -- or warmed -- through here.
            fetched = self._fetch_playlist(real, headers, pk)
        elif kind == "key":
            fetched = self._fetch_key(real, headers)
        if (fetched is None and kind not in ("sub", "pl", "key")
                and _matches(urlsplit(real).netloc, _RANGED_HOSTS)
                and self._prefetch.touch(real, headers) is not True):
            # Not in hand yet: relay its pieces in order as they land rather
            # than wait for all of them. touch() still moves the read-ahead.
            served = self._relay_ranged(req, real, headers)
            if served is True:
                return
            fetched = served or None
        if fetched is None and kind not in ("sub", "pl", "key"):
            # A segment of a playlist that came through here is fetched ahead
            # of mpv, several at a time, and is already in hand (or on its way)
            # by the time mpv asks. Anything else is relayed as it arrives.
            fetched = self._prefetch.get(real, headers)
        if fetched is None and kind not in ("sub", "pl", "key"):
            try:
                served = self._stream_segment(req, real, headers)
            except OSError:  # BrokenPipe / ConnectionReset / Aborted: mpv left
                req.close_connection = True
                return
            except Exception as e:  # noqa: BLE001 -- only before any byte went out
                log.debug("streaming %s failed, falling back to buffered: %s",
                          real[:60], e)
                served = None
            if served is True:
                return
            # The stream path read the whole response when it could not relay
            # it; handle that copy instead of asking the CDN a second time.
            fetched = served or None

        if fetched is None:
            try:
                resp = self._client.get(real, headers=headers)
                fetched = (resp.status_code, resp.content)
            except Exception as e:  # noqa: BLE001
                log.debug("proxy fetch failed for %s: %s", real[:60], e)
                with contextlib.suppress(OSError):
                    req.send_error(502)
                return
        status_code, body = fetched

        # An error page is not a segment. Relaying a 403/500 HTML body as
        # "200 video/mp2t" made mpv fail on garbage it could not explain, and
        # (for a playlist) tried to rewrite it. Say what upstream said: its own
        # 4xx as is, anything else that is not a success as a bad gateway.
        if not 200 <= status_code < 300:
            status = status_code if 400 <= status_code < 500 else 502
            log.debug("proxy upstream %s answered %s", real[:60], status_code)
            with contextlib.suppress(OSError):
                req.send_error(status)
            return

        # Subtitles are plain text (WEBVTT/SRT): pass them through untouched with
        # a subtitle content-type — never run them through the TS de-obfuscator.
        if kind == "sub":
            self._respond(req, body, _subtitle_content_type(real))
        elif kind == "key":  # AES-128 key: raw bytes, never touched
            self._respond(req, body, "application/octet-stream")
        elif kind == "pl" or body.lstrip()[:7] == b"#EXTM3U":
            text = _decoded(body, pk)
            if text is None:
                log.debug("playlist XOR decode failed for %s", real[:60])
                with contextlib.suppress(OSError):
                    req.send_error(502)
                return
            if kind != "pl":
                self._remember_playlist(real, (status_code, body), text, headers)
            payload = self._rewrite_playlist(text, real, referer, pk)
            self._respond(req, payload.encode(), "application/vnd.apple.mpegurl")
        else:
            self._respond(req, strip_media_prefix(body), "video/mp2t")

    # -- playlists ---------------------------------------------------------- #
    def _is_known_playlist(self, url: str) -> bool:
        with self._playlists_lock:
            return url in self._playlists

    def _fetch_playlist(
        self, url: str, headers: dict | None, pk: str = ""
    ) -> tuple[int, bytes] | None:
        """The upstream ``(status, body)`` of a playlist, fetched at most once
        while it is fresh (see _fetch_shared). The AES keys a kept playlist
        names are sent for at once: mpv asks for one only after it has read the
        playlist, and on flixcloud that was another 1.1 s trip each."""
        def keep(fetched: tuple[int, bytes]) -> bool:
            text = _decoded(fetched[1], pk)
            if text is None or not _keepable(text):
                return False
            self._warm_keys(text, url, headers)
            self._warm_connections(text, url, headers)
            return True

        return self._fetch_shared(url, headers, keep)

    def _fetch_key(self, url: str, headers: dict | None) -> tuple[int, bytes] | None:
        """An AES-128 key: the same bytes every time it is asked for."""
        return self._fetch_shared(
            url, headers, lambda f: 0 < len(f[1]) <= _KEY_MAX_BYTES)

    def _warm_keys(self, text: str, url: str, headers: dict | None) -> None:
        for key_url in _key_uris(text, url)[:_KEYS_WARMED]:
            threading.Thread(
                target=self._warm_key, args=(key_url, headers), daemon=True,
                name="anime-sh-proxy-key",
            ).start()

    def _warm_connections(self, text: str, url: str, headers: dict | None) -> None:
        """Open _CONNS_WARMED connections to a ranged host's segment server
        now, in the background, so mpv's first pieces find them open."""
        seg = _first_segment(text, url)
        if seg is None:
            return
        host = urlsplit(seg).netloc
        if not _matches(host, _RANGED_HOSTS):
            return
        now = time.monotonic()
        with self._lock:
            last = self._conns_warmed.get(host)
            if last is not None and now - last < _CONNS_WARM_EVERY_S:
                return  # the video and audio playlists name the same host
            self._conns_warmed[host] = now
        for _ in range(_CONNS_WARMED):
            threading.Thread(
                target=self._open_connection, args=(seg, headers), daemon=True,
                name="anime-sh-proxy-conn",
            ).start()

    def _open_connection(self, url: str, headers: dict | None) -> None:
        """Ask for one byte of *url*: the point is the connection it leaves in
        the pool. A server that sends the whole file instead is hung up on."""
        try:
            with self._client.stream(
                "GET", url, headers={**(headers or {}), "Range": "bytes=0-0"},
            ) as resp:
                if resp.status_code == 206:
                    resp.read()  # read to the end, or the connection is dropped
        except Exception as e:  # noqa: BLE001 -- only ever a head start
            log.debug("opening a connection to %s failed: %s", url[:60], e)

    def _warm_key(self, url: str, headers: dict | None) -> None:
        try:
            self._fetch_key(url, headers)
        except Exception as e:  # noqa: BLE001 -- mpv will ask for it again
            log.debug("warming key %s failed: %s", url[:60], e)

    def _fetch_shared(
        self, url: str, headers: dict | None,
        keep: Callable[[tuple[int, bytes]], bool],
    ) -> tuple[int, bytes] | None:
        """The upstream ``(status, body)`` of *url*: from the cache when it was
        fetched lately, from a fetch already under way when there is one, and
        from the CDN otherwise. A success *keep* approves stays for
        _PLAYLIST_TTL_S. None when a fetch it waited on failed -- the caller
        then asks the CDN itself."""
        now = time.monotonic()
        with self._playlists_lock:
            slot = self._playlists.get(url)
            if slot is not None and slot.done.is_set() and (
                slot.result is None or now - slot.at > _PLAYLIST_TTL_S
            ):
                del self._playlists[url]
                slot = None
            owner = slot is None
            if owner:
                slot = self._playlists[url] = _PlaylistSlot()
        assert slot is not None
        if not owner:
            if not slot.done.wait(_PLAYLIST_WAIT_S):
                return None
            return slot.result
        result: tuple[int, bytes] | None = None
        try:
            resp = self._client.get(url, headers=headers)
            result = (resp.status_code, resp.content)
        except Exception as e:  # noqa: BLE001 -- the caller retries or says 502
            log.debug("fetch failed for %s: %s", url[:60], e)
        kept = False
        try:
            kept = result is not None and 200 <= result[0] < 300 and keep(result)
        finally:
            with self._playlists_lock:
                slot.result = result
                slot.at = time.monotonic()
                if not kept and self._playlists.get(url) is slot:
                    del self._playlists[url]
                elif kept:
                    self._trim_playlists()
            slot.done.set()
        return result

    def _remember_playlist(
        self, url: str, fetched: tuple[int, bytes], text: str, headers: dict | None
    ) -> None:
        """Keep a playlist that came in on the segment path (a clear one, whose
        URL said nothing), so the player's second request for it is answered
        from here."""
        if not (200 <= fetched[0] < 300 and _keepable(text)):
            return
        with self._playlists_lock:
            if url in self._playlists:
                return
            slot = _PlaylistSlot(result=fetched, at=time.monotonic())
            slot.done.set()
            self._playlists[url] = slot
            self._trim_playlists()
        self._warm_keys(text, url, headers)

    def _trim_playlists(self) -> None:
        """Drop the oldest finished entries past the cap. Caller holds the lock."""
        if len(self._playlists) <= _PLAYLIST_CACHE_MAX:
            return
        finished = sorted(
            (s.at, u) for u, s in self._playlists.items() if s.done.is_set())
        for _at, u in finished[: len(self._playlists) - _PLAYLIST_CACHE_MAX]:
            del self._playlists[u]

    def _fetch_segment(self, url: str, headers: dict | None) -> tuple[int, bytes]:
        """One whole-segment GET for the read-ahead, bounded in wall-clock time
        as well as per read. Raises on a deadline or network error; the
        prefetcher retries."""
        deadline = time.monotonic() + _SEGMENT_DEADLINE_S
        if _matches(urlsplit(url).netloc, _RANGED_HOSTS):
            return self._ranged.fetch(url, headers, deadline)
        with self._client.stream(
            "GET", url, headers=headers, timeout=_SEGMENT_TIMEOUT
        ) as resp:
            parts: list[bytes] = []
            for chunk in resp.iter_bytes(_STREAM_CHUNK):
                parts.append(chunk)
                if time.monotonic() > deadline:
                    raise TimeoutError(
                        f"segment not done after {_SEGMENT_DEADLINE_S:.0f} s"
                    )
            return resp.status_code, b"".join(parts)

    def _relay_ranged(
        self, req, url: str, headers: dict | None
    ) -> bool | tuple[int, bytes] | None:
        """Relay a ranged-host segment to mpv in order as its pieces land.

        True when served here; the upstream ``(status, body)`` when it is not a
        segment to relay (an error, a playlist); None when it could not be
        started, for the caller to fetch it another way. Once the 200 is out, a
        failed piece closes the connection: Content-Length promised it.
        """
        deadline = time.monotonic() + _SEGMENT_DEADLINE_S
        try:
            seg = self._ranged.open(url, headers, deadline)
        except Exception as e:  # noqa: BLE001
            log.debug("ranged relay of %s did not start: %s", url[:60], e)
            return None
        with seg:
            parts = seg.parts()
            try:
                head = next(parts, b"")
            except Exception as e:  # noqa: BLE001 -- nothing sent yet
                log.debug("ranged relay of %s failed: %s", url[:60], e)
                return None
            if not 200 <= seg.status < 300:
                return seg.status, head
            offset = _find_ts_offset(head) if head[:8] == _PNG_MAGIC else 0
            if head.lstrip()[:7] == b"#EXTM3U" or seg.length - offset < 0:
                try:
                    return seg.status, head + b"".join(parts)
                except Exception:  # noqa: BLE001
                    return None
            req.send_response(200)
            req.send_header("Content-Type", "video/mp2t")
            req.send_header("Content-Length", str(seg.length - offset))
            req.end_headers()
            try:
                req.wfile.write(head[offset:])
                for part in parts:
                    req.wfile.write(part)
            except Exception as e:  # noqa: BLE001 -- mpv left, or a piece failed
                # The 200 and its length are out: all that is left is to hang
                # up, and mpv asks for the segment again.
                log.debug("ranged relay of %s broke: %s", url[:60], e)
                req.close_connection = True
            return True

    def _stream_segment(
        self, req, url: str, headers: dict | None
    ) -> bool | tuple[int, bytes]:
        """Relay a media segment as it arrives, stripping the decoy prefix.

        Returns True when the response was fully served here. Otherwise it
        returns the upstream ``(status, body)``, read whole, for the buffered
        path to handle. Falling back rather than guessing is deliberate: every
        such case is one where the *framing* would be uncertain, and a wrong
        Content-Length on a keep-alive connection desynchronises every request
        after it. The body is handed over rather than fetched again, which used
        to cost a second round trip for every playlist and chunked segment.

        Only the first ~96 KB has to be in hand to find the prefix — the decoy
        header is a couple of hundred bytes — so the rest goes straight out as it
        comes in, instead of the whole segment being downloaded before mpv sees a
        byte of it.
        """
        with self._client.stream("GET", url, headers=headers) as resp:
            declared = resp.headers.get("Content-Length")
            # httpx decodes gzip/br on the way in, so a compressed response's
            # Content-Length counts bytes that are not the ones relayed.
            encoded = resp.headers.get("Content-Encoding", "identity").lower() != "identity"
            if resp.status_code != 200 or declared is None or encoded:
                return resp.status_code, resp.read()
            try:
                upstream_len = int(declared)
            except ValueError:
                return resp.status_code, resp.read()

            chunks = resp.iter_bytes(_STREAM_CHUNK)
            head = b""
            for chunk in chunks:
                head += chunk
                if len(head) >= _HEAD_BYTES:
                    break

            offset = _find_ts_offset(head) if head[:8] == _PNG_MAGIC else 0
            length = upstream_len - offset
            # A variant playlist can arrive on a URL we expected to be a segment;
            # it needs rewriting, which is the buffered path's job.
            if head.lstrip()[:7] == b"#EXTM3U" or length < 0:
                return resp.status_code, head + b"".join(chunks)

            req.send_response(200)
            req.send_header("Content-Type", "video/mp2t")
            req.send_header("Content-Length", str(length))
            req.end_headers()
            # From here the response is on the wire. Whatever happens next, no
            # second response may follow on this socket: the old fall-through
            # to the buffered path wrote a fresh "200" into the middle of a
            # half-sent segment.
            try:
                req.wfile.write(head[offset:])
                for chunk in chunks:
                    req.wfile.write(chunk)
            except OSError:
                raise  # mpv left; the caller closes the connection
            except Exception as e:  # noqa: BLE001 -- upstream died mid-segment
                log.debug("segment %s broke after %d header bytes sent: %s",
                          url[:60], len(head), e)
                # Content-Length promised more than will arrive: closing is the
                # only honest way to say so.
                req.close_connection = True
            return True

    def _rewrite_playlist(self, text: str, base_url: str, referer: str, pk: str = "") -> str:
        """Point every URI in a playlist back at the proxy.

        Bare lines are variants or segments; ``URI="…"`` attributes inside tags
        are audio/subtitle renditions (child playlists) or AES-128 keys. Child
        playlists carry the XOR key forward so they decode too.
        """
        out: list[str] = []
        segments: list[str] = []
        next_is_playlist = False
        for line in text.splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                absolute = urljoin(base_url, s)
                is_pl = next_is_playlist or ".m3u8" in s.split("?")[0]
                if not is_pl:
                    segments.append(absolute)
                out.append(self._proxy_url(absolute, referer, "pl" if is_pl else None, pk if is_pl else ""))
                next_is_playlist = False
                continue
            if s.startswith("#EXT-X-STREAM-INF"):
                next_is_playlist = True
            if 'URI="' in s:
                kind = "key" if s.startswith(("#EXT-X-KEY", "#EXT-X-SESSION-KEY")) else (
                    None if s.startswith("#EXT-X-MAP") else "pl")
                def _replace_uri(m: re.Match[str]) -> str:
                    target = urljoin(base_url, m.group(1))
                    key_extra = pk if kind == "pl" else ""
                    return f'URI="{self._proxy_url(target, referer, kind, key_extra)}"'

                line = _TAG_URI_RE.sub(_replace_uri, line)
            out.append(line)
        if segments and "#EXTINF" in text:  # a media playlist: its play order
            self._prefetch.register(base_url, segments)
        return "\n".join(out) + "\n"

    def _respond(self, req: BaseHTTPRequestHandler, data: bytes, content_type: str) -> None:
        try:
            req.send_response(200)
            req.send_header("Content-Type", content_type)
            req.send_header("Content-Length", str(len(data)))
            req.end_headers()
            req.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass  # mpv seeked/closed; harmless
