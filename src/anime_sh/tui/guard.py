"""A catch-all for background workers (TUI-10).

Textual runs ``@work`` coroutines with ``exit_on_error=True``: an exception that
escapes one tears the whole app down mid-session, over something as small as a
failed refresh. Anything a worker does can fail -- a provider, the database, a
widget that was removed while it awaited -- so every worker gets this around it:
log the failure with its traceback, tell the user in a plain-text toast (never
parsed as markup), and carry on.
"""

from __future__ import annotations

import functools
import logging

log = logging.getLogger(__name__)


def guarded(label: str, *, toast: bool = True):
    """Wrap an ``async def`` worker body so no exception can escape it.

    ``label`` heads the toast ("<label>: <error>"). ``toast=False`` is for pure
    decoration (cover art, banners) where a failure is logged and the screen is
    simply left without the picture. Cancellation is not an error and still
    propagates.
    """

    def deco(fn):
        @functools.wraps(fn)
        async def wrapper(self, *args, **kwargs):
            try:
                return await fn(self, *args, **kwargs)
            except Exception as e:
                log.warning("worker %s failed: %s", fn.__qualname__, e, exc_info=True)
                if toast:
                    try:
                        self.notify(
                            f"{label}: {e}", severity="error", markup=False)
                    except Exception:  # noqa: BLE001 - no app left to tell
                        log.debug("could not toast the failure of %s", fn.__qualname__)
                return None

        return wrapper

    return deco
