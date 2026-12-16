"""Waiting for a screen's workers to finish, in tests."""

from __future__ import annotations

from textual.app import App
from textual.worker import WorkerCancelled


async def wait_for_workers(app: App) -> None:
    """Wait for every worker running now, as ``app.workers.wait_for_complete()``
    does -- except that a worker cancelled on purpose is not a failure.

    An exclusive worker (the hero's banner draw) is cancelled by design when a
    newer one in its group starts. ``wait_for_complete`` re-raises that as
    WorkerCancelled, so a test failed whenever the first draw was still in its
    thread when the second began -- which on a loaded machine it sometimes was.
    A worker that raised still fails the test (WorkerFailed).
    """
    for worker in list(app.workers):
        try:
            await worker.wait()
        except WorkerCancelled:
            pass
