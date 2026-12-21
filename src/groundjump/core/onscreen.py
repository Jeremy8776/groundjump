"""Steps that only show something on the user's screen: labels, marks and drawings over the apps.

A part of the Executor (a mixin), split out by responsibility. None of these touch an app, so none
of them pass the safety check, but a drawing still goes only where the user wants it (surface.py).
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..platform.base import Platform, PlatformError
from . import aim, space
from .actions import Action
from .elements import Rect, Snapshot, quote
from .pointing import Convention
from .screens import Screen, find_screen, for_model, screen_at, title
from .shown import Shown
from .surface import APP, EITHER, SCREEN, answered, wish
from .task import Outcome, Task
from .worker import Worker

if TYPE_CHECKING:
    from .executor import Ask


class OnScreen:
    worker: Worker
    platform: Platform
    shown: Shown
    ask: Ask
    surface: str
    convention: Convention | None

    def _label(self, task: Task, action: Action, snap: Snapshot) -> None:
        element = snap.by_id(action.id)
        if element and element.rect:
            self.shown.note(element.rect, action.text)
        elif (point := aim.to_screen(task, action.x, action.y, self.convention)) is not None:
            self.shown.note(Rect(point[0] - 12, point[1] - 12, 24, 24), action.text)
        else:
            task.note(f"{action.short()} -> nothing to attach the label to")
            return
        task.note(f"{action.short()} -> shown")

    async def _draw(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        window, where = snap.window.rect if snap.window else None, ""
        if not self.shown.can_draw:
            return task.trouble(f"{action.short()} -> not possible: you cannot draw on this screen", "cannot_draw")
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
            rect = aim.marked(task, action, snap, window, self.convention)
            if rect is None or rect.area == 0:
                return task.trouble(f"{action.short()} -> nothing there to mark", "nothing_there")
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
        ), "wrong_surface")  # fmt: skip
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
