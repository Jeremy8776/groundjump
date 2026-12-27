"""Where to put the pointer on an element, so that a click lands on it and nothing else.

The middle of the bounding box is not always on the element: part of it may be scrolled out of
its window or off the desktop, or something may lie over the middle. So the places tried are in
the visible part only, middle first, then spread out, and each is checked by a hit test.
"""

from __future__ import annotations

from ...core.elements import Element, Rect

_REDRAW = 4  # pixels that a button may grow or move when the pointer comes over it
_EDGE = 3  # pixels kept clear of the edge of the visible part, where borders and neighbours lie


def visible(rect: Rect, *clips: Rect | None) -> Rect | None:
    """The part of `rect` that lies in every clip. A clip it does not touch at all is ignored, because
    an open menu can lie outside its window."""
    seen: Rect | None = rect
    for clip in clips:
        if seen is None or clip is None:
            continue
        seen = seen.shared(clip) or seen
    return seen if seen and seen.area else None


def places(seen: Rect) -> list[tuple[int, int]]:
    """The middle, then points around it on a 3 by 3 grid, inside the edge."""
    left, top = seen.x + min(_EDGE, seen.w // 2), seen.y + min(_EDGE, seen.h // 2)
    width, height = max(seen.w - 2 * min(_EDGE, seen.w // 2), 1), max(seen.h - 2 * min(_EDGE, seen.h // 2), 1)
    found = [seen.center]
    for fy in (0.5, 0.25, 0.75):
        for fx in (0.5, 0.25, 0.75):
            point = (left + int(width * fx), top + int(height * fy))
            if point not in found:
                found.append(point)
    return found


def redrawn(checked: Element, now: Element | None) -> bool:
    """Whether `now` is clearly the control that was checked, only made anew: pages do that when the pointer comes
    over a button. In any doubt it is another one, so one without a name never counts."""
    if now is None or not checked.title or checked.rect is None or now.rect is None:
        return False
    same = checked.same_target(now) and (checked.hint, checked.enabled, checked.actions) == (now.hint, now.enabled, now.actions)
    was, new = checked.rect, now.rect
    edges = (was.x - new.x, was.y - new.y, was.x + was.w - new.x - new.w, was.y + was.h - new.y - new.h)
    return same and max(map(abs, edges)) <= _REDRAW
