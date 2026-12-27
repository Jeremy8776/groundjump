"""What already happens while the user is still speaking. A part of the Engine (a mixin), split out by responsibility.

1. The screen is read and then followed, so that it is known when the order is complete.
2. The first step of a longer sentence runs as soon as the words after it show that it is complete, if it is
   harmless. ahead.py decides that.

The step and the rest of the sentence are one task: `begin` starts it, then it waits for `submit(..., begun=True)`
with the whole sentence, or for `nothing_more`. The step is left out of the sentence when it is still its first
step. Otherwise the whole sentence runs, and the model is told what was done already, so it can put that right.

Invariants:
- Nothing is asked before the sentence has ended: a step that turns out to need a yes is dropped, not asked about.
- A stop while the user is still speaking also drops the rest of that sentence.
- Never in careful mode, where the user wants to see each step first, and never while another task is running.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from typing import TYPE_CHECKING

from ..platform.base import Platform, PlatformError
from . import fastpath
from .ahead import early_plan, first_step
from .elements import Snapshot
from .latency import Trace
from .live import Live
from .settle import Stale
from .task import Outcome, Task

if TYPE_CHECKING:
    from .actions import Action
    from .engine import EngineConfig
    from .events import Events
    from .settle import Settler

WARM_SECONDS = 6.0  # how old an early look at the screen may be
REST_SECONDS = 40.0  # a sentence that takes longer than this has got lost


class Talking:
    platform: Platform
    config: EngineConfig
    events: Events
    live: Live
    settler: Settler
    task: Task | None
    _runner: asyncio.Task[None] | None
    _unfinished: tuple[Task, str] | None
    _warm: asyncio.Future[Snapshot] | None = None
    _hushed = False  # stopped in the middle of a sentence, whose rest is still to come

    if TYPE_CHECKING:  # given by the Engine

        @property
        def busy(self) -> bool: ...
        async def _run(self, task: Task) -> None: ...
        async def _perform(self, task: Task, action: Action, snap: Snapshot) -> Outcome: ...
        async def _snapshot(self, task: Task) -> Snapshot: ...

    # ------------------------------------------------------- the screen, early

    def prewarm(self) -> None:
        """The user has begun to speak: read the screen, and follow it until the order is there.

        Safe to act on, because every action reads its target again before it runs."""
        if not self.busy:
            self._warm = asyncio.ensure_future(self.live.look())
            self._warm.add_done_callback(self._follow)

    def _follow(self, warm: asyncio.Future[Snapshot]) -> None:
        if not warm.cancelled() and not warm.exception() and warm is self._warm:
            self.live.follow(WARM_SECONDS)

    def _seen(self) -> Snapshot | None:
        """The prewarmed screen, once it is there. Any thread may ask."""
        warm = self._warm
        ready = warm and warm.done() and not warm.cancelled() and not warm.exception()
        return (self.live.snap or warm.result()) if warm and ready else None

    def screen_names(self) -> list[str]:
        """Names on the prewarmed screen, to help speech recognition."""
        snap = self._seen()
        return [e.name for e in snap.elements if e.clickable and 2 < len(e.name) < 30] if snap else []

    def knows(self, text: str) -> bool:
        """Whether this is a simple order that can be carried out as it is. Any thread may ask."""
        if not self.busy and self._takes_up(text):
            return True
        snap = self._seen() or Snapshot(None)
        return fastpath.plan(text, snap, self.platform.shortcuts, self.platform.has_app) is not None

    async def _first_look(self, task: Task) -> tuple[Snapshot, bool]:
        """(snapshot, whether it was taken before the order came in)."""
        warm, self._warm = self._warm, None
        if warm:
            with task.trace.span("snapshot_wait"):
                try:
                    snap = await warm
                    self.live.leave()
                    snap = self.live.snap or snap
                    if time.monotonic() - snap.taken_at < WARM_SECONDS:
                        return snap, True
                except PlatformError:
                    pass
        return await self._snapshot(task), False

    # --------------------------------------------------------- the first step

    def could_begin(self, heard: str) -> str:
        """The step that may run now, from a sentence that is still going on, or "". Any thread may ask."""
        if self.busy or self.config.careful:
            return ""
        step = first_step(heard)
        return step if self._early(step, self._seen() or Snapshot(None)) else ""

    def _early(self, step: str, snap: Snapshot) -> list[Action] | None:
        return early_plan(step, snap, self.platform.shortcuts, self.platform.has_app)

    def begin(self, step: str) -> bool:
        """Run this step while the user is still speaking. Afterwards either `submit` with `begun`, or
        `nothing_more`, has to follow."""
        self._hushed = False
        if self.busy or self.config.careful:
            return False
        self.task = task = Task(Trace(), begun=step, talking=True)
        self._runner = asyncio.get_running_loop().create_task(self._run(task))
        return True

    def nothing_more(self) -> None:
        """The sentence ended without an order in it: it was noise, or the microphone was turned off."""
        self._hushed = False
        if self.task and self.task.talking:
            self.task.talking = False
            self.task.redirected.set()

    def _rest(self, text: str, trace: Trace | None) -> bool:
        """The whole sentence, of which a step has begun. False when there is no such task any more."""
        hushed, self._hushed = self._hushed, False
        task = self.task
        if task is None or not task.talking:
            return hushed
        task.talking, task.rest = False, text
        for stage, times in (trace.stages if trace else {}).items():
            task.trace.stages[stage] += times
        task.trace.mark("sentence_heard")
        task.redirected.set()
        return True

    async def _ahead(self, task: Task, snap: Snapshot) -> Snapshot:
        """Run the first step, then wait for the rest of the sentence. Returns the screen as it is by then."""
        actions = self._early(task.begun, snap)  # judged again, on the screen that it runs on
        if actions:
            task.trace.used("fast")
            await self._perform(task, actions[0], snap)
        if task.tried:
            task.note("that was done while the user was still speaking. If the rest of the order corrects it, put it right")
            snap = await self.settler.settle(task, snap)
        else:
            task.begun, task.troubles = "", 0  # it did not happen, so it belongs to the sentence again
        if task.talking:
            self.live.snap = snap
            self.live.follow(REST_SECONDS)
            self.events.status("listening")
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(REST_SECONDS):
                    await task.redirected.wait()
            self.live.leave()
            if self.live.snap.signature() != snap.signature():  # the look may be from the middle of a change
                snap = (await self.settler.after(task, Stale(self.live.snap, 0.0), speculate=False)).snap
        task.talking = False
        if task.rest:
            task.inbox.appendleft(task.rest)
            task.heard_at = time.monotonic()
        return snap
