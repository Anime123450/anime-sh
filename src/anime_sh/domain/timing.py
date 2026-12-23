"""Air times in words. Shared, so the terminal and the app say the same thing."""

from __future__ import annotations

from datetime import datetime, timezone

# How long past its air time an episode still reads as "airing now" — wide
# enough for a broadcast slot or a feature-length special. Beyond it, a date in
# the past is a cached schedule nobody has refreshed rather than a live
# broadcast, and "airing now" was said exactly as confidently three weeks late
# as three minutes early.
# ponytail: one flat window; per-format runtimes if it ever needs to be tighter.
_AIRING_GRACE_S = 3 * 3600


def countdown(target: datetime, now: datetime | None = None) -> str:
    """Human "in 5d 3h" until ``target``. Past/near targets read naturally."""
    now = now or datetime.now(timezone.utc)
    secs = int((target - now).total_seconds())
    if secs <= 0:
        return "airing now" if -secs <= _AIRING_GRACE_S else "aired"
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"in {d}d {h}h"
    if h:
        return f"in {h}h {m}m"
    return f"in {m}m"


def clock(seconds: float) -> str:
    """A position in an episode: 12:40, or 1:02:05 in a film."""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"
