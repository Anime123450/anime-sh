"""Deterministic, I/O-free ranking of streams and providers.

Kept pure so it is trivially unit-testable and can never be the reason a
search is slow. Everything here is a function of its arguments.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .models import Audio, Quality, Stream

if TYPE_CHECKING:
    from .hls import Variant

_QUALITY_RANK: dict[Quality, int] = {
    Quality.Q2160: 5,
    Quality.Q1080: 4,
    Quality.Q720: 3,
    Quality.Q480: 2,
    Quality.Q360: 1,
    Quality.UNKNOWN: 0,
}

_QUALITY_TARGETS: dict[str, Quality] = {
    "best": Quality.Q2160,
    "1080p": Quality.Q1080,
    "720p": Quality.Q720,
    "480p": Quality.Q480,
    "worst": Quality.Q360,
}


_QUALITY_HEIGHT: dict[Quality, int] = {
    Quality.Q2160: 2160,
    Quality.Q1080: 1080,
    Quality.Q720: 720,
    Quality.Q480: 480,
    Quality.Q360: 360,
    Quality.UNKNOWN: 0,
}

# Slack when comparing a measured height with a quality setting: a 1072-line
# encode is a 1080p one, not "above 720p, below 1080p".
_HEIGHT_SLACK = 40


def quality_height(q: Quality) -> int:
    """The nominal pixel height of a quality tier (0 for unknown)."""
    return _QUALITY_HEIGHT.get(q, 0)


def target_height(target: str) -> int:
    """The height a quality setting asks for ("best" asks for 2160)."""
    return quality_height(_QUALITY_TARGETS.get(target, Quality.Q1080))


def height_fit(height: int, target: str = "best") -> int:
    """How well a stream ``height`` lines tall suits the quality setting.

    Higher is better and an unknown height (0) always scores 0, below every
    measured one. ``best`` wants the tallest, ``worst`` the shortest, and a
    specific setting ("720p") the tallest at or under it, then the shortest
    over it -- the same rule :func:`pick_stream` applies to labels, applied
    to measured heights so it can compare sources whose labels all say
    "unknown".
    """
    if height <= 0:
        return 0
    if target == "best":
        return 100_000 + height
    if target == "worst":
        return 100_000 - height
    want = target_height(target)
    if height <= want + _HEIGHT_SLACK:
        return 100_000 + height
    return 50_000 - height


def pick_variant(variants: "list[Variant]", target: str = "best") -> "Variant | None":
    """The master variant the quality setting asks for.

    By measured height first, then by declared bandwidth: two 1080p variants
    differ in bitrate, and a master that declares no resolution at all still
    gives up its richest variant instead of whichever it listed first.
    """
    if not variants:
        return None
    sign = -1 if target == "worst" else 1
    return max(
        variants,
        key=lambda v: (
            height_fit(v.height or quality_height(v.quality), target),
            sign * v.bandwidth,
        ),
    )


def quality_score(q: Quality) -> int:
    return _QUALITY_RANK.get(q, 0)


def pick_stream(streams: list[Stream], target: str = "best") -> Stream | None:
    """Choose the stream closest to the desired quality.

    ``best`` / ``worst`` pick the extreme available; a specific quality picks
    the closest match, preferring not to exceed the requested ceiling.
    """
    if not streams:
        return None
    if target == "best":
        return max(streams, key=lambda s: quality_score(s.quality))
    if target == "worst":
        return min(streams, key=lambda s: quality_score(s.quality))

    want = _QUALITY_TARGETS.get(target, Quality.Q1080)
    want_rank = quality_score(want)
    # Prefer the highest quality that does not exceed the target; if none is
    # at-or-below, fall back to the lowest available above it.
    at_or_below = [s for s in streams if quality_score(s.quality) <= want_rank]
    if at_or_below:
        return max(at_or_below, key=lambda s: quality_score(s.quality))
    return min(streams, key=lambda s: quality_score(s.quality))


def provider_score(
    *,
    priority: int,
    health: float,
    best_quality: Quality,
    audio_match: bool,
) -> float:
    """Rank a provider's offering for a given episode. Higher is better."""
    return (
        priority * 10.0
        + health * 5.0
        + quality_score(best_quality)
        + (2.0 if audio_match else 0.0)
    )


def audio_matches(candidate_audio: Audio, wanted: Audio) -> bool:
    return candidate_audio == wanted
