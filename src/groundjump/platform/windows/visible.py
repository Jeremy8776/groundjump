"""Read what a window shows without going through all that has scrolled out of view.

One FindAll over a whole window is quickest for an ordinary one, but Windows then looks at every element, also
the thousands far above and below. Measured on 17/12/2026 on a local chat page in Edge with 1500 messages of 20
lines: FindAll took 5 to 6 seconds for 58 visible elements, and with the time limit on each call it came back empty.

This goes down level by level instead. It has to be the raw tree: in the control view all plain containers are
missing, so that each of the 121,501 elements of that page is a direct child of the document, and nothing can be
left out.

A container can be off screen while something in it shows: a carousel moves its track aside, and on a scrolled
page the content often runs out of a wrapper that is one screen high. So those are looked into as well, after all
that is visible, for at most EXTRA seconds. Only in a long list are the rows off screen left out unseen.
shortcut: what shows inside such a row, or is not reached in that time, is missed. A picture of the window still
has it. If that turns up in a real app, find it by asking what is at points on the screen.

Invariants:
- The result is in reading order.
- It ends after SECONDS and EXTRA plus at most one call. When something visible was not reached, it says so.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")
SECONDS, EXTRA = 3.0, 0.5
LONG = 40  # more children than this is a list


def walk(
    root: T, children: Callable[[T], list[T]], shows: Callable[[T], bool], wanted: Callable[[T], bool], most: int,
    errors: tuple[type[BaseException], ...], clock: Callable[[], float] = time.monotonic,
) -> tuple[list[T], bool]:  # fmt: skip
    """The wanted elements below `root` that show, and whether all were seen. Raises when `root` itself cannot
    be read. A part that went away in the meantime is left out."""
    found: list[tuple[tuple[int, ...], T]] = []
    hidden: deque[tuple[tuple[int, ...], T]] = deque()
    waiting: list[tuple[tuple[int, ...], T]] = []

    def open_up(place: tuple[int, ...], element: T) -> None:
        inside = children(element)
        for number in range(len(inside) - 1, -1, -1):
            child = (*place, number), inside[number]
            if shows(child[1]):
                waiting.append(child)
            elif len(inside) <= LONG:
                hidden.append(child)

    def go(until: float) -> bool:
        """Whether it got through everything that waits."""
        whole = True
        while waiting:
            if len(found) >= most or clock() > until:
                return False
            place, element = waiting.pop()
            try:
                if wanted(element):
                    found.append((place, element))
                open_up(place, element)
            except errors:
                whole = False
        return whole

    open_up((), root)
    whole = go(clock() + SECONDS)
    until = clock() + EXTRA
    while whole and hidden and len(found) < most and clock() < until:
        try:
            open_up(*hidden.popleft())
        except errors:
            continue
        whole = go(until)
    return [element for _, element in sorted(found, key=lambda pair: pair[0])], whole


def as_list(found: Any) -> list[Any]:
    return [found.GetElement(i) for i in range(found.Length)]
