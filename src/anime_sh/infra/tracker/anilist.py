"""AniList list-sync tracker — push/pull watch progress over GraphQL.

Auth is OAuth2 *implicit grant*: the user authorises a client they register once
(anilist.co/settings/developer) and pastes back the access token. anime-sh never
sees the user's password, only the token. See :func:`authorize_url` /
:func:`extract_token` for the browser handshake, and
:mod:`anime_sh.infra.tracker.tokens` for storage.

The tracker maps AniList's ``MediaList`` rows onto the domain
:class:`~anime_sh.domain.models.WatchProgress` (episode = list ``progress``), so
imported history flows through the same library as local playback.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlencode

from ...domain.errors import MetadataError
from ...domain.models import Anime, AnimeId, ListEntry, WatchProgress
from ..http import HttpClient, HttpError
from ..metadata.anilist import API, _to_anime

_AUTHORIZE = "https://anilist.co/api/v2/oauth/authorize"
_TOKEN = "https://anilist.co/api/v2/oauth/token"
# The out-of-band redirect AniList shows the code/token on, so no local server
# or custom redirect host is needed.
PIN_REDIRECT = "https://anilist.co/api/v2/oauth/pin"

_VIEWER_Q = "query { Viewer { id name } }"

# Set progress (and status) on the authenticated user's list for one media.
_SAVE_M = """
mutation ($mediaId: Int, $progress: Int, $status: MediaListStatus) {
  SaveMediaListEntry(mediaId: $mediaId, progress: $progress, status: $status) {
    id progress status
  }
}
"""

# Pull the user's whole anime list (every status), newest activity first.
_LIST_Q = """
query ($userId: Int) {
  MediaListCollection(userId: $userId, type: ANIME) {
    lists { entries {
      progress status updatedAt score(format: POINT_10_DECIMAL)
      media {
        id idMal
        title { romaji english native }
        synonyms format status episodes season seasonYear genres
        description(asHtml: false) coverImage { large } bannerImage duration
        averageScore popularity
        studios(isMain: true) { nodes { name isAnimationStudio } }
        nextAiringEpisode { episode airingAt }
      }
    } }
  }
}
"""

# Just the status and progress of each entry, for deciding what a push may
# overwrite. Kept
# separate from _LIST_Q on purpose: that one pulls descriptions, cover art and
# studios for every show, which is a lot of response to download when the only
# field wanted is one enum per entry.
_STATUSES_Q = """
query ($userId: Int) {
  MediaListCollection(userId: $userId, type: ANIME) {
    lists { entries { status progress media { id } } }
  }
}
"""

_SAVE_STATUS_M = """
mutation ($id: Int, $status: MediaListStatus) {
  SaveMediaListEntry(mediaId: $id, status: $status) { id status }
}
"""

_SAVE_SCORE_M = """
mutation ($id: Int, $scoreRaw: Int) {
  SaveMediaListEntry(mediaId: $id, scoreRaw: $scoreRaw) { id score }
}
"""

# Friendly status names ↔ AniList MediaListStatus.
STATUS_TO_ANILIST = {
    "watching": "CURRENT",
    "planning": "PLANNING",
    "completed": "COMPLETED",
    "paused": "PAUSED",
    "dropped": "DROPPED",
    "rewatching": "REPEATING",
}
STATUS_FROM_ANILIST = {v: k for k, v in STATUS_TO_ANILIST.items()}


def authorize_url(client_id: str, *, response_type: str = "code") -> str:
    """The AniList OAuth authorize URL to open in a browser.

    ``code`` (default) uses the auth-code + PIN flow: the redirect page shows a
    code the user pastes back, exchanged for a token via :func:`exchange_code`
    (needs the client secret). ``token`` uses implicit grant: the token itself
    comes back in the redirect fragment (no secret needed)."""
    params = {
        "client_id": client_id,
        "redirect_uri": PIN_REDIRECT,
        "response_type": response_type,
    }
    return f"{_AUTHORIZE}?{urlencode(params)}"


async def exchange_code(
    client_id: str, client_secret: str, code: str, http: HttpClient | None = None
) -> str:
    """Exchange an auth code (from the PIN page) for an access token.

    The client secret is used only here and never persisted."""
    own = http is None
    http = http or HttpClient(headers={"Accept": "application/json"})
    try:
        data = await http.post_json(
            _TOKEN,
            json={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": PIN_REDIRECT,
                "code": code.strip(),
            },
        )
    except HttpError as e:
        raise MetadataError(f"AniList token exchange failed: {e}") from e
    finally:
        if own:
            await http.aclose()
    token = (data or {}).get("access_token")
    if not token:
        raise MetadataError(f"AniList token exchange returned no token: {str(data)[:120]}")
    return token


def extract_token(pasted: str) -> str | None:
    """Pull the access token out of whatever the user pastes — the bare token,
    the full redirect URL, or just its ``#access_token=…`` fragment."""
    pasted = pasted.strip()
    if not pasted:
        return None
    m = re.search(r"access_token=([^&\s]+)", pasted)
    if m:
        return m.group(1)
    # A bare token: JWT-ish (three dot-separated segments), no spaces/URL bits.
    if " " not in pasted and "/" not in pasted and pasted.count(".") >= 2:
        return pasted
    return None


