"""Moving the mouse by hand stops the running task. Only with `mouse_stops = true`: normally the user
and Groundjump work side by side, each with a pointer of their own.

There is no mouse hook, because a hook would put Python in the path of every mouse move. Instead
the place of the pointer is read often while a task runs. A change counts as the user's when
Groundjump itself moved nothing (`own` is a counter of its own moves).

A knock against the desk is short, and a program that puts the pointer somewhere does it in one
jump. A hand keeps moving, so it takes both distance and time to count.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable

Pointer = tuple[int, int, int]  # x, y, and how often Groundjump itself has moved it

DISTANCE = 80  # pixels along the path, so shaking counts too
MOST_PER_STEP = 40  # one big jump is not a hand
STEPS, SPAN = 5, 0.12
WINDOW = 0.6
STILL, ARM_AFTER = 0.3, 1.0  # the hand may still be moving from giving the order


class Takeover:
    def __init__(self) -> None:
        self._last: Pointer | None = None
        self._moves: deque[tuple[float, float]] = deque()
        self._since = self._still_since = 0.0
        self._working = self._armed = False

    def feed(self, now: float, at: Pointer | None, working: bool) -> bool:
        """One look at the pointer. True once, when the user has taken over."""
        if not working:
            self._working = False
            return False
        if not self._working:
            self._working, self._armed, self._last = True, False, at
            self._since = self._still_since = now
            self._moves.clear()
            return False
        last, self._last = self._last, at
        step = 0.0
        if at and last and at[2] == last[2]:
            step = math.dist(at[:2], last[:2])
        if step:
            self._still_since = now
        if not self._armed:
            self._armed = now - self._still_since >= STILL or now - self._since >= ARM_AFTER
            return False
        if step:
            self._moves.append((now, min(step, MOST_PER_STEP)))
        while self._moves and now - self._moves[0][0] > WINDOW:
            self._moves.popleft()
        if len(self._moves) < STEPS or self._moves[-1][0] - self._moves[0][0] < SPAN:
            return False
        if sum(step for _, step in self._moves) < DISTANCE:
            return False
        self._armed = False
        self._since = now
        self._moves.clear()
        return True


class MouseWatch:
    """Reads the pointer on its own thread, often while a task is working and rarely otherwise."""

    def __init__(
        self, pointer: Callable[[], Pointer | None], working: Callable[[], bool], on_taken: Callable[[], None]
    ) -> None:
        self._pointer, self._working, self._on_taken = pointer, working, on_taken
        self._end = threading.Event()
        self._thread = threading.Thread(target=self._run, name="mouse-watch", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._end.set()
        self._thread.join(2)

    def _run(self) -> None:
        takeover, working = Takeover(), False
        while not self._end.wait(0.01 if working else 0.04):
            working = self._working()
            if takeover.feed(time.monotonic(), self._pointer() if working else None, working):
                self._on_taken()
