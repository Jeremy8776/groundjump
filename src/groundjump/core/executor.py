"""Carries out one action: find the live target, check safety, ask if needed, act, record.

Invariant: the safety verdict is always about a freshly read target, and after the user says
yes the target is read again. If it changed while they were deciding, nothing happens.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import replace

from ..commands.base import CommandError, CommandRegistry
from ..platform.base import Platform, PlatformError
from . import safety, space, web
from .actions import PASSIVE, Action
from .cancel import Cancelled
from .drawing import within
from .elements import Element, Rect, Snapshot, Window, quote
from .events import Events
from .matching import normalise
from .screens import Screen, find_screen, for_model, screen_at, title
from .shown import Shown
from .surface import APP, EITHER, SCREEN, answered, moves_windows, wish
from .task import Outcome, Task
from .worker import Worker

MAX_READ = 4000
_KEYBOARD = frozenset({"type", "key"})
# Doing one of these again on an unchanged screen is a model going round in circles.
_REPEATABLE = frozenset({"click", "set", "type", "click_at", "scroll", "paint"})

Ask = Callable[[str, str], Awaitable[str | bool | None]]


class Executor:
    """`ask(kind, text)` waits for the user: True/False for "confirm", text for "question",
    and None when the user said something else instead."""

    coordinates = "norm1000"  # how the current model points at pictures

    def __init__(
        self, worker: Worker, events: Events, commands: CommandRegistry, ask: Ask, shown: Shown, *, careful: bool = False
    ) -> None:
        self.worker = worker
        self.platform: Platform = worker.platform
        self.events = events
        self.commands = commands
        self.ask = ask
        self.shown = shown
        self.careful = careful
        self.pause = 0.7
        self.surface = ""  # what the user chose the last time that it was not clear, see surface.py

    async def perform(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        before = task.troubles
        outcome = await self._perform(task, action, snap)
        refused = task.troubles > before or outcome is Outcome.DENIED
        task.trace.step(action.do + "!" * refused)
        return outcome

    async def _perform(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        # Windows are found by title, not by id, so several can be placed in one reply.
        by_title = action.do == "window" and action.title
        if task.moved and action.do not in {"done", "say"} and not by_title:
            return Outcome.LOOK
        try:
            if action.do in PASSIVE and action.do != "read":
                return await self._passive(task, action, snap)
            outcome = await self._active(task, action, snap)
        except Cancelled:
            task.note(f"{action.short()} -> interrupted by the user, possibly half done")
            return Outcome.LOOK
        except (PlatformError, CommandError) as exc:
            return task.trouble(f"{action.short()} -> failed: {exc}")
        if outcome is Outcome.NEXT:
            task.troubles = 0
            # After these the model has something new to read, and lines it has already
            # written are guesses about it.
            if self.careful or action.do in {"read", "scroll"}:
                return Outcome.LOOK
        return outcome

    # -------------------------------------------------------------- passive

    async def _passive(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        if action.do == "done":
            task.closing = action.text
            if not task.inbox:
                self.shown.card(action.text, snap.window.rect if snap.window else None)
            return Outcome.DONE
        if action.do == "say":
            self.shown.card(action.text, snap.window.rect if snap.window else None)
            self.events.emit("say", text=action.text)
            task.note(f"you told the user: {quote(action.text, 200)}")
        elif action.do == "look":
            task.want_picture = True
            return Outcome.LOOK
        elif action.do == "wait":
            with task.trace.span("wait"), suppress(TimeoutError):  # something new from the user ends it
                await asyncio.wait_for(task.redirected.wait(), action.ms / 1000)
            return Outcome.LOOK
        elif action.do == "label":
            self._label(task, action, snap)
        elif action.do in {"mark", "draw", "erase"}:
            return await self._draw(task, action, snap)
        elif action.do == "text_size":
            task.note(f"{action.short()} -> {self.shown.resize(action.to)}")
        elif action.do == "ask":
            answer = await self.ask("question", action.text)
            if answer is None:
                return Outcome.LOOK
            task.note(f"you asked: {quote(action.text, 200)}. The user answered: {quote(str(answer), 1000)}")
            return Outcome.LOOK
        return Outcome.NEXT

    def _label(self, task: Task, action: Action, snap: Snapshot) -> None:
        element = snap.by_id(action.id)
        if element and element.rect:
            self.shown.note(element.rect, action.text)
        elif (point := self._to_screen(task, action.x, action.y)) is not None:
            self.shown.note(Rect(point[0] - 12, point[1] - 12, 24, 24), action.text)
        else:
            task.note(f"{action.short()} -> nothing to attach the label to")
            return
        task.note(f"{action.short()} -> shown")

    async def _draw(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        window, where = snap.window.rect if snap.window else None, ""
        if not self.shown.can_draw:
            return task.trouble(f"{action.short()} -> not possible: you cannot draw on this screen")
        if action.do == "erase":
            self.shown.erase()
        elif action.do == "draw":
            if not await self._right_surface(task, action, SCREEN, snap):
                return Outcome.LOOK
            at, named = wish(action.at, action.screen, task.goals)
            action = replace(action, at=at, screen=named)
            screen = self._screen(action, snap)
            place = " ".join(f"{name}={value}" for name, value in (("at", at), ("screen", named)) if value)
            area = self.shown.paper(place)
            if area is None:
                with task.trace.span("place"):
                    area = await self.worker.run(space.choose, self.platform, snap, at, screen)
            self.shown.draw(action.path, action.colour, action.fill, action.width, area, place)
            there = screen_at(area, snap.screens)
            where = f", on {title(there, snap.screens)}" if there and len(snap.screens) > 1 else ""
        else:
            if task.surface == APP and not await self._right_surface(task, action, SCREEN, snap):
                return Outcome.LOOK
            rect = self._marked(task, action, snap, window)
            if rect is None or rect.area == 0:
                return task.trouble(f"{action.short()} -> nothing there to mark")
            self.shown.mark(rect, action.shape)
        task.note(f"{action.short()} -> drawn on the user's screen{where}")
        return Outcome.NEXT

    async def _right_surface(self, task: Task, action: Action, mine: str, snap: Snapshot) -> bool:
        """Whether the user wants it drawn there: in the app itself, or on the screen over it."""
        if task.surface == EITHER and self.surface:
            task.surface = self.surface
        if task.surface == EITHER:
            name = snap.window.title if snap.window else "the app"
            answer = await self.ask("question", f"Draw in {name} itself, with its own tools, or only on the screen over it?")
            if answer is None:
                return False
            task.surface = self.surface = answered(str(answer), snap) or mine
            task.note(f"you asked whether to draw in the app or on the screen. The user answered: {quote(str(answer), 200)}")
        if task.surface in {"", mine}:
            return True
        task.trouble(f"{action.short()} -> not done: " + (
            'the user wants it in the app itself, so use its tools and "paint", not "draw" or "mark"' if task.surface == APP
            else 'the user wants it on the screen, over the apps. Use "draw", and do not touch the app'
        ))  # fmt: skip
        return False

    def _screen(self, action: Action, snap: Snapshot) -> Screen | None:
        """The screen an action names."""
        if not action.screen:
            return None
        if not snap.screens:
            raise PlatformError(f"I cannot tell the screens apart on {self.platform.caps.name} yet")
        if found := find_screen(action.screen, snap.screens, snap.screen):
            return found
        raise PlatformError(f"it is not clear which screen that is. {for_model(snap.screens)}")

    def _marked(self, task: Task, action: Action, snap: Snapshot, window: Rect | None) -> Rect | None:
        element = snap.by_id(action.id)
        if element and element.rect:
            return (element.rect.shared(window) if window else None) or element.rect
        start = self._to_screen(task, action.x, action.y)
        end = self._to_screen(task, action.to_x, action.to_y)
        if start is None or end is None:
            return None
        left, top = min(start[0], end[0]), min(start[1], end[1])
        return Rect(left, top, abs(end[0] - start[0]) + 1, abs(end[1] - start[1]) + 1)

    # --------------------------------------------------------------- active

    async def _active(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        if action.do == "call":
            return await self._call(task, action, snap)
        if action.do in {"open", "browse", "window", "focus_window"}:
            return await self._switch(task, action, snap)
        if action.do == "paint" and not await self._right_surface(task, action, APP, snap):
            return Outcome.LOOK

        with task.trace.span("check"):
            found = await self.worker.run(self._look_up, task, action, snap)
        by_sight = action.do == "paint" or action.x is not None
        if by_sight:  # the list does not show what comes of it, so the next turn gets a picture without asking
            task.want_picture = task.by_sight = True
        if isinstance(found, str):
            return task.trouble(f"{action.short()} -> not done: {found}")
        context = found
        # changing back to a colour used before is not going in circles
        attempt = (f"{_fingerprint(action, context.target)}|{task.painted}", snap.signature())
        if action.do in _REPEATABLE and attempt in task.tried:
            return task.trouble(
                f"{action.short()} -> not repeated: you already did exactly this on this screen. "
                'Do the next step, or write {"do":"done"} if the task is complete'
            )
        verdict = safety.check(action, context)
        if verdict.level == safety.BLOCK:
            self.events.emit("say", text=f"I did not do that: {verdict.reason}.")
            return task.trouble(f"{action.short()} -> blocked for safety: {verdict.reason}")

        target = context.target or (context.focused if action.do in _KEYBOARD else None)
        caption = _caption(action, target)
        if target and target.rect:
            self.events.highlight(target.rect, caption)
        spot = self._spot(task, action, target, context.window)
        self.events.pointer(spot)
        if verdict.level == safety.CONFIRM and verdict.grant not in task.grants:
            answer = await self._confirm(task, verdict, context.window)
            if answer is None:
                return Outcome.LOOK
            if not answer:
                task.note(f"{action.short()} -> the user said no")
                return Outcome.DENIED
            again = await self.worker.run(self._look_up, task, action, snap)
            if isinstance(again, str) or not _same(context, again):
                return task.trouble(f"{action.short()} -> not done: the screen changed while waiting for a yes")
            context = again
            if verdict.grant:
                task.grants.add(verdict.grant)
        elif self.careful:
            await asyncio.sleep(self.pause)

        self.events.status("acting", caption)
        with task.trace.span("act"):
            result = await self.worker.run(self._act, task, action, context, timeout=120)
        task.trace.mark("first_action")
        task.tried.add(attempt)
        task.painted += action.do == "paint"
        if action.do in {"click", "click_at"}:  # shown once it has really happened
            self.events.pointer(spot, action.how)
        elif action.do == "drag":
            self.events.pointer(spot, "left")
            self.events.pointer(self._to_screen(task, action.to_x, action.to_y), "left")
        # Ids change from screen to screen, so the history has to name what was acted on.
        named = f" on {target.describe()}" if target and action.do != "type" else ""
        task.note(f"{action.short()}{named} -> {result}")
        return Outcome.NEXT

    def _look_up(self, task: Task, action: Action, snap: Snapshot) -> safety.Context | str:
        """Worker thread. Returns the live context, or the reason the action cannot run."""
        window = self.platform.current_window()
        if window is None:
            return "there is no window to act on"
        if snap.window and window.id != snap.window.id:
            return "a different window is in front now"
        target: Element | None = None
        if action.id is not None:
            known = snap.by_id(action.id)
            if known is None:
                return f"there is no element {action.id} on this screen"
            target = self.platform.refresh(known)
            if target is None or not target.same_target(known):
                return "that element is gone or has changed"
            if action.do in {"click", "set"} and not target.enabled:
                return f"element {action.id} is {target.describe()}, and it is disabled"
            if action.do == "set" and "set" not in target.actions:
                return f"element {action.id} is {target.describe()}, not a text field. Check the id"
        elif action.do in {"click_at", "drag", "paint"}:
            point = self._to_screen(task, action.x, action.y)
            if action.do == "paint" and (canvas := self._marked(task, action, snap, window.rect)):
                point = canvas.center
            if point is None:
                return "you had no picture to point at, or it was an old one"
            if window.rect != task.picture_rect:
                return "the window moved since the picture was taken"
            target = self.platform.element_at(*point)
        if action.do == "paint" and (button := self._button_in_the_way(task, action, snap, target, window)):
            return f"a line would start on {button.describe()}, which is not part of the canvas"
        focused = self.platform.focused() if action.do in _KEYBOARD else None
        return safety.Context(snap, window, target, focused)

    def _canvas(self, task: Task, action: Action, snap: Snapshot, target: Element | None, window: Window | None) -> Rect | None:
        canvas = target.rect if target and action.id is not None else self._marked(task, action, snap, None)
        return canvas.shared(window.rect) if canvas and window and window.rect else None

    def _button_in_the_way(
        self, task: Task, action: Action, snap: Snapshot, target: Element | None, window: Window
    ) -> Element | None:
        """The safety check looks at the middle of the canvas, so a line may not press anything else in it."""
        canvas = self._canvas(task, action, snap, target, window)
        if canvas is None:
            return None
        starts = [Rect(*stroke[0], 1, 1) for stroke in within(action.path, canvas)]
        others = (
            e for e in snap.elements
            if e.clickable and e.rect and e.id != action.id and not safety.is_canvas(e, canvas)
        )  # fmt: skip
        return next((e for e in others if any(e.rect.contains(start) for start in starts)), None)

    def _act(self, task: Task, action: Action, context: safety.Context) -> str:
        """Worker thread. Every branch takes the token, so stop and redirect reach it."""
        platform, token, target = self.platform, task.action_token, context.target
        token.check()
        if action.do == "click":
            platform.click(target, action.how, token)
        elif action.do == "set":
            platform.set_text(target, action.text, token)
        elif action.do == "type":
            platform.type_text(action.text, token)
        elif action.do == "key":
            platform.press(action.keys, action.times, token)
        elif action.do == "scroll":
            platform.scroll(action.dir, action.amount, target, token)
        elif action.do == "read":
            return "data from the screen: " + quote(platform.read_text(target), MAX_READ)
        elif action.do == "click_at":
            platform.click_at(*self._to_screen(task, action.x, action.y), action.how, token)
        elif action.do == "drag":
            start = self._to_screen(task, action.x, action.y)
            end = self._to_screen(task, action.to_x, action.to_y)
            platform.drag(*start, *end, token)
        elif action.do == "paint":
            canvas = self._canvas(task, action, context.snapshot, target, context.window)
            if canvas is None:
                raise PlatformError("there is no canvas to draw on")
            platform.paint(within(action.path, canvas), token)
            return "drawn in the app. The list of elements does not show it"
        else:
            raise PlatformError(f"{action.do} is not supported here")
        return "ok"

    # ------------------------------------------------------ windows, commands

    async def _switch(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        task.action_token.check()
        attempt = (action.short(), 0 if action.do in {"open", "browse"} else snap.signature())
        if action.do == "window" and task.surface == SCREEN and not moves_windows(task.goals):
            return task.trouble(f'{action.short()} -> not done: the user wants a drawing there, not the window. Use "draw", with "screen" for another screen')
        if attempt in task.tried:
            return task.trouble(f'{action.short()} -> not repeated: it already worked. Go on from the screen, or write {{"do":"done"}}')
        if action.do == "browse":
            verdict = safety.check(action, safety.Context(snap, snap.window))
            if verdict.level == safety.BLOCK:
                return task.trouble(f"{action.short()} -> blocked for safety: {verdict.reason}")
            if verdict.level == safety.CONFIRM:
                answer = await self._confirm(task, verdict, None)
                if answer is None:
                    return Outcome.LOOK
                if not answer:
                    task.note(f"{action.short()} -> the user said no")
                    return Outcome.DENIED
            url = web.address(action.url)
            self.events.status("acting", f"Open {url}")
            with task.trace.span("act"):
                await self.worker.run(self.platform.open_url, url)
        elif action.do == "open":
            self.events.status("acting", f"Open {action.app}")
            with task.trace.span("act"):
                await self.worker.run(self.platform.open_app, action.app)
        elif action.do == "window":
            window = _pick_window(action.title, snap.windows) if action.title else snap.window
            if window is None:
                return task.trouble(f"{action.short()} -> no open window has that title")
            screen = self._screen(action, snap)
            to = [action.to.replace("_", " ")] * bool(action.to) + ([f"to {title(screen, snap.screens)}"] if screen else [])
            self.events.status("acting", f"{window.title}: {', '.join(to)}")
            with task.trace.span("act"):
                await self.worker.run(self.platform.arrange_window, window, action.to, screen)
        else:
            window = _pick_window(action.title, snap.windows)
            if window is None:
                return task.trouble(f"{action.short()} -> no open window has that title")
            self.events.status("acting", f"Switch to {window.title}")
            with task.trace.span("act"):
                await self.worker.run(self.platform.focus_window, window)
        task.trace.mark("first_action")
        task.tried.add(attempt)
        task.troubles = 0
        task.note(f"{action.short()} -> ok")
        # The model has to see the new window before it can do more there, but it may finish.
        task.moved = True
        return Outcome.NEXT

    async def _call(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        found = self.commands.find(action.tool)
        if found is None:
            return task.trouble(f"{action.short()} -> there is no command with that name")
        provider, spec = found
        verdict = safety.check(action, safety.Context(snap, snap.window, tool_is_safe=spec.trusted))
        if verdict.level == safety.CONFIRM:
            detail = replace(verdict, reason=f"{verdict.reason} with {quote(str(action.args or {}), 300)}")
            answer = await self._confirm(task, detail, None)
            if answer is None:
                return Outcome.LOOK
            if not answer:
                task.note(f"{action.short()} -> the user said no")
                return Outcome.DENIED
        self.events.status("acting", f"Run {spec.name}")
        with task.trace.span("act"):
            result = await provider.call(action.tool, action.args or {})
        task.trace.mark("first_action")
        task.troubles = 0
        task.note(f"{action.short()} -> data from the command: {quote(result, MAX_READ)}")
        return Outcome.LOOK

    # -------------------------------------------------------------- helpers

    async def _confirm(self, task: Task, verdict: safety.Verdict, window: Window | None) -> bool | None:
        where = f' (in "{window.title}")' if window and window.title not in verdict.reason else ""
        # A model that lost its place may ask to send twice. Say so, so the user can tell.
        again = "You already said yes to this once. Do it again: " if verdict.reason in task.approved else "OK to "
        answer = await self.ask("confirm", f"{again}{verdict.reason}{where}?")
        if answer is True:
            task.approved.add(verdict.reason)
        return answer if isinstance(answer, bool) else None

    def _spot(self, task: Task, action: Action, target: Element | None, window: Window | None) -> tuple[int, int] | None:
        """Where the drawn pointer goes: the place clicked by sight, or the middle of what can be seen of the element."""
        if action.do in {"click_at", "drag"}:
            return self._to_screen(task, action.x, action.y)
        if target is None or target.rect is None or target.rect.area == 0:
            return None
        seen = target.rect.shared(window.rect) if window and window.rect else None
        return (seen or target.rect).center  # an open menu can lie outside its window

    def _to_screen(self, task: Task, x: float | None, y: float | None) -> tuple[int, int] | None:
        rect, picture = task.picture_rect, task.picture
        if rect is None or picture is None or x is None or y is None:
            return None
        across, down = (picture.width, picture.height) if self.coordinates == "pixels" else (1000, 1000)
        px = rect.x + round(min(max(x / across, 0), 1) * (rect.w - 1))
        py = rect.y + round(min(max(y / down, 0), 1) * (rect.h - 1))
        return px, py


def _fingerprint(action: Action, target: Element | None) -> str:
    """The action with the element's identity in place of its number, which can change."""
    return f"{replace(action, id=None)}|{target.describe() if target else ''}"


def _caption(action: Action, target: Element | None) -> str:
    name = target.title if target else action.label
    if action.do in {"click", "click_at"}:
        return f"Press {name or 'here'}"
    if action.do in {"set", "type"}:
        return f"Type into {name}" if name else "Type"
    if action.do == "key":
        return f"Press {action.keys}"
    if action.do == "scroll":
        return f"Scroll {action.dir}"
    if action.do == "paint":
        return "Draw in the app"
    return action.do.capitalize()


def _same(before: safety.Context, after: safety.Context) -> bool:
    for old, new in ((before.target, after.target), (before.focused, after.focused)):
        if (old is None) != (new is None) or (old and new and not old.same_target(new)):
            return False
    return True


def _pick_window(title: str, windows: list[Window]) -> Window | None:
    wanted = normalise(title)
    for test in (
        lambda w: wanted == normalise(w.title),
        lambda w: wanted == normalise(w.app),
        lambda w: wanted and wanted in normalise(w.title),
    ):
        for window in windows:
            if test(window):
                return window
    return None
