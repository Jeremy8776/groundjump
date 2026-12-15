"""Where on the desktop an action lands, when it points at a picture or at an element.

Every place a picture coordinate becomes a desktop point goes through `to_screen`, so a better way
of pointing (core/pointing.py, clicks by sight) can be plugged in here and nowhere else.
Invariant: a point is only made from the picture the model is looking at in this turn.
"""

from __future__ import annotations

from .actions import Action
from .elements import Element, Rect, Snapshot, Window
from .task import Task

# How the current model points at pictures: "norm1000" (0 to 1000 across) or "pixels".
NORM, PIXELS = "norm1000", "pixels"


def to_screen(task: Task, x: float | None, y: float | None, coordinates: str = NORM) -> tuple[int, int] | None:
    rect, picture = task.picture_rect, task.picture
    if rect is None or picture is None or x is None or y is None:
        return None
    across, down = (picture.width, picture.height) if coordinates == PIXELS else (1000, 1000)
    px = rect.x + round(min(max(x / across, 0), 1) * (rect.w - 1))
    py = rect.y + round(min(max(y / down, 0), 1) * (rect.h - 1))
    return px, py


def spot(task: Task, action: Action, target: Element | None, window: Window | None, coordinates: str) -> tuple[int, int] | None:
    """Where the drawn pointer goes: the place clicked by sight, or the middle of what can be seen of the element."""
    if action.do in {"click_at", "drag"}:
        return to_screen(task, action.x, action.y, coordinates)
    if target is None or target.rect is None or target.rect.area == 0:
        return None
    seen = target.rect.shared(window.rect) if window and window.rect else None
    return (seen or target.rect).center  # an open menu can lie outside its window


def marked(task: Task, action: Action, snap: Snapshot, window: Rect | None, coordinates: str) -> Rect | None:
    """The area an action names: its element, or the box from x, y to to_x, to_y in the picture."""
    element = snap.by_id(action.id)
    if element and element.rect:
        return (element.rect.shared(window) if window else None) or element.rect
    start = to_screen(task, action.x, action.y, coordinates)
    end = to_screen(task, action.to_x, action.to_y, coordinates)
    if start is None or end is None:
        return None
    left, top = min(start[0], end[0]), min(start[1], end[1])
    return Rect(left, top, abs(end[0] - start[0]) + 1, abs(end[1] - start[1]) + 1)
