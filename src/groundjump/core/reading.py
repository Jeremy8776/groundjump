"""What the history says about the effect of a reply: what changed, what a `read` after a click gave, and
whether a press is one that the model only forgot about.

A list of presses that each say "ok" does not tell a small model where it is: it goes by the history more than
by the list, and then presses the buttons one after the other. So each turn starts with what the last one changed.

Models like to write "click, then read" in one go. Read at once, the value is the old one, because the app
answers a click a moment later, and a wrong value in the history misleads the next turn more than none. So
the read is answered from the screen that the next turn is shown. That screen can still turn out to be too
early, and then the turn starts again on a newer one: `report` replaces what it wrote for the older one.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .elements import Element, Snapshot, clip, quote
from .evidence import timeless

if TYPE_CHECKING:
    from .actions import Action
    from .task import Task

MAX_READ = 4000
MAX_CHANGES = 4


@dataclass
class Reading:
    action: Action
    element: Element
    turn: int  # in which it was asked for. The next one gets the answer


@dataclass(frozen=True)
class Approved:
    """The last thing done, when the user had to say yes to it."""

    what: str
    turn: int
    frame: tuple[str, ...]  # which kinds of elements were there


def later(task: Task, action: Action, snap: Snapshot) -> bool:
    """Whether this read has to wait for the next turn. A password never gets here: the safety check refuses it."""
    element = snap.by_id(action.id)
    if not task.touched or element is None or element.password:
        return False
    task.reading = Reading(action, element, task.turns)
    return True


def report(task: Task, snap: Snapshot) -> None:
    """Before a request: what the turn before did to the screen that this request shows."""
    for line in task.reported:  # from a request for this turn that was dropped, because the screen changed again
        if line in task.history:
            task.history.remove(line)
    known = len(task.history)
    _answer(task, snap)
    if task.before and (news := changes(task.before, snap)):
        more = f", and {len(news) - MAX_CHANGES} more" if len(news) > MAX_CHANGES else ""
        task.note("after that the screen showed: " + ", ".join(news[:MAX_CHANGES]) + more)
    if task.shown and (news := happened(task.shown, snap) + ([] if task.before else changes(task.shown, snap))):
        more = f", and {len(news) - MAX_CHANGES} more" if len(news) > MAX_CHANGES else ""
        task.note("the screen changed since you were last shown it: " + ", ".join(news[:MAX_CHANGES]) + more)
    task.reported = task.history[known:]


def matters(before: Snapshot, now: Snapshot) -> bool:
    """Whether an answer about the screen `before` may be wrong now: another window is in front, or there are other
    things to press and to fill in. Not when only a text, a value or a clock is different."""
    if now.window is None:
        return False  # between two windows, for a moment
    return _another_window(before, now) or _usable(before) != _usable(now)


def happened(before: Snapshot, now: Snapshot) -> list[str]:
    """What came and went, in words. A new window is all new, so then only its title."""
    if _another_window(before, now):
        return [f"the window in front is {quote(now.window.title, 80)}" if now.window else "there is no window in front"]
    if frame(before) == frame(now):
        return []  # the same things are there, and `changes` says what is different about them
    old, new = (Counter((e.role, timeless(e.title)) for e in snap.elements if e.title) for snap in (before, now))
    told = [f"{role} {quote(title, 60)} appeared" for role, title in new - old]
    return told + [f"{role} {quote(title, 60)} went away" for role, title in old - new]


def _another_window(before: Snapshot, now: Snapshot) -> bool:
    return (before.window and before.window.id) != (now.window and now.window.id)


def _usable(snap: Snapshot) -> Counter[tuple[str, str]]:
    return Counter((e.role, timeless(e.title)) for e in snap.elements if e.enabled and (e.clickable or "set" in e.actions))


def changes(before: Snapshot, now: Snapshot) -> list[str]:
    """The texts that are different now. Only on the same page, since a new one is all new, and without the fields
    that can be filled in, since the model wrote those itself, and without clocks."""
    if frame(before) != frame(now) or (before.window and before.window.id) != (now.window and now.window.id):
        return []
    found = []
    for old, new in zip(before.elements, now.elements, strict=True):
        if "set" in new.actions or new.password or old.password:
            continue
        if timeless(old.name) != timeless(new.name):
            found.append(f"{old.describe()} became {quote(new.title, 80)}")
        elif timeless(old.value) != timeless(new.value):
            found.append(f"{new.describe()} = {quote(new.value, 80)} (before: {quote(clip(old.value, 40), 40)})")
    return found


def _answer(task: Task, snap: Snapshot) -> None:
    reading = task.reading
    if reading is None or reading.turn != task.turns - 1:
        return
    same = [e for e in snap.elements if e.same_target(reading.element)]
    if len(same) > 1:
        same = [e for e in same if e.rect == reading.element.rect]
    found = f"data from the screen: {quote(same[0].value or same[0].name, MAX_READ)}" if len(same) == 1 else "it is not there any more"
    task.note(f"{reading.action.short()} on {reading.element.describe()} -> {found}")


def frame(snap: Snapshot) -> tuple[str, ...]:
    return tuple(e.role for e in snap.elements)


def forgotten(task: Task, what: str, snap: Snapshot) -> bool:
    """Whether the model is about to do once more what the user has just said yes to, such as sending, with
    nothing done in between and no new order. It often only missed that it worked, because the window does not
    show it. Told once: when it writes it again it means it, and the user is asked again."""
    last = task.just_approved
    if last is None or last.what != what or last.turn == task.turns or last.frame != frame(snap):
        return False  # in one reply it is meant. And a row that has gone makes the next "Delete" another one
    task.just_approved = None
    return True
