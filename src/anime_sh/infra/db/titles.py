"""The names of the shows in a library, fast enough for the Tab key.

Its own module, on plain ``sqlite3``: completing a word runs the whole program,
and the library proper brings asyncio and a thread with it.
"""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path


def known_titles(database: Path) -> list[str]:
    """Every title saved in ``database``. Empty, never an error, if it can't be
    read: a shell has nowhere to put a traceback."""
    # Read-only, which also means Tab never creates an empty library.
    uri = f"{database.resolve().as_uri()}?mode=ro"
    with contextlib.suppress(sqlite3.Error, OSError), \
            contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        rows = conn.execute("SELECT title_english, title_romaji FROM anime").fetchall()
        return [title for row in rows for title in row if title]
    return []
