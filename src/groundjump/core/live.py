"""The window as it is now, kept up to date while somebody needs it.

`snap` is the newest look at the window in front. Between the steps of a task, and while the user is speaking,
the screen can change by itself: a dialog opens, a page finishes loading. The accessibility events behind
`Platform.watch` and `changed` say when to look again, so that nobody has to read the window all the time.

- `follow` keeps `snap` current while the user is speaking.
- `interrupt` guards a question to the model: when the screen becomes one on which the answer would be wrong, it
  raises `Changed`, and the question is asked again about the new screen. See engine._think.

Invariants:
- An event is only a hint. What counts is the next snapshot, and where no event comes there is still a slow look:
  every UNTOLD_S on a system that cannot tell, and every TOLD_S on one that can, as some apps tell nobody.
- It asks for events without waiting, because there is one worker thread and an action must never queue behind it.
- It rests REST times as long as a look took. So a large page that never holds still cannot keep the app busy.
- A look that has begun cannot be broken off, and an action would wait behind it. So a window that is slow to read is
  not guarded: there, the next action finds out for itself, as each one looks up its target again.
- `watch` comes before the snapshot, so that nothing between two looks is missed. The Settler calls `watch` again
  before each action, and neither follows nor guards while an action runs.
- Nothing is followed while Groundjump has nothing to do.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING, NoReturn

from ..platform.base import PlatformError
from .cancel import CancelToken
from .elements import Snapshot
from .reading import matters
from .settle import Look, Stale

if TYPE_CHECKING:
    from .worker import Worker

STEP_S = 0.05  # between two questions whether anything has changed
UNTOLD_S, TOLD_S = 1.0, 3.0
REST = 4
SLOW_S = 0.25  # a window that takes longer to read than this is not read beside the model


class Changed(Stale):
    """The screen changed by itself, long after the last action had settled."""


class Live:
    def __init__(self, worker: Worker) -> None:
        self.worker = worker
        self.snap: Snapshot | None = None
        self._took = 0.0  # seconds, for the last look
        self._following: asyncio.Future[None] | None = None

    async def look(self) -> Snapshot:
        self.snap = snap = await self.worker.run(self._look)
        return snap

    @property
    def slow(self) -> bool:
        return self._took > SLOW_S

    def _look(self) -> Snapshot:
        self.worker.platform.watch()
        started = time.monotonic()
        snap = self.worker.platform.snapshot()
        self._took = time.monotonic() - started
        return snap

    async def newer(self, known: Snapshot) -> tuple[Snapshot, float]:
        """Waits until the window shows something else than `known`. Also returns how long reading it took."""
        pause, looked = STEP_S, time.monotonic()
        while True:
            await asyncio.sleep(pause)
            hint = await self.worker.run(self.worker.platform.changed, 0.0, CancelToken())
            if not hint and time.monotonic() - looked < (UNTOLD_S if hint is None else TOLD_S):
                continue
            started = time.monotonic()
            snap = await self.look()
            looked = time.monotonic()
            pause = max(STEP_S, REST * (looked - started))
            if snap.signature() != known.signature():
                return snap, looked - started

    def follow(self, seconds: float) -> None:
        """Keep `snap` current for this long, or until `leave`."""
        self.leave()
        self._following = asyncio.ensure_future(self._follow(seconds))

    def leave(self) -> None:
        if self._following:
            self._following.cancel()
            self._following = None

    async def _follow(self, seconds: float) -> None:
        with contextlib.suppress(PlatformError, TimeoutError):  # whoever needs the screen next looks for itself
            async with asyncio.timeout(seconds):
                snap = self.snap or await self.look()
                while True:
                    snap, _ = await self.newer(snap)

    async def interrupt(self, look: Look) -> NoReturn:
        """Runs beside a question to the model about `look`. Ends only by raising: Stale when that look had not
        settled, Changed when the screen is another one now. Other changes only go into `snap`."""
        await look.held()
        known = look.snap
        try:
            while not self.slow:
                known, took = await self.newer(known)
                if matters(look.snap, known):
                    raise Changed(known, took)
        except PlatformError:  # it cannot be read just now. The next action finds that out for itself
            pass
        await asyncio.Event().wait()  # until it is cancelled
        raise AssertionError
