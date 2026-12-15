"""Where notes, arrows and the answer card go. Pure geometry, in screen pixels.

A box is (left, top, width, height). Screens left of or above the main one have negative places.
"""

from __future__ import annotations

from collections.abc import Iterable

Box = tuple[float, float, float, float]


def overlap(a: Box, b: Box) -> float:
    """The shared area."""
    wide = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    high = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(wide, 0) * max(high, 0)


def inside(box: Box, screen: Box) -> Box:
    """The same box, moved as little as possible to lie on the screen."""
    x = max(min(box[0], screen[0] + screen[2] - box[2]), screen[0])
    y = max(min(box[1], screen[1] + screen[3] - box[3]), screen[1])
    return x, y, box[2], box[3]


def _around(target: Box, size: tuple[float, float], gap: float) -> list[Box]:
    x, y, wide, high = target
    w, h = size
    middle_x, middle_y = x + wide / 2 - w / 2, y + high / 2 - h / 2
    return [
        (x + wide + gap, middle_y, w, h), (x - gap - w, middle_y, w, h),
        (middle_x, y + high + gap, w, h), (middle_x, y - gap - h, w, h),
        (x + wide + gap, y + high + gap, w, h), (x - gap - w, y + high + gap, w, h),
        (x + wide + gap, y - gap - h, w, h), (x - gap - w, y - gap - h, w, h),
    ]  # fmt: skip


def note_spot(target: Box, size: tuple[float, float], screen: Box, taken: Iterable[Box], gap: float) -> Box:
    """A place near `target` that covers as little as possible of it and of `taken`."""
    others = list(taken)
    spots = [inside(spot, screen) for spot in _around(target, size, gap)]
    return min(spots, key=lambda spot: 3 * overlap(spot, target) + sum(overlap(spot, o) for o in others))


def arrow(note: Box, target: Box) -> tuple[float, ...] | None:
    """Start, bend and end of an arrow from the edge of the note to the edge of the target, or None
    when they touch and there is nothing to bridge."""
    start, end = _nearest(note, _middle(target)), _nearest(target, _middle(note))
    dx, dy = end[0] - start[0], end[1] - start[1]
    if overlap(note, target) or dx * dx + dy * dy < 100:
        return None
    bend = (start[0] + dx / 2 - dy * 0.12, start[1] + dy / 2 + dx * 0.12)
    return (*start, *bend, *end)


def _middle(box: Box) -> tuple[float, float]:
    return box[0] + box[2] / 2, box[1] + box[3] / 2


def _nearest(box: Box, to: tuple[float, float]) -> tuple[float, float]:
    """Where a line from the middle of the box to `to` leaves the box."""
    x, y = _middle(box)
    dx, dy = to[0] - x, to[1] - y
    part = min(box[2] / 2 / abs(dx) if dx else 9e9, box[3] / 2 / abs(dy) if dy else 9e9, 1)
    return x + dx * part, y + dy * part


def card_spot(
    size: tuple[float, float], window: Box | None, screen: Box, gap: float, notes: Iterable[Box] = ()
) -> Box:
    """Beside the window the answer is about if there is room, else in one of its corners. It covers
    a note only when there is no other way."""
    w, h = size
    if window is None:
        return inside((screen[0] + (screen[2] - w) / 2, screen[1] + screen[3] - h - gap, w, h), screen)
    x, y, wide, high = window
    low = y + high - h
    beside = [(x + wide + gap, low, w, h), (x - gap - w, low, w, h), (x, y + high + gap, w, h), (x, y - gap - h, w, h)]
    over = [(a, b, w, h) for b in (low - gap, y + gap) for a in (x + wide - w - gap, x + gap)]
    spots = [spot for spot in beside if inside(spot, screen) == spot] + [inside(spot, screen) for spot in over]
    others = list(notes)
    return min(spots, key=lambda spot: sum(overlap(spot, note) for note in others))
