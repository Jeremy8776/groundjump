"""Did a press do something, or did the screen only change by itself?

A reflex presses the same button again only after the last press showed. A clock, a countdown or a
progress figure changes without any press, so not every change is a sign. What counts:
- at once: elements came or went, or the pressed element itself moved, changed, went or turned grey;
- for any other text, the first time only after it has held still for HOLD_S. A seconds counter never
  does that, and the text of a page does. From then on that place is trusted for this reflex;
- never: a time of day or a timer, such as 12:01 or 0:45, also inside a longer text.

shortcut: a thing that appears and goes by itself, or a text that changes by itself less than once in
HOLD_S, still counts. When that causes a wrong press, learn those from a few looks before the first press.
"""

from __future__ import annotations

import re

from .elements import Element, Snapshot

HOLD_S = 1.1  # longer than a second, so that a text which counts seconds never holds still
_TIME = re.compile(r"\b\d{1,2}(?::\d{2}){1,2}(?:[.,]\d+)?\b")
_TITLE = -1  # the place of the window title

Key = tuple[object, ...]


def key(element: Element) -> Key:
    """Which element, where."""
    return element.role, element.name, element.rect


class Evidence:
    """What one reflex has learnt about the places on its screen. `hold_s` 0: every text counts at once."""

    def __init__(self, hold_s: float) -> None:
        self.hold_s = hold_s
        self.trusted: set[int] = set()

    def since(self, before: Snapshot, pressed: Key | None) -> Wait:
        return Wait(self, before, pressed)


class Wait:
    """The looks after one press."""

    def __init__(self, evidence: Evidence, before: Snapshot, pressed: Key | None) -> None:
        self.evidence, self.pressed = evidence, pressed
        self.before = _places(before)
        self.frame = _frame(before)
        self.held: dict[int, tuple[object, float]] = {}  # place -> what it says, and since when
        self.shown = False  # once seen, it stays so: a new target can look just like the old one

    def look(self, snap: Snapshot, now: float) -> float | None:
        """One more look. Afterwards `shown` says whether the press has shown. Returns the seconds after which
        another look can settle it although nothing more changes, or None."""
        if self.shown or _frame(snap) != self.frame or (self.pressed and not _has(snap, self.pressed)):
            self.shown = True
            return None
        left: list[float] = []
        for place, says in _places(snap).items():
            if place not in self.held or self.held[place][0] != says:
                self.held[place] = says, now
            if says == self.before[place]:
                continue
            still = now - self.held[place][1]
            if place in self.evidence.trusted or still >= self.evidence.hold_s:
                self.evidence.trusted.add(place)
                self.shown = True
            else:
                left.append(self.evidence.hold_s - still)
        return None if self.shown or not left else min(left)


def _frame(snap: Snapshot) -> tuple[object, ...]:
    """Which window, and which kinds of elements in which order. Only equal frames have the same places."""
    return snap.window.id if snap.window else None, tuple(e.role for e in snap.elements)


def _places(snap: Snapshot) -> dict[int, object]:
    says: dict[int, object] = {_TITLE: _timeless(snap.window.title) if snap.window else ""}
    for place, e in enumerate(snap.elements):
        name, value = _timeless(e.name), _timeless(e.value)
        rect = e.rect if (name, value) == (e.name, e.value) else None  # the box of a clock grows and shrinks with it
        says[place] = name, value, e.checked, e.selected, e.expanded, e.enabled, rect
    return says


def _timeless(text: str) -> str:
    return _TIME.sub("0:00", text)


def _has(snap: Snapshot, pressed: Key) -> bool:
    return any(e.enabled and key(e) == pressed for e in snap.elements)