# Statuses a progress push must never overwrite. Dropping, pausing and
# rewatching are all deliberate states the user set on AniList; a catch-up push
# is about the episode number, and has no business deciding a show you dropped
# is one you are currently watching. REPEATING is here for a second reason: the
# site increments the rewatch counter when a repeat finishes, and this mutation
# does not touch that counter, so ending a rewatch here would lose the count.
_PRESERVED = frozenset({"DROPPED", "PAUSED", "REPEATING"})


def _status_for(progress: int, total: int | None, current: str | None = None) -> str:
    """The status to send with a progress push.

    ``current`` is the entry's existing status on AniList, when known.

    The finale is the one case that legitimately changes a plain status: you
    watched the last episode, the show is completed. Everything else either
    keeps a status the user chose, or — for an entry already COMPLETED whose
    episode count we do not know locally — keeps COMPLETED rather than
    reopening it. Without that last rule a show missing ``episode_count`` in the
    local cache came back as CURRENT on every push, so a finished series
    reappeared in the user's Watching list.
    """
    if current in _PRESERVED:
        return current
    if total and progress >= total:
        return "COMPLETED"
    if current == "COMPLETED":
        return "COMPLETED"
    return "CURRENT"


class AniListTracker:
    """Implements the :class:`~anime_sh.domain.ports.Tracker` port for AniList."""

    name = "anilist"

    def __init__(self, token: str, http: HttpClient | None = None) -> None:
        self._token = token
        self._http = http or HttpClient(
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
        )
        self._viewer_id: int | None = None
        # media id -> (existing MediaListStatus, existing progress), filled
        # lazily on the first push so a push knows what it must not overwrite.
        # None = not fetched yet, which is not the same as "the list is empty".
        self._entries: dict[int, tuple[str, int]] | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _query(self, query: str, variables: dict) -> dict:
        try:
            data = await self._http.post_json(
                API, json={"query": query, "variables": variables}
            )
        except HttpError as e:
            raise MetadataError(f"AniList sync request failed: {e}") from e
        if isinstance(data, dict) and data.get("errors"):
            raise MetadataError(f"AniList sync error: {data['errors']}")
        return data["data"]

    async def viewer(self) -> dict:
        """The authenticated user ``{id, name}`` — also validates the token."""
        data = await self._query(_VIEWER_Q, {})
        viewer = data.get("Viewer")
        if not viewer:
            raise MetadataError("AniList: token rejected (no viewer)")
        self._viewer_id = viewer["id"]
        return viewer

    async def push(
        self, progress: WatchProgress, *, total: int | None = None, lower: bool = False
    ) -> bool:
        """Set the user's AniList progress for one anime to ``progress.episode``.
        Returns whether anything was written.

        Never moves the entry backwards unless ``lower`` says to, and marks it COMPLETED when the
        episode is the known finale; a status the user chose (dropped, paused,
        rewatching, or an already-completed entry) is left alone. Best-effort:
        only whole-numbered episodes with an AniList id are pushed (AniList
        counts integers)."""
        media_id = progress.anime_id.anilist
        if media_id is None:
            return False
        if not float(progress.episode).is_integer():
            # Specials and recaps are numbered 5.5, 13.5 and so on — hianime
            # parses them straight off the page — and `int()` turned watching
            # one into "I have finished episode 5". A special is a thing you
            # watched, not a position in the season, and AniList's progress
            # field can only express the latter. Refusing is the honest answer;
            # truncating invents two episodes you did not watch.
            return False
        ep = int(progress.episode)
        if ep <= 0:
            return False
        existing = (await self._existing_entries()).get(media_id)
        if existing is not None and ep < existing[1] and not lower:
            # AniList sets progress to whatever you send, lower included. The
            # episode you just watched is not a statement about how far you are
            # overall, so rewatching episode 3 of a show you finished must not
            # report you as three episodes in. Equal is not backwards: pushing
            # the finale again is how a list stuck at CURRENT gets corrected.
            return False
        current = existing[0] if existing else None
        if lower and current == "COMPLETED":
            current = None  # five episodes in is not a finished show
        status = _status_for(ep, total, current)
        await self._query(
            _SAVE_M,
            {"mediaId": media_id, "progress": ep, "status": status},
        )
        # Keep the cache honest for the rest of this session: a tracker lives
        # as long as the process, and during playback that is many episodes.
        if self._entries is not None:
            self._entries[media_id] = (status, ep)
        return True

    async def _existing_entries(self) -> dict[int, tuple[str, int]]:
        """``{media id: (status, progress)}`` for the user, fetched once.

        Best-effort by design: if the list cannot be read, an empty mapping
        means pushes fall back to the old finale-or-CURRENT rule rather than
        failing outright. A push that sends the right episode with a status
        that is merely no better than before beats a push that sends nothing.

        A *failed* read is not cached, though, and that is the whole point of
        ``None`` meaning "not fetched yet". Caching the empty mapping took one
        rate-limited query and turned off the never-move-backwards guard for the
        rest of the process — which during a binge is every remaining episode,
        so a rewatch quietly rolled the real list back.
        """
        if self._entries is None:
            found: dict[int, tuple[str, int]] = {}
            try:
                if self._viewer_id is None:
                    await self.viewer()
                data = await self._query(_STATUSES_Q, {"userId": self._viewer_id})
                lists = (data.get("MediaListCollection") or {}).get("lists") or []
                for lst in lists:
                    for entry in lst.get("entries") or []:
                        mid = (entry.get("media") or {}).get("id")
                        status = entry.get("status")
                        if mid and status:
                            found[int(mid)] = (status, int(entry.get("progress") or 0))
            except Exception:
                return {}  # unread, so the next push asks again
            self._entries = found
        return self._entries

    async def pull(self) -> list[WatchProgress]:
        """The user's AniList list as domain progress rows (episode = list
        progress). :meth:`pull_with_media` also returns the show metadata."""
        return [wp for wp, _ in await self.pull_with_media()]

    async def pull_with_media(self) -> list[tuple[WatchProgress, Anime]]:
        out: list[tuple[WatchProgress, Anime]] = []
        for e in await self.fetch_list():
            out.append(
                (
                    WatchProgress(
                        anime_id=e.anime.id,
                        episode=float(e.progress),
                        position_s=0,
                        duration_s=0,
                        # A missing AniList updatedAt must sort *low*, not get
                        # stamped "now" — that made every sync bump such shows to
                        # the top and scramble Continue Watching's order.
                        updated_at=e.updated_at or datetime(1970, 1, 1, tzinfo=timezone.utc),
                        # AniList ``progress = N`` means N episodes are finished,
                        # so the N-th is completed (the detail screen then treats
                        # every earlier episode as watched too). ``> 0`` guards
                        # planning entries with no progress.
                        completed=e.progress > 0,
                    ),
                    e.anime,
                )
            )
        return out

    async def fetch_list(self) -> list[ListEntry]:
        """The user's whole anime list as :class:`ListEntry` rows (status +
        score), most-recently-updated first."""
        if self._viewer_id is None:
            await self.viewer()
        data = await self._query(_LIST_Q, {"userId": self._viewer_id})
        entries: list[ListEntry] = []
        collection = (data.get("MediaListCollection") or {}).get("lists") or []
        for lst in collection:
            for entry in lst.get("entries") or []:
                media = entry.get("media") or {}
                if not media.get("id"):
                    continue
                updated = entry.get("updatedAt") or 0
                entries.append(
                    ListEntry(
                        anime=_to_anime(media),
                        status=entry.get("status") or "PLANNING",
                        progress=int(entry.get("progress") or 0),
                        score=float(entry.get("score") or 0),
                        updated_at=datetime.fromtimestamp(updated, tz=timezone.utc)
                        if updated
                        else None,
                    )
                )
        entries.sort(key=lambda e: e.updated_at or datetime.min.replace(tzinfo=timezone.utc),
                     reverse=True)
        return entries

    async def set_status(self, media_id: int, status: str) -> None:
        """Set the list status. ``status`` is a friendly name (watching/…)."""
        anilist_status = STATUS_TO_ANILIST.get(status.lower())
        if anilist_status is None:
            raise MetadataError(
                f"unknown status {status!r} (use: {', '.join(STATUS_TO_ANILIST)})"
            )
        await self._query(_SAVE_STATUS_M, {"id": media_id, "status": anilist_status})

    async def set_score(self, media_id: int, score: float) -> None:
        """Set the score (0–10). Stored as scoreRaw (0–100) so it is independent
        of the user's AniList display format."""
        if not 0 <= score <= 10:
            raise MetadataError("score must be between 0 and 10")
        await self._query(
            _SAVE_SCORE_M, {"id": media_id, "scoreRaw": round(score * 10)}
        )
