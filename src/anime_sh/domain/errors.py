"""Domain error hierarchy.

These are the *typed* failures the orchestration layer catches to drive the
resolver / provider fallback chains. A resolver raising :class:`ResolverError`
means "try the next host"; a provider raising :class:`ProviderError` means
"try the next provider". Neither should ever reach the user as a traceback.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


class AnimeShError(Exception):
    """Base class for everything anime-sh raises deliberately."""


class ConfigError(AnimeShError):
    """Invalid or unloadable configuration."""


class MetadataError(AnimeShError):
    """The metadata source (AniList) failed."""


class ProviderError(AnimeShError):
    """A provider failed to match, list episodes, or produce candidates."""


class ProviderTimeout(ProviderError):
    """A provider exceeded its per-call deadline. Not a hard failure."""


class ProviderUnavailable(ProviderError):
    """Provider circuit breaker is open; skip without calling."""


class ResolverError(AnimeShError):
    """A resolver could not turn a candidate into a playable stream."""


#: What happened to one step of the playback fallback walk.
ATTEMPT_OUTCOMES = (
    "no_episode",        # provider matched the show but does not list this episode
    "episodes_failed",   # provider's episode list errored or timed out
    "no_candidates",     # episode listed, but the page gave no hosts
    "unresolved",        # hosts listed, none resolved to a live stream
    "player_error",      # the player refused / crashed before the first frame
    "start_timeout",     # the player opened it but no frame inside the window
    "duplicate",         # same stream URL as one already tried; skipped
)

#: Why a whole walk ended without playing anything.
NO_STREAM_REASONS = (
    "unreleased",  # nothing has aired yet
    "no_match",    # no provider has the show at all
    "unreachable", # nothing found, and some providers did not answer
    "no_episode",  # providers have the show, none lists this episode
    "no_dub",      # dub requested and no provider has a dub of it
    "exhausted",   # streams/hosts existed, none of them played
)


@dataclass(frozen=True, slots=True)
class PlaybackAttempt:
    """One step of the fallback walk, kept so the user can be told what was
    tried instead of a bare "no source worked"."""

    provider: str
    host: str | None
    outcome: str  # one of ATTEMPT_OUTCOMES
    detail: str = ""

    def label(self) -> str:
        where = f"{self.provider}/{self.host}" if self.host else self.provider
        what = {
            "no_episode": "doesn't list it",
            "episodes_failed": "episode list failed",
            "no_candidates": "no hosts on the page",
            "unresolved": "no host resolved",
            "player_error": "player error",
            "start_timeout": "didn't start in time",
            "duplicate": "same stream as before",
        }.get(self.outcome, self.outcome)
        return f"{where}: {what}" + (f" ({self.detail})" if self.detail else "")


class NoStreamsFound(AnimeShError):
    """Every provider and resolver was exhausted without a playable stream.

    ``reason`` (one of NO_STREAM_REASONS) says why the walk ended and
    ``attempts`` lists what was tried, best-first, so a UI can say
    "anikoto/megaplay: didn't start in time; hianime: doesn't list it" and offer
    the right next step. Both default so ``NoStreamsFound("msg")`` keeps working.
    """

    def __init__(
        self,
        message: str = "",
        *,
        reason: str = "exhausted",
        attempts: Iterable[PlaybackAttempt] = (),
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.attempts: tuple[PlaybackAttempt, ...] = tuple(attempts)

    def summary(self, limit: int = 4) -> str:
        """Short one-line "what was tried", or "" when nothing was."""
        real = [a.label() for a in self.attempts if a.outcome != "duplicate"]
        shown = real[:limit]
        more = len(real) - len(shown)
        if not shown:
            return ""
        return "; ".join(shown) + (f"; +{more} more" if more > 0 else "")


class NoDubAvailable(NoStreamsFound):
    """Dub requested and no provider has an English dub of this show/episode.
    The one failure where opening the source picker is the right next step."""

    def __init__(self, message: str = "", *, attempts: Iterable[PlaybackAttempt] = ()) -> None:
        super().__init__(message, reason="no_dub", attempts=attempts)


class PlayerError(AnimeShError):
    """The player could not be launched or crashed."""


class PlayerUnavailable(PlayerError):
    """The configured player binary is not installed / not found."""
