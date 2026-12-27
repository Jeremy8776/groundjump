"""One turn of the model: the request, its reply and running each line of that while the rest is still being written.
A part of the Engine (a mixin), split out by responsibility. The loop over the turns is in engine.py.

Invariants:
- Nothing from a reply is done before the screen it read has held still, nor after the user has said something new.
- Once a line of a reply has run, a change on screen no longer ends the turn, because it may be the work of that line.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

from ..commands.base import CommandRegistry
from ..models.base import Model, ModelError
from ..platform.base import Platform
from . import reading
from .actions import Action, ActionError
from .asking import build, wants_picture
from .elements import Snapshot, clip
from .events import Events
from .live import Changed, Live
from .prompt import system_prompt
from .reply import END, FIRST_LOAD, RELOAD, Cut, Reply
from .settle import MAX_RESTARTS, Look, Settler, Stale
from .shown import Shown
from .task import Outcome, Task
from .worker import Worker

if TYPE_CHECKING:
    from collections import deque

    from .engine import EngineConfig
    from .eyes import Eyes

RESTLESS = 6  # interrupted this often in one task, the screen is one that always changes


class Thinking:
    platform: Platform
    model: Model | None
    config: EngineConfig
    events: Events
    commands: CommandRegistry
    worker: Worker
    live: Live
    settler: Settler
    shown: Shown
    eyes: Eyes
    called: str
    _earlier: deque[str]
    _answered_at: float  # when the model last finished a reply

    if TYPE_CHECKING:  # given by the Engine

        async def _perform(self, task: Task, action: Action, snap: Snapshot) -> Outcome: ...
        async def _snapshot(self, task: Task) -> Snapshot: ...

    async def _think(self, task: Task, look: Look) -> tuple[Outcome, Snapshot]:
        """A turn, on a look at the screen that may not have held still yet. If it did not, the turn starts
        again on the newer screen, and nothing from the old reply is done."""
        assert self.model
        before = self.model.caps
        await self.model.ready()
        if self.model.caps != before:
            self.eyes.meet(self.model)
        paid, asked = self.model.caps.paid, (task.want_picture, task.zoom)  # making a request uses them up, and the next one needs them as much
        interrupts = 1 if paid else MAX_RESTARTS
        while True:
            if self.eyes.unsure(self.model.caps) and wants_picture(task, look.snap, self.model.caps, self.platform):
                self.events.status("thinking", f"Learning how {self.model.name} points at pictures. Only this once")
                with task.trace.span("learn_pointing"):
                    if not await self.eyes.learn(self.model, self.platform.caps.name, task.redirected):
                        return Outcome.LOOK, look.snap
                look = Look(await self._snapshot(task))  # that took seconds
            try:
                return await self._turn(task, look, guarded=interrupts > 0 and task.interrupted < RESTLESS), look.snap
            except Changed as changed:
                interrupts, task.interrupted = interrupts - 1, task.interrupted + 1
                (task.want_picture, task.zoom), task.shown = asked, task.shown or look.snap
                look = await self.settler.after(task, changed, speculate=not paid)
            except Stale as stale:
                task.want_picture, task.zoom = asked
                look = await self.settler.retry(task, look, stale)

    def _others(self, task: Task) -> list[str]:
        """Older orders, which the model must not do again. Without those given again now in the same words: to be told
        both "do this" and "never do this again" makes a model go in circles."""
        again = [as_listed(goal) for goal in task.goals]
        return [line for line in self._earlier if not any(goal in line for goal in again)]

    async def _turn(self, task: Task, look: Look, guarded: bool) -> Outcome:
        """One model reply. Its actions run while the rest of the reply is still being written. `guarded`: until the first
        of them, a change on screen that the reply cannot know about ends the turn, with Changed."""
        assert self.model
        snap = look.snap
        task.trace.used("model")
        task.trace.model = self.model.name
        self.events.status("thinking", task.goals[-1], yours=True)
        reading.report(task, snap)
        request = await build(task, snap, self.model.caps, self._system(self.model), self.worker, self.shown, self._others(task))
        task.trace.step(f"turn{'+picture' if request.picture else ''}")
        task.trace.requested()
        warm = self.model.caps.paid or time.monotonic() - self._answered_at < self.config.warm_for_s
        first = min(self.config.warm_text_s, self.config.first_text_s) if warm else self.config.first_text_s
        loading = "" if warm else await self._loading(self.model)
        reply = Reply(self.model, request, task.trace, first, self.config.next_text_s, loading)
        reader = asyncio.create_task(reply.read())
        guard = asyncio.ensure_future(self.live.interrupt(look)) if guarded else None
        acted, unusable = 0, False
        try:
            while True:
                item = await self._next(reply, task, guard)
                if item is None:
                    return Outcome.LOOK
                await look.held()  # nothing from this reply is done before the screen it read has held still
                if task.inbox:
                    return Outcome.LOOK
                if item is END:
                    break
                if isinstance(item, Cut):
                    if not reply.started_writing:  # asking again would cost the same, for nothing
                        raise ModelError(f"{self.model.name} used up its limit on thinking before it wrote a word. Try a lower --effort")
                    task.trace.step("cut")
                    return task.trouble(item.advice, "cut")
                if isinstance(item, Exception):
                    if not isinstance(item, ActionError):
                        raise item
                    task.trace.step("unusable")
                    task.note(f"a line of your reply was not usable: {item}")
                    unusable = True
                    continue
                assert isinstance(item, Action)
                if item.do == "done" and unusable:
                    return Outcome.LOOK  # it believes that the lost line was carried out
                acted += 1
                if guard:
                    guard.cancel()  # what changes from here on may be the work of this reply
                    guard = None
                outcome = await self._perform(task, item, snap)
                if outcome is not Outcome.NEXT:
                    return outcome
                reply.ran()
        finally:
            if reply.started_writing:
                self._answered_at = time.monotonic()
            reader.cancel()
            if guard:
                guard.cancel()
            await asyncio.gather(reader, *([guard] if guard else []), return_exceptions=True)
        if not acted:
            task.trace.failed("turn", "empty")
            return task.trouble('your reply had no action in it. Reply only with action lines, or {"do":"done"}', "empty")
        return Outcome.LOOK

    async def _loading(self, model: Model) -> str:
        """Why this model cannot answer yet, in words, or "". Only for one that has not answered for a while. A server may
        already count a model that is still loading as loaded, so before its first answer it is not asked."""
        if self._answered_at == float("-inf"):
            return FIRST_LOAD
        return RELOAD if await model.loaded() is False else ""

    async def _look_closer(self, task: Task, action: Action) -> Action:
        return await self.eyes.look_closer(self.model, self._system(self.model), task, action) if self.model else action

    async def _next(self, reply: Reply, task: Task, guard: asyncio.Future[None] | None) -> object | None:
        """Next item from the model, or None as soon as the user says something new. Raises what `guard` raises."""
        if task.inbox:
            return None
        if guard and guard.done():
            guard.result()
        if not reply.items.empty():
            return reply.items.get_nowait()
        get = asyncio.ensure_future(reply.items.get())
        redirected = asyncio.ensure_future(task.redirected.wait())
        try:
            while not (await asyncio.wait(
                {get, redirected, *([guard] if guard else [])}, return_when=asyncio.FIRST_COMPLETED, timeout=self.config.tell_every_s
            ))[0]:  # fmt: skip
                if words := reply.waiting():
                    self.events.status("thinking", words)
            if redirected.done():
                return None
            if guard and guard.done():
                guard.result()
            return get.result()
        finally:
            get.cancel()
            redirected.cancel()

    def _system(self, model: Model) -> str:
        caps = self.platform.caps
        notes = " ".join(part for part in (f"The user calls you {self.called}." if self.called else "", caps.notes) if part)
        return system_prompt(model.caps, self.commands.specs(), caps.name, notes, drawing=self.shown.can_draw, painting=caps.painting)


def as_listed(goal: str) -> str:
    return repr(clip(goal, 300))
