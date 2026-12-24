"""Waiting for a screen's workers to finish, in tests."""

from __future__ import annotations

from textual.app import App
from textual.worker import WorkerCancelled


async def wait_for_workers(app: App) -> None:
    """Wait until no worker is left, as ``app.workers.wait_for_complete()`` does,
    except for two things.

    It goes on to the workers those started. Pressing ``f`` runs one that saves
    the favourite, and that one starts another to redraw the shelf: waiting only
    for the first passed on a fast machine and failed on a busy one.

    And a worker cancelled on purpose is not a failure.

    An exclusive worker (the hero's banner draw) is cancelled by design when a
    newer one in its group starts. ``wait_for_complete`` re-raises that as
    WorkerCancelled, so a test failed whenever the first draw was still in its
    thread when the second began -- which on a loaded machine it sometimes was.
    A worker that raised still fails the test (WorkerFailed).
    """
    while running := [worker for worker in app.workers if not worker.is_finished]:
        for worker in running:
            try:
                await worker.wait()
            except WorkerCancelled:
                pass
