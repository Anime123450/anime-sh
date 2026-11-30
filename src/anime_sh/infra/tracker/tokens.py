"""AniList token persistence -- a small JSON file in the config dir.

No OS keyring is bundled, so the token lives in a plain file. On POSIX it is
created ``0600``; on Windows the mode bits mean almost nothing, and what protects
the file is that it sits under the user's own profile directory (``%APPDATA%``
or ``%LOCALAPPDATA%``), whose default ACL denies other non-admin accounts. Only
the access token (and the client id used to mint it) are stored -- never a
password.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ...config.paths import anilist_token_path


def _read(path: Path) -> dict[str, Any]:
    """The token file as a dict, or ``{}`` for anything that is not one.

    A missing, unreadable, non-UTF-8 or non-object file (``[]``, ``"x"``, ``null``
    all parse as JSON) means "no token", never an exception: a damaged token file
    must read as "not linked", not crash `anime auth status` or every playback
    that asks whether to sync.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return {}
    return data if isinstance(data, dict) else {}


def load_token(path: Path | None = None) -> str | None:
    token = _read(path or anilist_token_path()).get("access_token")
    return token if isinstance(token, str) and token else None


def load_client_id(path: Path | None = None) -> str | None:
    cid = _read(path or anilist_token_path()).get("client_id")
    if isinstance(cid, bool) or not isinstance(cid, (str, int)):
        return None
    return str(cid) if cid else None


def save_token(token: str, *, client_id: str | None = None, path: Path | None = None) -> None:
    """Write the token file atomically, never readable by others while doing so.

    Written to a sibling temp file and moved over the real one with
    ``os.replace``. Truncating the real file in place (the old behaviour) means a
    crash, a full disk or a Ctrl-C between the truncate and the write leaves an
    empty token file -- the user is silently logged out and the only way back is
    another browser round-trip. ``mkstemp`` creates the file ``0600`` from the
    start, so the token is never on disk with wider permissions, and the
    replacement also carries that mode over an older file written by a previous
    build (which a plain in-place rewrite would not tighten).
    """
    path = path or anilist_token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"access_token": token}
    if client_id:
        payload["client_id"] = str(client_id)

    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload))
            fh.flush()
            os.fsync(fh.fileno())
        with contextlib.suppress(OSError):
            os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def clear_token(path: Path | None = None) -> bool:
    path = path or anilist_token_path()
    try:
        path.unlink()
        return True
    except OSError:
        return False
