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
from ..models.base import Model, ModelError, Request
from ..platform.base import Platform, PlatformError
from . import fastpath
from .actions import Action, ActionError, ActionStream
from .drawing import PAPER, height
from .elements import Snapshot
from .events import Events
from .executor import Executor
from .latency import Trace, TraceLog
from .picture import encode
from .prompt import SURFACE_HINTS, system_prompt, user_prompt
from .screens import spoken_names
from .shown import Shown
from .surface import surface
from .task import Outcome, Task
from .worker import Worker

log = logging.getLogger("groundjump")
_END = object()
_CUT = object()  # the reply went far over its limit
CHARS_PER_TOKEN = 5  # generous, so that only a reply far over its limit is cut
IDLE_TURNS = 3  # in a row. Enough for something slow to load
WARM_SECONDS = 6.0  # how old an early look at the screen may be


@dataclass
class EngineConfig:
    careful: bool = False  # show each step and look again after it
    max_turns: int = 30
    max_troubles: int = 4
    first_text_s: float = 180  # a local model may still have to load
    next_text_s: float = 30  # once it is writing, a longer silence means that it hangs
    settle_change_ms: int = 250  # how long to wait for a first sign of change
    settle_limit_ms: int = 1500  # how long to wait for the screen to stop changing
    settle_step_ms: int = 40


@dataclass
class _Waiting:
    kind: str  # "confirm" or "question"
    future: asyncio.Future[str | bool | None]


