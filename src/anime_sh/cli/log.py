"""Where diagnostics go.

Nothing used to configure logging, so Python's fallback printed every internal
warning straight into the terminal ("duplicate episode 1121: keeping…"), and
nothing was kept for the day someone needed to report a bug. Diagnostics go to a
file now. What a person has to know still reaches the screen.
"""

from __future__ import annotations

import contextlib
import logging
import os
import sys

from ..config.paths import log_path

_MAX_BYTES = 1_000_000

#: These report on the user's own setup: a damaged library, a missing player.
_FOR_PEOPLE = ("anime_sh.infra.db", "anime_sh.cli")


def start() -> None:
    """Send anime-sh's log to a file. ``ANIME_SH_DEBUG=1`` logs everything, to
    the terminal as well."""
    debug = bool(os.environ.get("ANIME_SH_DEBUG"))
    logger = logging.getLogger("anime_sh")
    if debug:
        logger.setLevel(logging.DEBUG)

    screen = logging.StreamHandler(sys.stderr)
    if not debug:
        screen.addFilter(lambda record: record.name.startswith(_FOR_PEOPLE))
    logger.addHandler(screen)

    # A read-only home is no reason not to run.
    with contextlib.suppress(OSError):
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        # Windows will not move a file another anime-sh has open; next time, then.
        with contextlib.suppress(OSError):
            if path.stat().st_size > _MAX_BYTES:
                path.replace(path.with_suffix(".old.log"))
        # delay: no file, and no time spent, until there is something to write.
        file = logging.FileHandler(path, encoding="utf-8", delay=True)
        file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(file)
