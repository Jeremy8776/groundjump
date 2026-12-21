"""The engine: takes orders, runs the fast path or the model, and stays interruptible.

Threading: everything here runs on the event loop except `stop()`, which any thread may call.
`stop()` first sets a plain thread flag that platform code polls, so input ends at once even
if the event loop is busy.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from ..commands.base import CommandRegistry
from ..models.base import Model, ModelError, ReplyCut, Request
from ..platform.base import Platform, PlatformError
from . import fastpath, modes, reading
from .actions import PASSIVE, Action, ActionError
from .ahead import rest_of
from .answers import ALWAYS, reply
from .asking import build, wants_picture
from .elements import Snapshot, clip
from .events import Events
from .executor import Executor
from .eyes import Eyes
from .latency import Trace, TraceLog, whereabouts
from .live import Changed, Live
from .prompt import system_prompt
from .reply import END, FIRST_LOAD, RELOAD, Cut, Reply
from .settle import MAX_RESTARTS, Look, Settler, Stale
from .shown import Shown
from .surface import surface
from .talking import Talking
from .task import Outcome, Task
from .worker import Worker

log = logging.getLogger("groundjump")
IDLE_TURNS = 3  # in a row. Enough for something slow to load
RESTLESS = 6  # interrupted this often in one task, the screen is one that always changes


@dataclass
class EngineConfig:
    careful: bool = False  # show each step and look again after it
    permissions: str = modes.EDITS  # how much to ask, see modes.py
    max_turns: int = 60  # work that has to be seen before each click takes one per click
    max_troubles: int = 4
    first_text_s: float = 180  # a local model may still have to load
    warm_text_s: float = 45  # one that has just answered, or an online one, has no such excuse
    warm_for_s: float = 240  # after this long a local server may have unloaded its model
    tell_every_s: float = 1.0  # how often the user sees that it is still waiting for the model
    next_text_s: float = 30  # once it is writing, a longer silence means that it hangs
    settle_change_ms: int = 250  # how long to wait for a first sign of change
    settle_limit_ms: int = 1500  # how long to wait for the screen to stop changing
    settle_step_ms: int = 40


@dataclass
class _Waiting:
    kind: str  # "confirm" or "question"
    future: asyncio.Future[str | bool | None]


class Engine(Talking):
    def __init__(
        self,
        platform: Platform,
        model: Model | None,
        events: Events,
        *,
        commands: CommandRegistry | None = None,
        config: EngineConfig | None = None,
        trace_log: TraceLog | None = None,
        eyes: Eyes | None = None,
    ) -> None:
        self.config = config or EngineConfig()
        self.model = model
        self.events = events
        self.commands = commands or CommandRegistry()
        self.worker = Worker(platform)
        self.platform = platform
        cfg = self.config
        self.live = Live(self.worker)
        self.settler = Settler(self.worker, self.live.look, platform, cfg.settle_change_ms, cfg.settle_limit_ms, cfg.settle_step_ms)
        self.trace_log = trace_log or TraceLog(None)
        self.shown = Shown(events, drawing=platform.caps.drawing)
        self.eyes = eyes or Eyes()
        self.executor = Executor(
            self.worker, events, self.commands, self._ask_user, self.shown, careful=cfg.careful, eyes=self.eyes, mode=cfg.permissions
        )
        self.executor.closer = self._look_closer
        if model:
            self.eyes.meet(model)
        self.called = ""  # what the user calls it
        self.aside: Callable[[str], bool] = lambda text: False  # takes orders about the app itself, such as its name
        self.task: Task | None = None
        self.last_trace: Trace | None = None
        self._runner: asyncio.Task[None] | None = None
        self._waiting: _Waiting | None = None
        self._earlier: deque[str] = deque(maxlen=3)
        self._unfinished: tuple[Task, str] | None = None  # the last order that did not get done, and its line in `_earlier`
        self._loop: asyncio.AbstractEventLoop | None = None
        self._answered_at = float("-inf")  # when the model last finished a reply

    # ------------------------------------------------------------ lifecycle

    async def start(self) -> list[str]:
        """Returns problems that do not stop Groundjump from working."""
        self._loop = asyncio.get_running_loop()
        await self.worker.start()
        return await self.commands.start()

    async def warm_up(self) -> None:
        """Load the model, learn what it can do, and have it read the fixed instructions once.
        Local servers keep that in their prompt cache, so the first real order starts fast.
        A paid model is only asked for what it can do, never for an answer."""
        if self.model is None:
            return
        await self.model.prepare()
        self.eyes.meet(self.model)
        system = self._system(self.model)
        await self.model.expect(system)
        if self.model.caps.paid:
            return
        async with contextlib.aclosing(self.model.stream(Request(system, "The user said: wait", max_tokens=1))) as out:
            with contextlib.suppress(ReplyCut):  # one token is all that was asked for, so it is always cut
                async for _ in out:
                    pass
        self._answered_at = time.monotonic()

    async def close(self) -> None:
        self.stop()
        await self.wait()
        await self.commands.close()
        if self.model:
            await self.model.close()
        await self.worker.close()

    @property
    def busy(self) -> bool:
        return self.task is not None

    @property
    def waiting_for(self) -> str:
        waiting = self._waiting  # read once, because other threads ask too
        return waiting.kind if waiting else ""

    @property
    def working(self) -> bool:
        """Busy, and not waiting for the user, nor for the rest of a sentence."""
        task = self.task
        return task is not None and not task.talking and not self.waiting_for

    async def wait(self) -> None:
        """Until the current task ends."""
        while self._runner and not self._runner.done():
            await asyncio.wait({self._runner})

    # ---------------------------------------------------------------- input

    def submit(self, text: str, *, trace: Trace | None = None, begun: bool = False) -> None:
        """One order from the user, typed or spoken. Never blocks. `begun`: the sentence whose first step was given
        to `begin` already."""
        text = text.strip()
        if not text:
            return
        if fastpath.is_stop(text):
            self.stop()
            return
        if begun and self._rest(text, trace):
            return
        if self.waiting_for != "question" and self.aside(text):
            return
        if self.waiting_for != "question" and self.shown.order(text):
            return  # "bigger", "hide that": a running task goes on, and a pending yes or no stays open
        if self._waiting and self._answer(text):
            return
        if self.task and not self._waiting and reply(text, self.called) == ALWAYS and self.executor.no_more(self.task):
            return  # said a moment after the yes: about that one, and no reason to interrupt
        if self.task:
            self.events.emit("steer", text=text)
            self.task.redirect(text)
            self._release(None)
            return
        self.task = Task(trace or Trace())
        if not (self._unfinished and fastpath.is_resume(text) and self._resume(self.task, *self._unfinished)):
            self.task.inbox.append(text)
        self._runner = asyncio.get_running_loop().create_task(self._run(self.task))

    def _resume(self, task: Task, old: Task, line: str) -> bool:
        """"Continue": the same orders again, and the model is told what ran before. Permissions are asked for anew."""
        self._unfinished = None
        if line in self._earlier:
            self._earlier.remove(line)  # which lists what must not be done again
        task.goals, task.surface, task.approved = list(old.goals), old.surface, set(old.approved)
        task.said = list(old.said)
        task.history = [*old.history, "- then it was stopped, perhaps in the middle of a step. Now the user says: continue. "
                        "Look at the screen, skip what is already done and go on from there"]  # fmt: skip
        return True

    def decide(self, yes: bool) -> None:
        """A yes or no from the approve and deny keys."""
        if self._waiting and self._waiting.kind == "confirm":
            self._release(yes)

    def stop(self, why: str = "") -> None:
        """Stop everything now. Safe from any thread, and safe to call twice."""
        task, runner, loop = self.task, self._runner, self._loop
        if task is None or runner is None or loop is None:
            return
        task.stopped_by = task.stopped_by or why
        task.stop_token.cancel()
        with contextlib.suppress(RuntimeError):  # the loop has already closed
            loop.call_soon_threadsafe(runner.cancel)

    def _answer(self, text: str) -> bool:
        assert self._waiting
        if self._waiting.kind == "question":
            self._release(text)
            return True
        if (said := reply(text, self.called)) is None:
            return False  # anything else is a new instruction, so the pending action is dropped
        self._release(said)
        return True

    def _release(self, value: str | bool | None) -> None:
        if self._waiting and not self._waiting.future.done():
            self._waiting.future.set_result(value)

    async def _ask_user(self, kind: str, text: str, full: str = "") -> str | bool | None:
        """`full`: what `text` had to shorten, for the terminal."""
        if self.task and (self.task.inbox or self.task.ahead):
            return None
        self._waiting = _Waiting(kind, asyncio.get_running_loop().create_future())
        self.events.status("confirm" if kind == "confirm" else "asking", text)
        self.events.emit(kind, text=text, **({"full": full} if full else {}))
        try:
            with self.task.trace.span("waiting_for_user") if self.task else contextlib.nullcontext():
                return await self._waiting.future
        finally:
            self._waiting = None
            if self.task:
                self.task.heard_at = time.monotonic()
            self.events.emit("answered")

    # ----------------------------------------------------------------- task

    async def _run(self, task: Task) -> None:
        state, text = "done", ""
        try:
            text = await self._work(task)
        except asyncio.CancelledError:
            state, text = "stopped", f"Stopped. {task.stopped_by}".strip()
        except (ModelError, PlatformError) as exc:
            state, text = "error", str(exc)
            task.trace.error = whereabouts(exc)
        except Exception as exc:
            log.exception("task failed")
            task.trace.error = whereabouts(exc)
            state, text = "error", f"Something went wrong: {exc}"
        finally:
            task.trace.mark("finished")
            task.trace.end = state
            self.last_trace = task.trace
            self.trace_log.write(task.trace)
            if task.goals:
                self._earlier.append(f"{_as_listed(task.goals[-1])} ({state}: {clip(text, 300)})")
                self._unfinished = (task, self._earlier[-1]) if state != "done" else None
            self._hushed = task.talking and state == "stopped"
            self.task = None
            self.live.leave()
            self.events.emit("clear")
            self.events.emit("finished", ok=state == "done", state=state, text=text, timing=task.trace.line())
            self.events.status("idle" if state == "done" else state, text)

    async def _work(self, task: Task) -> str:
        snap, early = await self._first_look(task)
        if task.begun:
            snap, early = await self._ahead(task, snap), False
        look = Look(snap)
        while True:
            if task.inbox:  # a simple order is never matched on a screen that has not held still
                snap = await self.settler.steady(task, look)
            while task.inbox:
                task.ready_for_orders()
                text = task.inbox.popleft()
                known, acted = len(task.goals), len(task.tried)
                outcome, snap = await self._order(task, text, snap)
                # no match on the early look, so look properly. Not when a part is done already: "undo, then ..."
                if early and len(task.goals) > known and len(task.tried) == acted:
                    early = False
                    task.goals.pop()
                    outcome, snap = await self._order(task, text, await self._snapshot(task))
                if outcome is Outcome.DENIED and not task.inbox:
                    return "OK, I left it."
                look = Look(snap)
            if not task.goals:
                return task.closing
            if self.model is None:
                raise ModelError("That order needs a model, and none is set up. Run: uv run groundjump doctor")
            if task.turns >= self.config.max_turns:
                raise ModelError(f"I gave up after {task.turns} steps without finishing.")
            if task.troubles >= self.config.max_troubles:
                raise ModelError("I got stuck, so I stopped. Last step: " + task.history[-1].lstrip("- "))
            task.turns += 1
            task.reported, task.fresh = [], []
            task.moved = task.by_sight = task.touched = False
            tried = len(task.tried)
            outcome, snap = await self._think(task, look)
            if outcome is Outcome.DENIED and not task.inbox:
                return "OK, I left it."
            if outcome is Outcome.DONE and not task.inbox:
                return task.closing or "Done."
            steps, old = len(task.tried), snap.signature()
            task.before, task.shown = (snap, None) if task.touched else (None, snap)
            # a paid model is never asked on a screen that may still change: a dropped request costs money
            if task.touched:
                look = await self.settler.look(task, snap, speculate=not self.model.caps.paid)
            else:  # it only read or looked, so there is nothing to wait for
                look = Look(await self._snapshot(task))
            snap = look.snap
            if steps == tried and snap.signature() == old:
                task.idle += 1  # it only waited, looked or talked, and nothing happened
                if task.idle > IDLE_TURNS:
                    task.trouble("nothing has changed for a while. Do a step, or say why not and finish", "idle")
                    task.trace.failed("turn", "idle")
            else:
                task.idle = 0
            if steps > tried and snap.signature() == old and not task.by_sight:  # else the new picture shows it
                task.note("after that, nothing in the list of elements changed")
            if snap.signature() != old:
                task.worked()

    async def _order(self, task: Task, text: str, snap: Snapshot) -> tuple[Outcome, Snapshot]:
        """Try the fast path, step by step. Whatever it cannot do becomes a goal for the model."""
        task.said.append(text)
        rest, task.begun = rest_of(text, task.begun) if task.begun else None, ""
        for index, step in enumerate(fastpath.split_steps(text) if rest is None else rest):
            if index:
                snap = await self.settler.settle(task, snap)
            with task.trace.span("fast_match"):
                actions = fastpath.plan(step, snap, self.platform.shortcuts, self.platform.has_app)
            if actions is None:
                task.goals.append(text)
                task.surface = surface(text, snap, drawing=bool(task.surface)) or task.surface
                return Outcome.NEXT, snap
            task.trace.used("fast")
            task.moved = False
            for action in actions:
                before = task.troubles
                outcome = await self._perform(task, action, snap)
                if outcome is Outcome.DENIED or task.inbox:
                    return outcome, snap
                if task.troubles > before:  # it looked simple but did not work, so let the model look
                    if self.model is None:
                        raise PlatformError(task.history[-1].lstrip("- "))
                    task.goals.append(text)
                    return Outcome.NEXT, await self.settler.settle(task, snap)
        if task.goals:
            task.note(f"the user also ordered {text!r} directly, and it is already done")
            snap = await self.settler.settle(task, snap)
        return Outcome.NEXT, snap

    async def _perform(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        if touches := action.do not in PASSIVE:
            await self.settler.watch()  # from here on, a change on screen is a sign that this action shows
        outcome = await self.executor.perform(task, action, snap)
        if touches:
            task.touched = True  # only now, so that an action can tell whether a line before it did something
            task.trace.acted()
        return outcome

    async def _think(self, task: Task, look: Look) -> tuple[Outcome, Snapshot]:
        """A turn, on a look at the screen that may not have held still yet. If it did not, the turn starts
        again on the newer screen, and nothing from the old reply is done."""
        assert self.model
        paid, picture = self.model.caps.paid, task.want_picture  # making a request uses it up, and the next one needs it as much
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
                task.want_picture, task.shown = picture, task.shown or look.snap
                look = await self.settler.after(task, changed, speculate=not paid)
            except Stale as stale:
                task.want_picture = picture
                look = await self.settler.retry(task, look, stale)

    def _others(self, task: Task) -> list[str]:
        """Older orders, which the model must not do again. Without those given again now in the same words: to be told
        both "do this" and "never do this again" makes a model go in circles."""
        again = tuple(f"{_as_listed(goal)} (" for goal in task.goals)
        return [line for line in self._earlier if not line.startswith(again)]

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

    # --------------------------------------------------------------- screen

    async def _snapshot(self, task: Task) -> Snapshot:
        started = time.monotonic()
        with task.trace.span("snapshot"):
            snap = await self.live.look()
        if time.monotonic() - started > 1:  # only how much there was, never what
            task.trace.step(f"slow_read:{len(snap.elements)}{'+' if snap.truncated else ''}")
        return snap


def _as_listed(goal: str) -> str:
    return repr(clip(goal, 300))
