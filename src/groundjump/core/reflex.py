"""Reflexes: one action from the model, many presses carried out here with no model call per press.

`{"do":"repeat","name":"Next","until":"Finish"}` is for work where the screen changes after each press and
no thinking is needed: keep pressing Next, click each target as it appears, accept them all. Each round
reads the screen, finds the ONE clear match by name, checks it, presses it, and waits for a change.

Invariants, each round:
- a fresh snapshot is read, and the target is read again (refresh) right before safety.check;
- a near tie between names ends the loop, because a guess costs more than a model call;
- CONFIRM asks the user every time, as a single click does, and grants work the same; BLOCK ends it;
- another window in front ends it, and the stop token is checked;
- the same element in the same place is only pressed again after the last press visibly did something,
  unless the order asked for a count ("press plus five times"). A clock that ticks is not a sign of that,
  see evidence.py;
- a change only counts once the screen holds still and is not loading: "Loading" beside the old Next
  button is not the next page. A counted press that shows nothing waits COUNT_S before the next one.
Hard caps: MAX_PRESSES presses, and QUIET_S seconds without anything to press.
The loop ends with Outcome.LOOK (or DENIED) and one history line: presses, why it stopped, what is on screen.
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..platform.base import Platform, PlatformError
from . import safety
from .actions import Action
from .cancel import Cancelled, CancelToken
from .elements import Element, Snapshot, clip
from .evidence import HOLD_S, Evidence, Key, Wait, key
from .matching import ACCEPT, find, normalise, score, written
from .steps import counted
from .task import Outcome, Task

if TYPE_CHECKING:
    from .executor import Executor

MAX_PRESSES = 50
FIRST_S = 0.6  # for the first press: the model saw the button, or the line before opens its page
QUIET_S = 4.0  # without anything to press, or without any effect of the last press
POLL_S = 0.02  # between looks, when the platform cannot say that something changed
STILL_S = 0.03  # without a further change, the screen holds still
RESTLESS_S = 0.4  # a screen that never holds still, such as one with a clock or a video, is used as it is
COUNT_S = 0.25  # for a counted press to show, as the engine allows any other action
_LOADING = re.compile(r"\b(?:loading|please wait|one moment|processing|working on it)\b", re.I)


@dataclass
class _Press:
    key: Key
    at: float
    changed: bool = False  # the screen has shown since that the press did something


async def repeat(ex: Executor, task: Task, action: Action, snap: Snapshot) -> Outcome:
    if _just_clicked(task, action, snap):
        task.note(f"{action.short()} -> not started: you clicked that in this same reply. See first what it did. Is it still the one to press?")
        return Outcome.LOOK
    loop = _Loop(ex, task, action, snap)
    try:
        outcome = await loop.run()
    except Cancelled:
        if task.stop_token.cancelled:
            raise  # what is left stays as it is, for "continue"
        loop.why, outcome = "interrupted by the user", Outcome.LOOK
    except PlatformError as exc:
        loop.why, loop.failed, outcome = f"failed: {exc}", True, Outcome.LOOK
    return loop.report(outcome)


def _just_clicked(task: Task, action: Action, snap: Snapshot) -> bool:
    """Small models write "click X, then repeat X" when each click decides what comes next, and the repeat then
    presses the wrong thing. When X really is to be pressed again, this costs one turn. A count is taken at its word."""
    if task.clicked_last is None or task.clicked_last[0] != task.turns or (action.times and not action.until):
        return False
    element, _ = find(action.name, snap.elements)
    return element is not None and key(element) == key(task.clicked_last[1])


class _Loop:
    def __init__(self, ex: Executor, task: Task, action: Action, snap: Snapshot) -> None:
        self.ex, self.task, self.action, self.snap = ex, task, action, snap
        self.platform: Platform = ex.platform
        self.window = snap.window.id if snap.window else None
        self.counted = bool(action.times) and not action.until  # the user wants exactly this many
        self.cap = action.times or MAX_PRESSES
        self.presses, self.why, self.failed, self.reached = 0, "", False, False
        self.pressed: Element | None = None
        self.evidence = Evidence(0 if self.counted else HOLD_S)  # a counted press goes on without a sign anyway
        self.started = snap.signature()

    async def run(self) -> Outcome:
        action, task = self.action, self.task
        last: _Press | None = None
        quiet_since = time.monotonic()
        self.ex.events.status("acting", f"Press {action.name} again and again")
        if task.touched:  # what a line before this one did must not count as the effect of the first press
            await self._next_look(self.snap, quiet_since + COUNT_S, None)
        while True:
            task.action_token.check()
            snap = self.snap
            if self.presses >= self.cap:
                self.why, self.reached = f"that was {self.cap} presses", self.counted
                return Outcome.LOOK
            if self.window is not None and (snap.window is None or snap.window.id != self.window):
                self.why = "a different window is in front now"
                return Outcome.LOOK
            if action.until and _shows(action.until, snap):
                self.why, self.reached = f'"{clip(action.until, 60)}" is showing', True
                return Outcome.LOOK
            element, _ = find(action.name, snap.elements)
            if element is None and _tied(action.name, snap):
                self.why = f'more than one thing matches "{clip(action.name, 60)}"'
                return Outcome.LOOK
            stuck = bool(element and last and not self.counted and last.key == key(element) and not last.changed)
            if element is None or stuck:
                since = last.at if stuck and last else quiet_since
                patience = QUIET_S if last or _loading(snap) else FIRST_S
                if time.monotonic() - since > patience:
                    what = "pressing it did not bring anything new" if stuck else f'nothing called "{clip(action.name, 60)}" to press'
                    self.why = f"{what} for {patience:g} s"
                    return Outcome.LOOK
                await self._next_look(snap, since + patience, last)
                continue
            outcome = await self._press(element)
            if isinstance(outcome, Outcome):
                return outcome
            if not outcome:  # it changed while it was being read: wait for the screen to say how
                if time.monotonic() - quiet_since > QUIET_S:
                    self.why = f"{element.describe()} kept changing as it was read"
                    return Outcome.LOOK
                await self._next_look(snap, quiet_since + QUIET_S, last)
                continue
            last = _Press(key(element), time.monotonic())
            quiet_since = last.at
            if self.presses < self.cap:
                await self._next_look(snap, last.at + (COUNT_S if self.counted else QUIET_S), last)
            else:
                self.snap = await self.ex.worker.run(self.platform.snapshot)

    async def _next_look(self, before: Snapshot, deadline: float, last: _Press | None) -> None:
        wait = self.evidence.since(before, last.key if last else None)
        self.snap, changed = await self.ex.worker.run(_changed, self.platform, before, deadline, self.task.action_token, wait)
        if last and changed:
            last.changed = True

    async def _press(self, element: Element) -> Outcome | bool:
        """One press of a freshly read target. An outcome ends the loop. False: not pressed, look again."""
        ex, task, action = self.ex, self.task, self.action
        click = Action("click", id=element.id, how=action.how)
        context = await self.ex.worker.run(self._read, element)
        if context is None:
            return False
        verdict = safety.check(click, context)
        if verdict.level == safety.BLOCK:
            ex.events.emit("say", text=f"I did not do that: {verdict.reason}.")
            self.why, self.failed = f"blocked for safety: {verdict.reason}", True
            return Outcome.LOOK
        target = context.target
        assert target is not None
        if target.rect:
            ex.events.highlight(target.rect, f"Press {target.title}")
        if verdict.level == safety.CONFIRM and not ex.granted(task, verdict):
            answer = await ex._confirm(task, verdict, context.window)
            if answer is None:
                self.why = "the user said something else"
                return Outcome.LOOK
            if not answer:
                self.why = "the user said no"
                return Outcome.DENIED
            self.snap = await self.ex.worker.run(self.platform.snapshot)
            again = await self.ex.worker.run(self._read, element)
            if again is None or again.target is None or not verdict.same_question(safety.check(click, again)):
                self.why, self.failed = "the screen changed while waiting for a yes", True
                return Outcome.LOOK
            context, target = again, again.target
            ex.remember(task, verdict)
        elif ex.careful:
            await asyncio.sleep(ex.pause)
        with task.trace.span("act"):
            await self.ex.worker.run(self._click, target, task.action_token)
        if not self.presses:
            task.trace.mark("first_action")
        self.presses += 1
        if self.counted and task.left:  # a simple order that is stopped or put off now has only the rest to do
            task.left[:1] = counted(action, self.cap - self.presses)
        self.pressed = target
        if target.rect:
            ex.events.pointer(target.rect.center, action.how)
        return True

    def _read(self, element: Element) -> safety.Context | None:
        """Worker thread. The live target and window, or None when it is not the same thing any more."""
        window = self.platform.current_window()
        if window is None or (self.window is not None and window.id != self.window):
            raise PlatformError("a different window is in front now")
        target = self.platform.refresh(element)
        if target is None or not target.same_target(element) or not target.enabled:
            return None
        return safety.Context(self.snap, window, target, mode=self.ex.mode)

    def _click(self, target: Element, token: CancelToken) -> None:
        """Worker thread."""
        token.check()
        self.platform.watch()
        self.platform.click(target, self.action.how, token)

    def report(self, outcome: Outcome) -> Outcome:
        """The one history line, and whether the model has to look at what went wrong."""
        task, action = self.task, self.action
        what = self.pressed.describe() if self.pressed else f'"{clip(action.name, 60)}"'
        line = f"{action.short()} -> pressed {what} {self.presses} time{'s' * (self.presses != 1)}, then stopped: {self.why}. Now: {_summary(self.snap)}"
        if self.presses:
            task.tried.add((f"repeat|{action}", self.started))
        if outcome is Outcome.DENIED:
            task.note(line)
            return outcome
        wanted_more = (bool(action.until) or self.counted) and not self.reached
        if not self.presses or self.failed or wanted_more:
            return task.trouble(line, "stopped_early" if self.presses else "nothing_pressed")
        task.troubles = 0
        task.note(line)
        return Outcome.LOOK


def _changed(platform: Platform, before: Snapshot, deadline: float, token: CancelToken, wait: Wait) -> tuple[Snapshot, bool]:
    """Worker thread. The next snapshot that holds still and is not loading after something changed, or the last
    one at the deadline. And whether what changed shows that the press did something."""
    loading = _loading(before)
    previous, restless_until = None, 0.0
    while True:
        token.check()
        platform.watch()  # before the look, so nothing that happens after it is missed
        snap = platform.snapshot()
        now, look = time.monotonic(), _look(snap)
        left = deadline - now
        settles = wait.look(snap, now)
        if left <= 0:
            return snap, wait.shown and _loading(snap) <= loading  # still loading: let the model look
        waiting = not wait.shown or _loading(snap) > loading
        if not waiting:
            restless_until = restless_until or now + RESTLESS_S
            if look == previous or now >= restless_until:
                return snap, True
        previous = look
        sign = platform.changed(min(left, settles or left) if waiting else STILL_S, token)
        if sign is False and not waiting:
            return snap, True
        if sign is None:
            token.sleep(min(POLL_S, left))


def _loading(snap: Snapshot) -> int:
    """How many things on the screen say that it is still loading."""
    return sum(1 for e in snap.elements if e.role == "progress" or (not e.clickable and _LOADING.search(e.name)))


def _look(snap: Snapshot) -> int:
    """Everything that has to hold still before the next press, positions included."""
    return hash((snap.signature(), tuple(e.rect for e in snap.elements)))


def _shows(text: str, snap: Snapshot) -> bool:
    """Whether the words that end the loop are on the screen: as a name, or inside a text or value."""
    if (exact := written(text)) and exact[2] is not None:  # edit "Target" = "Finished"
        role, name, value = exact
        return any(e.role == role and e.name == name and e.value == value and not e.secret for e in snap.elements)
    wanted = normalise(exact[1] if exact else text)
    if not wanted:
        return False
    for e in snap.elements:
        if e.clickable and not e.enabled:
            continue  # a greyed out "Finish" is often there from the start
        for said in (normalise(e.name), "" if e.secret else normalise(e.value)):
            if score(wanted, said) >= ACCEPT or f" {wanted} " in f" {said} ":
                return True
    return False


def _tied(name: str, snap: Snapshot) -> bool:
    """More than one element answers to the name, which is why `find` gave none."""
    exact = written(name)
    wanted = normalise(exact[1] if exact else name)
    return sum(1 for e in snap.elements if e.enabled and e.clickable and score(wanted, normalise(e.name)) >= ACCEPT) > 1


def _summary(snap: Snapshot) -> str:
    """What is on the screen now, in short. The next turn shows all of it."""
    names = [e.describe() for e in snap.elements if e.clickable and e.enabled and e.title][:6]
    window = f'window "{clip(snap.window.title, 60)}"' if snap.window else "no window"
    return f"{window}, {len(snap.elements)} elements" + (f", such as {', '.join(names)}" if names else "")
