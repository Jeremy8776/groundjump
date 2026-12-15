"""A `read` written in the same reply as a click, and a press that only looks like a forgotten one.

Models like to write "click, then read" in one go. Read at once, the value is the old one, because the app
answers a click a moment later, and a wrong value in the history misleads the next turn more than none. So
the read is answered from the screen that the next turn is shown. That screen can still turn out to be too
early, and then the turn starts again on a newer one: `answer` replaces what it wrote for the older one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .elements import Element, Snapshot, quote

if TYPE_CHECKING:
    from .actions import Action
    from .task import Task

MAX_READ = 4000


@dataclass
class Reading:
    action: Action
    element: Element
    turn: int  # in which it was asked for. The next one gets the answer
    said: str = ""  # the line in the history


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


def answer(task: Task, snap: Snapshot) -> None:
    """Before a request: what the read of the turn before gives on the screen that this request shows."""
    reading = task.reading
    if reading is None or reading.turn != task.turns - 1:
        return
    if reading.said in task.history:
        task.history.remove(reading.said)
    same = [e for e in snap.elements if e.same_target(reading.element)]
    if len(same) > 1:
        same = [e for e in same if e.rect == reading.element.rect]
    found = f"data from the screen: {quote(same[0].value or same[0].name, MAX_READ)}" if len(same) == 1 else "it is not there any more"
    task.note(f"{reading.action.short()} on {reading.element.describe()} -> {found}")
    reading.said = task.history[-1]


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
