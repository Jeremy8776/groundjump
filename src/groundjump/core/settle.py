"""Waiting for the screen after an action, and looking at it as early as is safe.

An action takes a while to show, and the screen may go on changing for a while after that. `Settler.look`
returns the first snapshot that shows a change, with a second, confirming snapshot still being taken. The
engine may send that first snapshot to the model at once, but `Look.held` must pass before anything from the
reply is done: if the confirming snapshot differs, `Stale` is raised and the request is made again on the
newer snapshot. After MAX_RESTARTS of those it waits until the screen holds still, as without speculation.

Invariants:
- A snapshot is always taken after `Platform.changed`: that is only a hint, and False never means "nothing
  changed". None means the backend cannot tell, and then it polls with snapshots.
- `changed` blocks the one worker thread, so it gets the action token: speaking or stopping ends it.
- Settling ends within settle_limit_ms, also on a screen that never holds still.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .cancel import Cancelled
from .elements import Snapshot

if TYPE_CHECKING:
    from ..platform.base import Platform
    from .task import Task
    from .worker import Worker

MAX_RESTARTS = 2  # model requests made again in one turn because the screen was still changing. The last waits


class Stale(Exception):
    """The screen changed after the model was sent a snapshot of it."""

    def __init__(self, newer: Snapshot, took: float) -> None:
        super().__init__("the screen changed")
        self.newer, self.took = newer, took  # took: seconds that taking it lasted


@dataclass
class Look:
    snap: Snapshot
    confirm: asyncio.Future[tuple[Snapshot, float]] | None = None  # the next snapshot, being taken. None: settled
    started: float = 0.0  # trace time when settling began, for settle_limit_ms
    restarts: int = 0

    async def held(self) -> None:
        """Returns once `snap` is confirmed. Raises Stale with the newer snapshot when it was not."""
        if self.confirm is None:
            return
        newer, took = await asyncio.shield(self.confirm)  # two may wait for it, and one of them may be cancelled
        self.confirm = None
        if newer.signature() != self.snap.signature():
            raise Stale(newer, took)


class Settler:
    def __init__(
        self, worker: Worker, read: Callable[[], Awaitable[Snapshot]], platform: Platform, change_ms: int, limit_ms: int, step_ms: int
    ) -> None:
        self.worker, self.read, self.platform = worker, read, platform
        self.change_ms, self.limit_ms, self.step_s = change_ms, limit_ms, step_ms / 1000

    async def watch(self) -> None:
        """Right before an action: changes from here on count."""
        await self.worker.run(self.platform.watch)

    async def settle(self, task: Task, before: Snapshot) -> Snapshot:
        """Wait until the screen shows the last action and holds still."""
        return await self.steady(task, await self.look(task, before))

    async def look(self, task: Task, before: Snapshot, *, speculate: bool = True) -> Look:
        """The first snapshot that shows the last action, with its confirmation under way. Without `speculate`,
        or when nothing changed, the returned snapshot has settled."""
        trace, old = task.trace, before.signature()
        with trace.span("settle"):
            started = trace.now_ms()
            hint = await self._changed(task, self.change_ms / 1000)
            seen = trace.now_ms() if hint else None
            snap, took = await self._snapshot()
            while snap.signature() == old:
                if task.steered or trace.now_ms() - started >= self.change_ms:
                    return Look(snap)  # no visible effect, or one too slow to wait for
                await asyncio.sleep(self.step_s)  # it said so, but the elements do not show it yet
                snap, took = await self._snapshot()
            trace.seen(seen)
        look = Look(snap, self._confirm(task, took), started)
        return look if speculate else Look(await self.steady(task, look))

    async def retry(self, task: Task, look: Look, stale: Stale) -> Look:
        """The model was reading a screen that has changed since. Look again, and after a few times wait until it
        holds still before the model is asked."""
        task.trace.step("restart")
        look = self._again(task, look, stale)
        return look if look.restarts < MAX_RESTARTS else Look(await self.steady(task, look))

    async def after(self, task: Task, stale: Stale, *, speculate: bool) -> Look:
        """The screen changed by itself. It may still be changing, so this starts to settle anew."""
        task.trace.step("changed")
        look = Look(stale.newer, self._confirm(task, stale.took), task.trace.now_ms())
        return look if speculate else Look(await self.steady(task, look))

    async def steady(self, task: Task, look: Look) -> Snapshot:
        """Wait for the confirmations, until two snapshots in a row agree or time is up."""
        with task.trace.span("hold"):
            while True:
                try:
                    await look.held()
                    return look.snap
                except Stale as stale:
                    look = self._again(task, look, stale)

    def _again(self, task: Task, look: Look, stale: Stale) -> Look:
        if task.steered or task.trace.now_ms() - look.started >= self.limit_ms:
            return Look(stale.newer)  # a screen that never holds still is used as it is at the limit
        return Look(stale.newer, self._confirm(task, stale.took), look.started, look.restarts + 1)

    def _confirm(self, task: Task, took: float) -> asyncio.Future[tuple[Snapshot, float]]:
        """The next look, step_ms after the one it confirms. A snapshot reads one element after another, so one
        that took that long already reads each element that much later: it needs no extra wait."""

        async def later() -> tuple[Snapshot, float]:
            await asyncio.sleep(max(0.0, self.step_s - took))
            with task.trace.span("confirm"):
                return await self._snapshot()

        future = asyncio.ensure_future(later())
        future.add_done_callback(lambda f: f.cancelled() or f.exception())  # a dropped one may fail unheard
        return future

    async def _changed(self, task: Task, seconds: float) -> bool | None:
        if task.steered:
            return False
        try:
            return await self.worker.run(self.platform.changed, seconds, task.action_token)
        except Cancelled:
            return False

    async def _snapshot(self) -> tuple[Snapshot, float]:
        started = time.perf_counter()
        snap = await self.read()
        return snap, time.perf_counter() - started
