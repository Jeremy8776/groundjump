"""What an action would land on: the live element, window and focus, or the reason that it cannot run.

A part of the Executor (a mixin), split out by responsibility. The model chose from a screen that is some time old, so
everything is read again here, on the worker thread, just before the safety check.

Many forms draw themselves again after each change, and then the next field that the model named is a new element, or it
stands elsewhere. When a step of this same reply came before, one new look at the window can find it, see `redrawn`.

Invariants:
- A target that may not be the one the model meant is refused, and the model looks again.
- The safety check gets a window that was read after the last thing done in it, whenever its answer depends on that.
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, replace

from ..platform.base import Platform, Shot
from . import aim, safety
from .actions import Action
from .drawing import within
from .elements import Element, Rect, Snapshot, Window, anchors, apart, twins
from .evidence import timeless
from .looking import moved_on
from .matching import ACCEPT, normalise, score
from .pointing import Convention
from .task import Task

KEYBOARD = frozenset({"type", "key"})
_NUDGE = 3  # pixels a neighbour may shift against the target, from rounding in a layout
_OLD_S = 1.0  # a look at the window from before the model began to think


@dataclass(frozen=True)
class Refusal:
    """Why an action cannot run: `why` in one fixed word for the log, `text` for the model."""

    why: str
    text: str

    def __str__(self) -> str:
        return self.text


@dataclass(frozen=True)
class Found:
    """What `action` lands on. Its number is the one in `seen`, which is a newer look when the form was drawn again."""

    context: safety.Context
    action: Action
    seen: Snapshot


class Targets:
    platform: Platform
    mode: str
    convention: Convention | None
    _before: Shot | None

    def _look_up(self, task: Task, action: Action, snap: Snapshot, answered: bool = False) -> Found | Refusal:
        """Worker thread. What the action lands on, or the reason that it cannot run. `answered`: the user has just said
        yes to it, which can take any time, so the window is read again."""
        window = self.platform.current_window()
        if window is None:
            return Refusal("no_window", "there is no window to act on")
        if snap.window and window.id != snap.window.id:
            return Refusal("other_window", "a different window is in front now")
        target: Element | None = None
        now: Snapshot | None = None
        if action.id is not None:
            known = snap.by_id(action.id)
            if known is None:
                return Refusal("no_element", f"there is no element {action.id} on this screen")
            live = self._live(known, snap)
            if isinstance(live, Refusal):
                if not task.fresh or answered:  # nothing was done in this reply, so it changed for another reason
                    return live
                now = self.platform.snapshot()
                if (again := redrawn(known, snap, now)) is None:
                    return live
                live, snap, action = again, now, replace(action, id=again.id)
            target = live
            if action.do in {"click", "set"} and not target.enabled:
                return Refusal("disabled", f"element {known.id} is {target.describe()}, and it is disabled")
            if action.do == "set" and "set" not in target.actions:
                if target.role == "edit":
                    return Refusal("read_only", f"{target.describe()} is read-only: the app fills it in. Press what makes it change")
                return Refusal("not_a_field", f"element {known.id} is {target.describe()}, not something I can set. Check the id")
        elif action.do in {"click_at", "drag", "paint"}:
            point = aim.to_screen(task, action.x, action.y, self.convention)
            if action.do == "paint" and (canvas := aim.marked(task, action, snap, window.rect, self.convention)):
                point = canvas.center
            if point is None:
                return Refusal("no_picture", "you had no picture to point at, or it was an old one")
            if task.shot is None or window.rect != task.shot.rect:
                return Refusal("window_moved", "the window moved since the picture was taken")
            if action.do != "paint" and task.shot and task.painted == task.painted_seen:
                self._before = self.platform.capture()
                if moved_on(task.shot, self._before, point):
                    return Refusal("looks_different", "that place looks different now from your picture")
            target = self.platform.element_at(*point)
            if action.do == "click_at" and not action.label and not safety.readable(target):
                # then the model's own words are all that the safety check has to go on
                return Refusal("no_label", 'nobody can tell what is there. Write it again, and say in "label" what it is')
            if action.do == "click_at" and target and _other_name(action.label, target):
                # A slip of the eye costs a turn, not a wrong click. Meant after all, it only takes the right name
                return Refusal(
                    "other_name", f"you pointed at {target.describe()}, which is not what you named. Point at another place, or name it as it is"
                )
        if action.do == "paint" and (button := self._button_in_the_way(task, action, snap, target, window)):
            return Refusal("button_in_the_way", f"a line would start on {button.describe()}, which is not part of the canvas")
        focused = self.platform.focused() if action.do in KEYBOARD else None
        old = task.touched or time.monotonic() - snap.taken_at > _OLD_S
        if now is None and (answered or (old and safety.looks_around(action, window, target, focused))):
            now = self.platform.snapshot()
            if now.window is None or now.window.id != window.id:
                return Refusal("other_window", "a different window is in front now")
        context = safety.Context(now or snap, window, target, focused, said="\n".join(task.said), mode=self.mode)
        return Found(context, action, snap)

    def _live(self, known: Element, snap: Snapshot) -> Element | Refusal:
        """Worker thread. The element that the model was shown, as it is now."""
        target = self.platform.refresh(known)
        if target is None or not target.same_target(known):
            return Refusal("gone", "that element is gone or has changed")
        if twins(known, snap.elements) and not self._same_place(known, target, snap):
            return Refusal("list_changed", f"the list around {target.describe()} changed, so it may not be the one you meant any more")
        return target

    def _same_place(self, known: Element, live: Element, snap: Snapshot) -> bool:
        """Worker thread. A target with twins still has the same neighbours, in the same places around it."""
        for anchor in anchors(known, snap.elements):
            now = self.platform.refresh(anchor)
            if now is None or not now.same_target(anchor):
                return False
            if known.rect and live.rect and anchor.rect and now.rect:
                before = (known.rect.x - anchor.rect.x, known.rect.y - anchor.rect.y)
                after = (live.rect.x - now.rect.x, live.rect.y - now.rect.y)
                if max(abs(before[0] - after[0]), abs(before[1] - after[1])) > _NUDGE:
                    return False
        return True

    def _canvas(self, task: Task, action: Action, snap: Snapshot, target: Element | None, window: Window | None) -> Rect | None:
        canvas = target.rect if target and action.id is not None else aim.marked(task, action, snap, None, self.convention)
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


def redrawn(known: Element, before: Snapshot, now: Snapshot) -> Element | None:
    """The same element after the app has drawn its window again, or None with any doubt. It has to be the same page, with
    everything on it that could be used before, and as many elements that look like this one. Among those it is the one with
    the same number, next to the same text."""
    if not known.title or not _same_page(before, now):
        return None
    old, new = ([e for e in snap.elements if e.same_target(known) and e.title == known.title] for snap in (before, now))
    if len(old) != len(new) or known not in old:
        return None
    found = new[old.index(known)]
    if len(old) == 1:
        return found
    if before.truncated or now.truncated or not (beside := anchors(known, before.elements)):
        return None
    texts = [e for e in now.elements if e.same_target(beside[0])]
    if len(texts) != 1 or _nearest(old, beside[0]) is not known or _nearest(new, texts[0]) is not found:
        return None
    return found


def _same_page(before: Snapshot, now: Snapshot) -> bool:
    if before.window is None or now.window is None or before.window.id != now.window.id:
        return False
    return timeless(before.window.title) == timeless(now.window.title) and not _controls(before) - _controls(now)


def _controls(snap: Snapshot) -> Counter[tuple[str, str]]:
    return Counter((e.role, timeless(e.title)) for e in snap.elements if e.clickable or "set" in e.actions)


def _nearest(elements: list[Element], to: Element) -> Element | None:
    """The one that is nearer to it than all others."""
    first, second = sorted(elements, key=lambda e: apart(e, to))[:2]
    return first if apart(first, to) < apart(second, to) else None


def _other_name(label: str, target: Element) -> bool:
    """The name of what is under the pointer, when it is clearly not what the model says it is clicking."""
    name, said = set(normalise(target.title).split()), set(normalise(label).split())
    if not name or not said or name <= said or said <= name or score(normalise(label), normalise(target.title)) >= ACCEPT:
        return False
    return True


def same(before: safety.Context, after: safety.Context) -> bool:
    for old, new in ((before.target, after.target), (before.focused, after.focused)):
        if (old is None) != (new is None) or (old and new and not old.same_target(new)):
            return False
    return True