class Engine:
    def __init__(
        self,
        platform: Platform,
        model: Model | None,
        events: Events,
        *,
        commands: CommandRegistry | None = None,
        config: EngineConfig | None = None,
        trace_log: TraceLog | None = None,
    ) -> None:
        self.config = config or EngineConfig()
        self.model = model
        self.events = events
        self.commands = commands or CommandRegistry()
        self.worker = Worker(platform)
        self.platform = platform
        self.trace_log = trace_log or TraceLog(None)
        self.shown = Shown(events, drawing=platform.caps.drawing)
        self.executor = Executor(
            self.worker, events, self.commands, self._ask_user, self.shown, careful=self.config.careful
        )
        if model:
            self.executor.coordinates = model.caps.coordinates
        self.called = ""  # what the user calls it
        self.aside: Callable[[str], bool] = lambda text: False  # takes orders about the app itself, such as its name
        self.task: Task | None = None
        self.last_trace: Trace | None = None
        self._runner: asyncio.Task[None] | None = None
        self._waiting: _Waiting | None = None
        self._earlier: deque[str] = deque(maxlen=3)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._warm: asyncio.Future[Snapshot] | None = None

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
        self.executor.coordinates = self.model.caps.coordinates
        system = self._system(self.model)
        await self.model.expect(system)
        if self.model.caps.paid:
            return
        async with contextlib.aclosing(self.model.stream(Request(system, "The user said: wait", max_tokens=1))) as out:
            async for _ in out:
                pass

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
        """Busy, and not waiting for the user."""
        return self.busy and not self.waiting_for

    async def wait(self) -> None:
        """Until the current task ends."""
        while self._runner and not self._runner.done():
            await asyncio.wait({self._runner})

    # ---------------------------------------------------------------- input

    def submit(self, text: str, *, trace: Trace | None = None) -> None:
        """One order from the user, typed or spoken. Never blocks."""
        text = text.strip()
        if not text:
            return
        if fastpath.is_stop(text):
            self.stop()
            return
        if self.waiting_for != "question" and self.aside(text):
            return
        if self.waiting_for != "question" and self.shown.order(text):
            return  # "bigger", "hide that": a running task goes on, and a pending yes or no stays open
        if self._waiting and self._answer(text):
            return
        if self.task:
            self.events.emit("steer", text=text)
            self.task.redirect(text)
            self._release(None)
            return
        self.task = Task(trace or Trace())
        self.task.inbox.append(text)
        self._runner = asyncio.get_running_loop().create_task(self._run(self.task))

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
        if fastpath.is_yes(text) or fastpath.is_no(text):
            self._release(fastpath.is_yes(text))
            return True
        return False  # anything else is a new instruction, so the pending action is dropped

    def _release(self, value: str | bool | None) -> None:
        if self._waiting and not self._waiting.future.done():
            self._waiting.future.set_result(value)

    async def _ask_user(self, kind: str, text: str) -> str | bool | None:
        if self.task and self.task.inbox:
            return None
        self._waiting = _Waiting(kind, asyncio.get_running_loop().create_future())
        self.events.status("confirm" if kind == "confirm" else "asking", text)
        self.events.emit(kind, text=text)
        try:
            return await self._waiting.future
        finally:
            self._waiting = None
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
        except Exception as exc:  # noqa: BLE001
            log.exception("task failed")
            state, text = "error", f"Something went wrong: {exc}"
        finally:
            task.trace.mark("finished")
            self.last_trace = task.trace
            self.trace_log.write(task.trace)
            if task.goals:
                self._earlier.append(f"{task.goals[-1]!r} ({state}: {text})")
            self.task = None
            self.events.emit("clear")
            self.events.emit("finished", ok=state == "done", state=state, text=text, timing=task.trace.line())
            self.events.status("idle" if state == "done" else state, text)

    async def _work(self, task: Task) -> str:
        snap, early = await self._first_look(task)
        while True:
            while task.inbox:
                task.ready_for_orders()
                text = task.inbox.popleft()
                known = len(task.goals)
                outcome, snap = await self._order(task, text, snap)
                if early and len(task.goals) > known:  # no match on the early look, so look properly
                    early = False
                    task.goals.pop()
                    outcome, snap = await self._order(task, text, await self._snapshot(task))
                if outcome is Outcome.DENIED and not task.inbox:
                    return "OK, I left it."
            if not task.goals:
                return task.closing
            if self.model is None:
                raise ModelError("That order needs a model, and none is set up. Run: uv run groundjump doctor")
            if task.turns >= self.config.max_turns:
                raise ModelError(f"I gave up after {task.turns} steps without finishing.")
            if task.troubles >= self.config.max_troubles:
                raise ModelError("I got stuck, so I stopped. Last step: " + task.history[-1].lstrip("- "))
            task.turns += 1
            task.moved = False
            tried = len(task.tried)
            outcome = await self._turn(task, snap)
            if outcome is Outcome.DENIED and not task.inbox:
                return "OK, I left it."
            if outcome is Outcome.DONE and not task.inbox:
                return task.closing or "Done."
            steps, old = len(task.tried), snap.signature()
            snap = await self._settle(task, snap)
            if steps == tried and snap.signature() == old:
                task.idle += 1  # it only waited, looked or talked, and nothing happened
                if task.idle > IDLE_TURNS:
                    task.trouble("nothing has changed for a while. Do a step, or say why not and finish")
            else:
                task.idle = 0
            if steps > tried and snap.signature() == old:
                task.note("after that, nothing in the list of elements changed")

    async def _order(self, task: Task, text: str, snap: Snapshot) -> tuple[Outcome, Snapshot]:
        """Try the fast path, step by step. Whatever it cannot do becomes a goal for the model."""
        for index, step in enumerate(fastpath.split_steps(text)):
            if index:
                snap = await self._settle(task, snap)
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
                outcome = await self.executor.perform(task, action, snap)
                if outcome is Outcome.DENIED or task.inbox:
                    return outcome, snap
                if task.troubles > before:  # it looked simple but did not work, so let the model look
                    if self.model is None:
                        raise PlatformError(task.history[-1].lstrip("- "))
                    task.goals.append(text)
                    return Outcome.NEXT, await self._settle(task, snap)
        if task.goals:
            task.note(f"the user also ordered {text!r} directly, and it is already done")
            snap = await self._settle(task, snap)
        return Outcome.NEXT, snap

    async def _turn(self, task: Task, snap: Snapshot) -> Outcome:
        """One model reply. Its actions run while the rest of the reply is still being written."""
        assert self.model
        task.trace.used("model")
        self.events.status("thinking", task.goals[-1])
        request = await self._request(task, snap)
        queue: asyncio.Queue[object] = asyncio.Queue()
        reader = asyncio.create_task(self._read(request, queue, task.trace))
        acted = 0
        try:
            while True:
                item = await self._next(queue, task)
                if item is None:
                    return Outcome.LOOK
                if item is _END:
                    break
                if item is _CUT:
                    return task.trouble("your reply was far too long and was cut off. Draw with fewer points, in several short lines")
                if isinstance(item, Exception):
                    if not isinstance(item, ActionError):
                        raise item
                    task.note(f"a line of your reply was not usable: {item}")
                    continue
                assert isinstance(item, Action)
                acted += 1
                outcome = await self.executor.perform(task, item, snap)
                if outcome is not Outcome.NEXT:
                    return outcome
        finally:
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
        if not acted:
            return task.trouble('your reply had no action in it. Reply only with action lines, or {"do":"done"}')
        return Outcome.LOOK

    async def _next(self, queue: asyncio.Queue[object], task: Task) -> object | None:
        """Next item from the model, or None as soon as the user says something new."""
        if task.inbox:
            return None
        if not queue.empty():
            return queue.get_nowait()
        get = asyncio.ensure_future(queue.get())
        redirected = asyncio.ensure_future(task.redirected.wait())
        try:
            await asyncio.wait({get, redirected}, return_when=asyncio.FIRST_COMPLETED)
            return None if redirected.done() else get.result()
        finally:
            get.cancel()
            redirected.cancel()

    async def _read(self, request: Request, queue: asyncio.Queue[object], trace: Trace) -> None:
        assert self.model
        parser, started = ActionStream(), trace.now_ms()
        first_text = first_action = False
        # Not every provider keeps to max_tokens, and one endless line looks like a freeze: nothing is done until it ends.
        left = request.max_tokens * CHARS_PER_TOKEN
        try:
            async with contextlib.aclosing(self.model.stream(request)) as chunks:
                while left > 0:
                    try:
                        async with asyncio.timeout(self.config.next_text_s if first_text else self.config.first_text_s):
                            chunk = await anext(chunks, None)
                    except TimeoutError as exc:
                        raise ModelError("The model stopped answering, so I stopped. Please try again.") from exc
                    if chunk is None:
                        break
                    left -= len(chunk)
                    if not first_text:
                        first_text = True
                        trace.add("model_first_token", trace.now_ms() - started)
                    for item in parser.feed(chunk):
                        if not first_action:
                            first_action = True
                            trace.add("model_first_action", trace.now_ms() - started)
                        queue.put_nowait(item)
            queue.put_nowait(_END if left > 0 else _CUT)
        except Exception as exc:  # noqa: BLE001  (handed to the consumer, which raises it)
            queue.put_nowait(exc)
        finally:
            trace.add("model_reply", trace.now_ms() - started)

    def _system(self, model: Model) -> str:
        caps = self.platform.caps
        notes = " ".join(part for part in (f"The user calls you {self.called}." if self.called else "", caps.notes) if part)
        return system_prompt(model.caps, self.commands.specs(), caps.name, notes, drawing=self.shown.can_draw, painting=caps.painting)

    async def _request(self, task: Task, snap: Snapshot) -> Request:
        assert self.model
        caps, notes = self.model.caps, []
        task.picture = task.picture_rect = None
        if (task.want_picture or snap.sparse) and caps.vision and self.platform.caps.capture and snap.window:
            with task.trace.span("picture"):
                shot = await self.worker.run(self.platform.capture)
                task.picture = await asyncio.to_thread(encode, shot.image, caps)
            task.picture_rect = shot.rect
            notes.append("A picture of the window is attached.")
        elif snap.sparse and not caps.vision:
            notes.append("This window shows few elements, and you cannot see pictures. If you cannot go on, say so.")
        task.want_picture = False
        if self.shown.can_draw:
            tall = height(snap.window.rect if snap.window else None)
            notes.append(f'The paper for "draw" is {PAPER[0]} wide and {PAPER[1]} high. With "at":"window" it is 1000 wide and {tall} high.')
            if drawn := self.shown.drawn:
                notes.append("Your drawing that is on the screen now. Erase it first, unless the user wants to add to it: " + drawn)
        if hint := SURFACE_HINTS.get(task.surface):
            notes.append(hint)
        if names := spoken_names(fastpath.normalise_words(task.goals[-1]), snap.screens, snap.screen):
            notes.append(names)
        return Request(
            system=self._system(self.model),
            user=user_prompt(
                goals=task.goals,
                earlier=list(self._earlier),
                history=task.history,
                screen=snap.render(),
                marker=task.marker,
                notes=notes,
            ),
            picture=task.picture,
        )

    # --------------------------------------------------------------- screen

    def prewarm(self) -> None:
        """The talk key went down: read the screen while the user is still speaking.

        Safe to act on, because every action reads its target again before it runs."""
        if not self.busy:
            self._warm = asyncio.ensure_future(self.worker.run(self.platform.snapshot))
            self._warm.add_done_callback(lambda f: f.cancelled() or f.exception())

    def _seen(self) -> Snapshot | None:
        """The prewarmed screen, once it is there. Any thread may ask."""
        warm = self._warm
        return warm.result() if warm and warm.done() and not warm.cancelled() and not warm.exception() else None

    def screen_names(self) -> list[str]:
        """Names on the prewarmed screen, to help speech recognition."""
        snap = self._seen()
        return [e.name for e in snap.elements if e.clickable and 2 < len(e.name) < 30] if snap else []

    def knows(self, text: str) -> bool:
        """Whether this is a simple order that can be carried out as it is. Any thread may ask."""
        snap = self._seen() or Snapshot(None)
        return fastpath.plan(text, snap, self.platform.shortcuts, self.platform.has_app) is not None

    async def _first_look(self, task: Task) -> tuple[Snapshot, bool]:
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
        return await self._snapshot(task), False

    async def _snapshot(self, task: Task) -> Snapshot:
        with task.trace.span("snapshot"):
            return await self.worker.run(self.platform.snapshot)

    async def _settle(self, task: Task, before: Snapshot) -> Snapshot:
        """Wait for the last action to show, then for the screen to hold still."""
        cfg, old = self.config, before.signature()
        with task.trace.span("settle"):
            started = task.trace.now_ms()
            snap = await self.worker.run(self.platform.snapshot)
            while (waited := task.trace.now_ms() - started) < cfg.settle_limit_ms and not task.inbox:
                if snap.signature() == old and waited >= cfg.settle_change_ms:
                    break
                await asyncio.sleep(cfg.settle_step_ms / 1000)
                newer = await self.worker.run(self.platform.snapshot)
                steady = newer.signature() == snap.signature() != old
                snap = newer
                if steady:
                    break
            return snap
