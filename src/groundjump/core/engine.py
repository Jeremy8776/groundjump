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
from . import fastpath, making, modes
from .actions import PASSIVE, Action
from .ahead import rest_of
from .answers import ALWAYS, answer
from .elements import Snapshot, clip
from .events import Events
from .executor import Executor
from .eyes import Eyes
from .joined import halves
from .latency import Trace, TraceLog, whereabouts
from .live import Live
from .resuming import Resuming
from .settle import Look, Settler
from .shown import Shown
from .steps import WHOLE, failure, pieces
from .surface import surface
from .switch import OPENS
from .talking import Talking
from .task import Outcome, Task
from .thinking import Thinking
from .worker import Worker

log = logging.getLogger("groundjump")
HOLD_SECONDS = 60  # how long an open command box holds the next step, when nothing changes in it
IDLE_TURNS = 3  # in a row. Enough for something slow to load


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
    about: str = ""  # the category of what needs a yes, see answers.answer


class Engine(Talking, Thinking, Resuming):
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
        self.on_stop: Callable[[], None] = lambda: None  # quick, and safe from any thread: drops what is still being heard
        self._held_until = 0.0  # see `hold`
        self.task: Task | None = None
        self.last_trace: Trace | None = None
        self._runner: asyncio.Task[None] | None = None
        self._waiting: _Waiting | None = None
        self._earlier: deque[str] = deque(maxlen=3)
        self._unfinished: tuple[Task, str] | None = None
        self._last: Task | None = None
        self._late: deque[tuple[str, Trace | None]] = deque()  # said while a stopped task was still ending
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
        """Busy, and not waiting for the user, nor for the rest of a sentence, nor for something on the screen."""
        task = self.task
        return task is not None and not task.talking and not task.watching and not self.waiting_for

    @property
    def watching(self) -> bool:
        """It waits for something on the screen, perhaps for long, and the user does other things. Also after that, until it
        touches the desktop again: else the user's own hand would stop it just before it tells the result. Any thread may ask."""
        task = self.task
        return task is not None and task.watching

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
        self.hold(False)
        if begun and self._rest(text, trace):
            return
        if self.waiting_for != "question" and self.aside(text):
            return
        if self.waiting_for != "question" and self.shown.order(text):
            return  # "bigger", "hide that": a running task goes on, and a pending yes or no stays open
        if self.task and self.task.stop_token.cancelled:
            self._late.append((text, trace))
            return
        if self._waiting and self._answer(text):
            return
        if self.task and not self._waiting and answer(text, self.called, "") == ALWAYS and self.executor.no_more(self.task):
            return  # said a moment after the yes: about that one, and no reason to interrupt
        if self.task:
            self.events.emit("steer", text=text)
            self.task.redirect(text)
            self._release(None)
            return
        self.task = Task(trace or Trace())
        if not self._take_up(self.task, text):
            self.task.inbox.append(text)
        self._runner = asyncio.get_running_loop().create_task(self._run(self.task))

    def decide(self, yes: bool) -> None:
        """A yes or no from the approve and deny keys."""
        if self._waiting and self._waiting.kind == "confirm":
            self._release(yes)

    def hold(self, on: bool) -> None:
        """While the user is writing in the command box, no new step touches the desktop: it would take the keyboard away.
        Call it with True when the box opens and again at every change in it, and with False when it closes. A stop and a
        new order let go too, and so does HOLD_SECONDS without a call. Safe from any thread."""
        self._held_until = time.monotonic() + HOLD_SECONDS if on else 0.0

    async def _let_go(self, task: Task) -> bool:
        """Wait while the command box is open. Whether it was."""
        if time.monotonic() >= self._held_until:
            return False
        with task.trace.span("waiting_for_user"):
            while time.monotonic() < self._held_until:  # noqa: ASYNC110  (other threads set it)
                await asyncio.sleep(0.02)
        task.heard_at = time.monotonic()  # what was typed in the box is no reason to wait for quiet hands
        return True

    def stop(self, why: str = "") -> None:
        """Stop everything now. Safe from any thread, and safe to call twice."""
        try:
            self.on_stop()
        except Exception:
            log.exception("on_stop failed")  # the task has to stop all the same
        self.hold(False)
        self._late.clear()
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
        if (said := answer(text, self.called, self._waiting.about)) is None:
            return False  # anything else is a new instruction, so the pending action is dropped
        self._release(said)
        return True

    def _release(self, value: str | bool | None) -> None:
        if self._waiting and not self._waiting.future.done():
            self._waiting.future.set_result(value)

    async def _ask_user(self, kind: str, text: str, full: str = "", about: str = "") -> str | bool | None:
        """`full`: what `text` had to shorten, for the terminal."""
        if self.task and (self.task.steered or self.task.ahead):
            return None
        self._waiting = _Waiting(kind, asyncio.get_running_loop().create_future(), about)
        self.events.status("confirm" if kind == "confirm" else "asking", text)
        self.events.emit(kind, text=text, **({"full": full} if full else {}))
        try:
            with self.task.trace.span("waiting_for_user") if self.task else contextlib.nullcontext():
                said = await self._waiting.future
        finally:
            self._waiting = None
            if self.task:
                self.task.heard_at = time.monotonic()
            self.events.emit("answered")
        if self.task and (said is True or said == ALWAYS):
            self.task.agreed += 1
            await self._let_go(self.task)
            if self.task.steered:  # said after the yes, so the yes does not count any more
                return None
        return said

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
            task.stop_token.cancel()  # each task has its own. A late step in an app that hung must not happen after the end
            task.trace.mark("finished")
            task.trace.end = state
            self.last_trace = task.trace
            self.trace_log.write(task.trace)
            self._remember(task, state, text)
            self._hushed = task.talking and state == "stopped"
            self.task = None
            self.live.leave()
            self.events.emit("clear")
            self.events.emit("finished", ok=state == "done", state=state, text=text, timing=task.trace.line())
            self.events.status("idle" if state == "done" else state, text)
            waiting = list(self._late)
            self._late.clear()
            for order, trace in waiting:
                self.submit(order, trace=trace)

    async def _work(self, task: Task) -> str:
        snap, early = await self._first_look(task)
        if task.begun:
            snap, early = await self._ahead(task, snap), False
        look = Look(snap)
        while True:
            if task.inbox or task.due:  # a simple order is never matched on a screen that has not held still
                snap = await self.settler.steady(task, look)
            while task.inbox or task.due:
                task.ready_for_orders()
                text, steps = (task.inbox.popleft(), None) if task.inbox else task.due.popleft()
                task.starts()
                if steps is None:
                    task.orders.append(text)
                    task.said.append(text)
                    if not task.begun:
                        task.tried.clear()  # the user may well want the same thing twice
                if snap is task.acted_on:  # an order before this one did something, so that look is old
                    snap = await self.settler.settle(task, snap)
                known, acted = len(task.goals), len(task.tried)
                outcome, snap = await self._order(task, text, snap, steps)
                # no match on the early look, so look properly. Not when a part is done already: "undo, then ..."
                if early and len(task.goals) > known and len(task.tried) == acted and not task.steered:
                    early = False
                    task.goals.pop()
                    outcome, snap = await self._order(task, text, await self._snapshot(task), steps)
                if outcome is Outcome.DENIED:  # that ends this order, but not one that it had interrupted
                    task.left = []
                    if not (task.inbox or task.due or task.goals):
                        return "OK, I left it."
                look = Look(snap)
            if not task.goals:
                return task.closing
            if self.model is None:
                raise ModelError("That order needs a model, and none is set up. Run: uv run groundjump model")
            if task.turns >= self.config.max_turns + min(task.waits, self.config.max_turns) + (making.TURNS_PER_PART * len(task.plan.parts) if task.plan else 0):
                raise ModelError(f"I gave up after {task.turns} steps without finishing.")
            if task.troubles >= self.config.max_troubles:
                raise ModelError("I got stuck, so I stopped. Last step: " + clip(task.history[-1].lstrip("- "), 300))
            task.turns += 1
            task.reported, task.fresh = [], []
            task.moved = task.by_sight = task.touched = False
            tried, waits = len(task.tried), task.waits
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
            if steps == tried and waits == task.waits and snap.signature() == old:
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

    async def _order(self, task: Task, text: str, snap: Snapshot, left: list[str] | None = None) -> tuple[Outcome, Snapshot]:
        """Try the fast path, step by step. Whatever it cannot do becomes a goal for the model. `left`: the steps still to do,
        when some of them have run before."""
        rest, task.begun = rest_of(text, task.begun) if task.begun else None, ""
        steps = deque(left or (fastpath.split_steps(text) if rest is None else rest))
        first, begun = True, False
        while steps:
            if not first:
                snap = await self.settler.settle(task, snap)
            first, step = False, steps.popleft()
            with task.trace.span("fast_match"):
                known = snap, self.platform.shortcuts, self.platform.has_app
                actions = fastpath.plan(step, *known)
                if actions is None and (two := halves(step, *known)):
                    actions = fastpath.plan(two[0], *known)
                    step = two[0]
                    steps.appendleft(two[1])
            if actions is None:
                self._for_the_model(task, text, snap)
                return Outcome.NEXT, snap
            task.trace.used("fast")
            task.moved = False
            todo = pieces(step, actions, snap)
            for action in actions:
                task.left = [*todo, *steps]
                before, noted = task.troubles, len(task.history)
                outcome = await (self._perform if begun else self._begin)(task, action, snap)
                begun = True
                if outcome is Outcome.DENIED:
                    return outcome, snap
                line = task.history[-1] if len(task.history) > noted else ""
                asked = outcome is Outcome.LOOK and not line  # it needed a yes, and got other words
                if half := "interrupted by the user" in line:
                    todo = task.left[: len(task.left) - len(steps)]  # counted presses have kept only the rest, see reflex.py
                if task.troubles <= before and not (asked or half or task.held):  # a step that works sets it to 0
                    todo = todo[1:]
                    task.left = [*todo, *steps]  # at once, because a stop may come while the screen settles
                if task.steered:
                    self._put_off(task, text, action, snap, asked=asked, half=half)
                    return outcome, snap
                if task.troubles > before:  # it looked simple but did not work, so let the model look
                    if self.model is None:
                        return self._failed(task, failure(todo[0], line, task.why)), snap
                    self._for_the_model(task, text, snap)
                    return Outcome.NEXT, await self.settler.settle(task, snap)
        task.left = []
        if task.goals:
            task.note(f"the user also ordered {text!r} directly, and it is already done")
            snap = await self.settler.settle(task, snap)
        return Outcome.NEXT, snap

    async def _begin(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        """The first action of a simple order. Orders that are given one right after the other run in that order, so one
        that comes in before this action has happened does not take its place. After a yes it does: it takes the yes back."""
        noted, agreed = len(task.history), task.agreed
        while action.do not in PASSIVE and not await self._let_go(task):
            task.starts()
            outcome = await self._perform(task, action, snap)
            if not (action.do in WHOLE and task.steered and task.agreed == agreed and "interrupted by the user" in "".join(task.history[noted:])):
                return outcome
            del task.history[noted:]
        return await self._perform(task, action, snap)

    def _for_the_model(self, task: Task, text: str, snap: Snapshot) -> None:
        task.goals.append(text)
        task.left = []
        task.surface = surface(text, snap, drawing=bool(task.surface)) or task.surface

    def _put_off(self, task: Task, text: str, action: Action, snap: Snapshot, *, asked: bool, half: bool) -> None:
        """The user said something new during a simple order. What is left of that order still counts: the model sees both,
        and without a model it comes after the new one. `asked`: this action needed a yes and got other words, so it was not
        done, and as the last step it is dropped. `half`: it was interrupted."""
        left, task.left = task.left, []
        if not left or (asked and len(left) == 1):
            return
        if self.model:
            if asked:
                task.note(f"{action.short()} -> not done: the user was asked about it and said something else. Only do it if they still want it")
            self._for_the_model(task, text, snap)
            return
        if partly := half and action.do not in WHOLE and not (action.do == "repeat" and not action.until):
            self.events.emit("say", text=f"I did not finish this: {clip(left[0], 80)}")
        if due := left[partly:]:
            task.due.append((text, due))

    async def _perform(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        task.held = False
        if touches := action.do not in PASSIVE:
            await self._let_go(task)
            if task.steered:
                task.held = True
                task.note(f"{action.short()} -> not done: the user said something new first")
                return Outcome.LOOK
            task.watching = False
            await self.settler.watch()  # from here on, a change on screen is a sign that this action shows
        before = task.troubles
        outcome = await self.executor.perform(task, action, snap)
        if touches:
            task.acted_on = snap
            if action.do not in OPENS and task.troubles <= before:
                task.opened = None
            task.touched = True  # only now, so that an action can tell whether a line before it did something
            task.trace.acted()
        return outcome

    # --------------------------------------------------------------- screen

    async def _snapshot(self, task: Task) -> Snapshot:
        started = time.monotonic()
        with task.trace.span("snapshot"):
            snap = await self.live.look()
        if time.monotonic() - started > 1:  # only how much there was, never what
            task.trace.step(f"slow_read:{len(snap.elements)}{'+' if snap.truncated else ''}")
        return snap
