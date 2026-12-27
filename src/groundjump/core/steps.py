"""The steps of a simple order as words, so that what is left of one can be given again later, on another screen. Pure."""

from __future__ import annotations

from .actions import Action
from .elements import Snapshot, clip

_VERBS = {"left": "press", "double": "double click", "right": "right click"}
# These check for a stop before they act, so an interrupted one has not happened. Others may be half done.
WHOLE = frozenset({"click", "open", "browse", "focus_window", "window"})


def pieces(step: str, actions: list[Action], snap: Snapshot) -> list[str]:
    """One order for each action: "press 1, 2 and 3" is three. Several actions in one step are always clicks."""
    if len(actions) == 1:
        return [step]
    found = [(snap.by_id(action.id), action.how) for action in actions]
    return [f"{_VERBS[how]} {element.name}" if element else step for element, how in found]


def counted(action: Action, times: int) -> list[str]:
    """What is left of "press next three times"."""
    order = f"{_VERBS[action.how]} {action.name}"
    return [f"{order} {times} times" if times > 1 else order] if times else []


def failure(step: str, line: str, why: str) -> str:
    """For the user, when there is no model to look at it. `line` is the history line, which is written for a model."""
    reason = line.partition(" -> ")[2] or line.lstrip("- ")
    for start in ("not done: ", "failed: "):
        reason = reason.removeprefix(start)
    if why == "repeated":
        reason = "that was done already, and nothing has changed since"
    return f"I could not do \u201c{clip(step, 60)}\u201d: {clip(reason, 200)}"
