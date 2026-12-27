"""What was ordered before: going on with an order that did not get done, and doing the last one again.
A part of the Engine (a mixin), split out by responsibility.

- "Continue" goes on with the newest order that was stopped or failed, also when it was a simple one.
- "Try again" and "again" are about the last order only: they go on with it when it did not get done, else they give it
  once more, from the start.

Invariant: both are only the user's old words, given anew. Every step passes the safety check again, and no yes from
before counts, except those that last until Groundjump ends.
"""

from __future__ import annotations

from collections import deque

from ..platform.base import PlatformError
from . import fastpath, making
from .elements import clip
from .events import Events
from .task import Outcome, Task
from .thinking import as_listed


class Resuming:
    _earlier: deque[str]  # the last orders that the model worked on, and how each ended
    _unfinished: tuple[Task, str] | None  # the last order that did not get done, and its line in `_earlier`
    _last: Task | None
    events: Events

    def _remember(self, task: Task, state: str, text: str) -> None:
        """This task has ended."""
        task.ended = "" if state == "stopped" else text
        if task.orders or task.inbox:
            self._last = task
        if task.goals:
            told = ", then ".join(as_listed(goal) for goal in task.goals)
            self._earlier.append(f"{told} ({state}: {clip(text, 300)})")
            self._unfinished = (task, self._earlier[-1]) if state != "done" else None
        elif state != "done" and (task.left or task.inbox or task.due):
            self._unfinished = task, ""

    def _failed(self, task: Task, words: str) -> Outcome:
        """A simple order did not work, and there is no model to look at it. That ends the task, unless the user has given
        other orders as well: those are not to blame."""
        if not (task.inbox or task.due):
            raise PlatformError(words)
        self.events.emit("say", text=words)
        task.left = []
        return Outcome.NEXT

    def _takes_up(self, text: str) -> bool:
        """Whether `text` asks for an older order, and there is one. Any thread may ask."""
        if self._unfinished and fastpath.is_resume(text):
            return True
        return self._last is not None and (fastpath.is_again(text) or fastpath.is_retry(text))

    def _take_up(self, task: Task, text: str) -> bool:
        """Fill the new `task` from an older one, if that is what `text` asks for."""
        anew, last = fastpath.is_again(text) or fastpath.is_retry(text), self._last
        if self._unfinished and (last is self._unfinished[0] if anew else fastpath.is_resume(text)):
            self._resume(task, *self._unfinished, text)
            return True
        if last and anew:
            task.inbox.extend(last.goals or last.orders[-1:])
            return True
        return False

    def _resume(self, task: Task, old: Task, line: str, text: str) -> None:
        """The same orders again, and the model is told what ran before. Permissions are asked for anew."""
        self._unfinished = None
        if line in self._earlier:
            self._earlier.remove(line)  # which lists what must not be done again
        task.goals, task.surface, task.approved = list(old.goals), old.surface, set(old.approved)
        task.said, task.orders = list(old.said), list(old.orders)
        task.watched = dict(old.watched)
        making.resumed(task, old)
        how = f"it failed: {clip(old.ended, 300)}" if old.ended else "it was stopped, perhaps in the middle of a step"
        task.history = [*old.history, f"- then {how}. Now the user says: {clip(text, 60)}. "
                        "Look at the screen, skip what is already done and go on from there"]  # fmt: skip
        if old.left and fastpath.is_dictation(old.left[0]):  # half of the text may be there, and only a look can tell
            task.goals += old.orders[-1:]
        elif old.left:
            task.due.append((old.orders[-1], old.left))
        task.due.extend(old.due)
        task.inbox.extend(old.inbox)
