"""Where on the desktop an action lands, when it points at a picture or at an element.

Every place a picture coordinate becomes a desktop point goes through `to_screen`.
Invariant: a point is only made from the picture the model is looking at in this turn, and only for a
model that is known to point in some `Convention`. None means that it cannot point, see core/eyes.py.
"""

from __future__ import annotations

from . import pointing
from .actions import Action
from .elements import Element, Rect, Snapshot, Window
from .pointing import Convention
from .task import Task

MIN_PART = 64  # desktop pixels. Less than this around a thing does not say what it is


def to_screen(task: Task, x: float | None, y: float | None, convention: Convention | None) -> tuple[int, int] | None:
    rect, picture = task.picture_rect, task.picture
    if rect is None or picture is None or x is None or y is None or convention is None:
        return None
    return pointing.to_desktop(x, y, (picture.width, picture.height), rect, convention)


def spot(task: Task, action: Action, target: Element | None, window: Window | None, convention: Convention | None) -> tuple[int, int] | None:
    """Where the drawn pointer goes: the place clicked by sight, or the middle of what can be seen of the element."""
    if action.do in {"click_at", "drag"}:
        return to_screen(task, action.x, action.y, convention)
    if target is None or target.rect is None or target.rect.area == 0:
        return None
    seen = target.rect.shared(window.rect) if window and window.rect else None
    return (seen or target.rect).center  # an open menu can lie outside its window


def marked(task: Task, action: Action, snap: Snapshot, window: Rect | None, convention: Convention | None) -> Rect | None:
    """The area an action names: its element, or the box from x, y to to_x, to_y in the picture."""
    element = snap.by_id(action.id)
    if element and element.rect:
        return (element.rect.shared(window) if window else None) or element.rect
    start = to_screen(task, action.x, action.y, convention)
    end = to_screen(task, action.to_x, action.to_y, convention)
    if start is None or end is None:
        return None
    left, top = min(start[0], end[0]), min(start[1], end[1])
    return Rect(left, top, abs(end[0] - start[0]) + 1, abs(end[1] - start[1]) + 1)


def part(task: Task, action: Action, snap: Snapshot, convention: Convention | None) -> Rect | None:
    """The part of the window that a "look" wants to see enlarged. None: all of it."""
    area = marked(task, action, snap, None, convention)
    if area is None or task.shot is None:
        return None
    window = task.shot.rect
    w, h = min(max(area.w, MIN_PART), window.w), min(max(area.h, MIN_PART), window.h)
    x, y = area.center
    x, y = (min(max(at - size // 2, low), low + room - size) for at, size, low, room in ((x, w, window.x, window.w), (y, h, window.y, window.h)))
    return Rect(x, y, w, h)
