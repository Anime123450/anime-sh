"""The helper the other tests wait with has to wait for everything."""

from __future__ import annotations

import asyncio

from textual.app import App

from .workers import wait_for_workers


async def test_it_also_waits_for_the_workers_a_worker_starts():
    finished = []

    class Chained(App):
        async def first(self) -> None:
            await asyncio.sleep(0.05)
            self.run_worker(self.second())

        async def second(self) -> None:
            await asyncio.sleep(0.05)
            finished.append("second")

    app = Chained()
    async with app.run_test():
        app.run_worker(app.first())
        await wait_for_workers(app)
        assert finished == ["second"]
