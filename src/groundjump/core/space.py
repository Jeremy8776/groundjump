"""Finds a place for a drawing where it hides nothing the user is reading.

A place is free when no window is there, or when the window is blank there: one even colour, like the
empty part of a page. That is read from a small picture of the screen, which no model sees. It works
for every app, because it does not depend on what the app tells about its text.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from ..platform.base import Platform, PlatformError, Sight
from .arrange import PARTS, placed
from .drawing import PAPER
from .elements import Rect, Snapshot
from .screens import Screen, screen_at

CELL = 16  # pixels. A part of the screen this large is either free or not
EVEN = 10  # the most that brightness may differ within a blank cell, from 0 to 255
GOOD, LEAST = 440, 240  # pixels wide: what is worth staying on this screen for, and what is still a picture
MOST = 0.45  # of the screen's width, or more on a narrow one
FILL = 0.92  # how much of a place the user chose is used


def choose(platform: Platform, snap: Snapshot, at: str, screen: Screen | None) -> Rect | None:
    """Worker thread. Where the paper goes. `at` is one of drawing.SPOTS or "" for a free place, and
    `screen` the one the user named. None when nothing is known about the desktop."""
    window = snap.window.rect if snap.window and snap.window.rect and snap.window.rect.area else None
    screens = platform.screens()  # they may have changed since the snapshot
    if screen and screen not in screens:
        raise PlatformError("that screen has changed or is not connected any more")
    here = screen or screen_at(window, screens) or next((s for s in screens if s.main), None)
    if at == "window" and window:
        return window
    if here is None:
        return _fit(placed(window, "bottom_right")) if window else None
    if at in PARTS:
        return _fit(placed(here.work, at))
    if at == "middle":
        return _fit(here.work)

    small = _look(platform, here, window)
    if small and small.w >= GOOD:
        return small
    if screen:  # the user chose it, so it may cover what is there
        return small or _fit(here.work)
    others = sorted((s for s in screens if s != here), key=lambda s: abs(s.rect.center[0] - here.rect.center[0]))
    for other in others:
        if (found := _look(platform, other, None)) and found.w >= GOOD:
            return found
    if small:
        return small
    # nothing is free anywhere: rather over another screen than over what is being read
    return _fit(others[0].work) if others else _fit(placed(here.work, "bottom_right"))


def _look(platform: Platform, screen: Screen, window: Rect | None) -> Rect | None:
    sight = platform.sight(screen)
    if sight is None:
        return None
    most = round(min(screen.work.w * 0.9, max(screen.work.w, screen.work.h) * MOST))
    return free_place(sight, (window or sight.rect).center, most)


def free_place(sight: Sight, near: tuple[int, int], most: int) -> Rect | None:
    """The largest free place with the shape of the paper, and of those the nearest to `near`."""
    free = _blank(sight) | ~_covered(sight.rect, sight.windows)
    taken = np.zeros((free.shape[0] + 1, free.shape[1] + 1), np.int32)
    taken[1:, 1:] = np.cumsum(np.cumsum(~free, 0), 1)
    wide = min(most, sight.rect.w)
    while wide >= LEAST:
        # one cell more on every side, so that it does not touch anything
        across, down = -(-wide // CELL) + 2, -(-wide * PAPER[1] // (PAPER[0] * CELL)) + 2
        if across <= free.shape[1] and down <= free.shape[0]:
            inside = taken[down:, across:] - taken[:-down, across:] - taken[down:, :-across] + taken[:-down, :-across]
            rows, columns = np.nonzero(inside == 0)
            if len(rows):
                x = sight.rect.x + (columns + 1) * CELL
                y = sight.rect.y + (rows + 1) * CELL
                high = round(wide * PAPER[1] / PAPER[0])
                best = int(np.argmin(np.hypot(x + wide / 2 - near[0], y + high / 2 - near[1])))
                return Rect(int(x[best]), int(y[best]), wide, high)
        wide = round(wide * 0.92)
    return None


def _blank(sight: Sight) -> np.ndarray:
    grey = np.asarray(sight.image.convert("L"))
    rows, columns = grey.shape[0] // CELL, grey.shape[1] // CELL
    cells = grey[: rows * CELL, : columns * CELL].reshape(rows, CELL, columns, CELL)
    return cells.max((1, 3)).astype(int) - cells.min((1, 3)) <= EVEN


def _covered(area: Rect, windows: Sequence[Rect]) -> np.ndarray:
    grid = np.zeros((area.h // CELL, area.w // CELL), bool)
    for window in windows:
        if part := window.shared(area):
            x, y = part.x - area.x, part.y - area.y
            grid[y // CELL : -(-(y + part.h) // CELL), x // CELL : -(-(x + part.w) // CELL)] = True
    return grid


def _fit(place: Rect) -> Rect:
    """The paper, as large as fits in the middle of `place`."""
    unit = min(place.w * FILL / PAPER[0], place.h * FILL / PAPER[1])
    wide, high = round(PAPER[0] * unit), round(PAPER[1] * unit)
    return Rect(place.x + (place.w - wide) // 2, place.y + (place.h - high) // 2, wide, high)
