"""Where to put the pointer on an element, so that a click lands on it and nothing else.

The middle of the bounding box is not always on the element: part of it may be scrolled out of
its window or off the desktop, or something may lie over the middle. So the places tried are in
the visible part only, middle first, then spread out, and each is checked by a hit test.
"""

from __future__ import annotations

from ...core.elements import Rect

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
