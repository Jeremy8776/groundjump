"""Steps that leave the window in front: open an app or a web page, switch or move a window, run a command.

A part of the Executor (a mixin), split out by responsibility. After any of these the old element ids
no longer mean anything, so `task.moved` is set and the rest of the reply waits for a new look.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..commands.base import CommandRegistry
from ..commands.question import describe, visible
from ..platform.base import Platform
from . import safety, web
from .actions import Action
from .arrange import find_window
from .elements import Snapshot, Window, clip, quote
from .events import Events
from .reading import MAX_READ
from .screens import Screen, title
from .surface import SCREEN, moves_windows
from .task import Outcome, Task
from .worker import Worker

if TYPE_CHECKING:
    from collections.abc import Awaitable

OPENS = frozenset({"open", "browse"})


class Switching:
    worker: Worker
    platform: Platform
    events: Events
    commands: CommandRegistry
    mode: str

    if TYPE_CHECKING:  # given by the Executor and by OnScreen

        def _confirm(self, task: Task, verdict: safety.Verdict, window: Window | None, first: str = "") -> Awaitable[bool | None]: ...
        def _screen(self, action: Action, snap: Snapshot) -> Screen | None: ...

    async def _switch(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        task.action_token.check()
        opening = (action.do, action.app or action.url) if action.do in OPENS else None
        attempt = (action.short(), snap.signature())
        if action.do == "window" and task.surface == SCREEN and not moves_windows(task.goals):
            return task.trouble(f'{action.short()} -> not done: the user wants a drawing there, not the window. Use "draw", with "screen" for another screen', "wrong_surface")
        # going back to a page is fine, but not opening one that has just been opened
        if opening == task.opened if opening else attempt in task.tried:
            return task.trouble(f'{action.short()} -> not repeated: it already worked. Go on from the screen, or write {{"do":"done"}}', "repeated")
        if action.do == "browse":
            verdict = safety.check(action, safety.Context(snap, snap.window, said="\n".join(task.said), mode=self.mode))
            if verdict.level == safety.BLOCK:
                return task.trouble(f"{action.short()} -> blocked for safety: {verdict.reason}", "blocked")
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
            window = find_window(action.title, snap.windows) if action.title else snap.window
            if window is None:
                return task.trouble(f"{action.short()} -> {_which(snap.windows)}", "no_such_window")
            screen = self._screen(action, snap)
            to = [action.to.replace("_", " ")] * bool(action.to) + ([f"to {title(screen, snap.screens)}"] if screen else [])
            self.events.status("acting", f"{window.title}: {', '.join(to)}")
            with task.trace.span("act"):
                await self.worker.run(self.platform.arrange_window, window, action.to, screen)
        else:
            window = find_window(action.title, snap.windows, front=snap.window)
            if window is None:
                return task.trouble(f"{action.short()} -> {_which(snap.windows)}", "no_such_window")
            self.events.status("acting", f"Switch to {window.title}")
            with task.trace.span("act"):
                await self.worker.run(self.platform.focus_window, window)
        task.trace.mark("first_action")
        task.tried.add(attempt)
        if opening:
            task.opened = opening
        if not task.left:  # the model went to another window itself, so a wait from now on is about that one
            task.watched.clear()
        task.troubles = 0
        task.note(f"{action.short()} -> ok")
        # The model has to see the new window before it can do more there, but it may finish.
        task.moved = True
        return Outcome.NEXT

    async def _call(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        found = self.commands.find(action.tool)
        if found is None:
            return task.trouble(f"{action.short()} -> there is no command with that name", "no_such_command")
        provider, spec = found
        verdict = safety.check(action, safety.Context(snap, snap.window, tool_is_safe=spec.trusted and not spec.changed, mode=self.mode))
        if verdict.level == safety.CONFIRM:
            changed = f"{visible(spec.name)} HAS CHANGED since you last used it and now says: {visible(spec.changed)}. " if spec.changed else ""
            short, whole = (f"{verdict.reason} with {args}" for args in describe(action.args or {}))
            asked = replace(verdict, reason=short, detail=whole if whole != short else "")
            answer = await self._confirm(task, asked, None, first=changed)
            if answer is None:
                return Outcome.LOOK
            if not answer:
                task.note(f"{action.short()} -> the user said no")
                return Outcome.DENIED
            if spec.changed:
                provider.accept(action.tool)
        self.events.status("acting", f"Run {spec.name}")
        with task.trace.span("act"):
            result = await provider.call(action.tool, action.args or {})
        task.trace.mark("first_action")
        task.troubles = 0
        task.note(f"{action.short()} -> data from the command: {quote(result, MAX_READ)}")
        return Outcome.LOOK


def _which(windows: list[Window]) -> str:
    """For a name that fits no window, or several. The titles come from the apps, so they are quoted as data."""
    titles = ", ".join(quote(w.title, 60) for w in windows if w.title)
    if not titles:
        return "no other window is open"
    return f"no window, or more than one, fits that title. Use one of these as it is written. Data from the screen: {clip(titles, 800)}"
