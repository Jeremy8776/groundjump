"""Looks at the screen for the engine: the early one, taken while the user still speaks, and the timed ones after it.

Invariant: an early look may be acted on only because every action reads its target again before it runs.
Threading: `seen` and `names` may be asked from any thread. Everything else runs on the event loop.
"""

from __future__ import annotations

import asyncio
import time

from ..platform.base import Platform, PlatformError
from .elements import Snapshot
from .task import Task
from .worker import Worker

WARM_SECONDS = 6.0  # how old an early look at the screen may be
SLOW_SECONDS = 1.0  # a read that takes longer is written to the trace


class Glance:
    def __init__(self, worker: Worker, platform: Platform) -> None:
        self.worker = worker
        self.platform = platform
        self._warm: asyncio.Future[Snapshot] | None = None

    def start(self) -> None:
        """Read the screen now, for an order that has not come in yet."""
        self._warm = asyncio.ensure_future(self.worker.run(self.platform.snapshot))
        self._warm.add_done_callback(lambda f: f.cancelled() or f.exception())

    def seen(self) -> Snapshot | None:
        """The early look, once it is there."""
        warm = self._warm
        return warm.result() if warm and warm.done() and not warm.cancelled() and not warm.exception() else None

    def names(self) -> list[str]:
        """Names on the early look, to help speech recognition."""
        snap = self.seen()
        return [e.name for e in snap.elements if e.clickable and 2 < len(e.name) < 30] if snap else []

    async def first(self, task: Task) -> tuple[Snapshot, bool]:
        """(snapshot, whether it was taken before the order came in)."""
        warm, self._warm = self._warm, None
        if warm:
            with task.trace.span("snapshot_wait"):
                try:
                    snap = await warm
                    if time.monotonic() - snap.taken_at < WARM_SECONDS:
                        return snap, True
                except PlatformError:
                    pass
        return await self.snapshot(task), False

    async def snapshot(self, task: Task) -> Snapshot:
        started = time.monotonic()
        with task.trace.span("snapshot"):
            snap = await self.worker.run(self.platform.snapshot)
        if time.monotonic() - started > SLOW_SECONDS:  # only how much there was, never what
            task.trace.step(f"slow_read:{len(snap.elements)}{'+' if snap.truncated else ''}")
        return snap
