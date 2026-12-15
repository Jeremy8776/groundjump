"""From a point a model gave in a picture to a point on the desktop.

Models do not agree on how they point. Some write whole numbers from 0 to 1000, some write
pixels of the picture they were sent, some write fractions from 0 to 1, and some write y
before x. A `Convention` names one of these. `guess` finds a model's convention from a few
answers about pictures whose right answer is known (see core/calibrate.py), so nothing here
depends on which model it is.

Invariants: pure functions, no model names, no I/O. A point always lands inside the rect it
is mapped to, however wild the model's numbers. `snap` never chooses between two elements
that are about equally close, and only ever returns a clickable element: the caller must still
read that element again and run the safety check on it before pressing anything. `unchanged`
says no whenever it is unsure: a click by sight only goes ahead on a target that still looks
as it did in the picture the model chose it from.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .elements import Element, Rect

if TYPE_CHECKING:
    from PIL.Image import Image

UNITS = ("norm1000", "pixels", "norm1")


@dataclass(frozen=True)
class Convention:
    unit: str = "norm1000"  # one of UNITS
    swapped: bool = False  # the model wrote y where x belongs, and x where y belongs

    def __str__(self) -> str:
        return self.unit + (" swapped" if self.swapped else "")


CANDIDATES = tuple(Convention(unit, swapped) for unit in UNITS for swapped in (False, True))


@dataclass(frozen=True)
class Sample:
    """One calibration answer: the model's point, the size of the picture it was sent, and where
    the target really was, as fractions of that picture."""

    x: float
    y: float
    width: int
    height: int
    true_x: float
    true_y: float


def fraction(x: float, y: float, size: tuple[int, int], convention: Convention) -> tuple[float, float]:
    """Where the point lies in the picture, from 0 to 1 on each axis, clamped."""
    if convention.swapped:
        x, y = y, x
    if convention.unit == "pixels":
        across, down = size
    elif convention.unit == "norm1":
        across, down = 1.0, 1.0
    else:
        across, down = 1000.0, 1000.0
    return min(max(x / across, 0.0), 1.0), min(max(y / down, 0.0), 1.0)


def to_desktop(x: float, y: float, size: tuple[int, int], rect: Rect, convention: Convention) -> tuple[int, int]:
    """The desktop point for a model's point in a picture of `size` that shows `rect`."""
    fx, fy = fraction(x, y, size, convention)
    return rect.x + round(fx * (rect.w - 1)), rect.y + round(fy * (rect.h - 1))


def from_desktop(point: tuple[int, int], size: tuple[int, int], rect: Rect, convention: Convention) -> tuple[float, float]:
    """The inverse of `to_desktop`: what the model would have written for this desktop point."""
    across, down = size if convention.unit == "pixels" else (1.0, 1.0) if convention.unit == "norm1" else (1000.0, 1000.0)
    x = (point[0] - rect.x) / max(rect.w - 1, 1) * across
    y = (point[1] - rect.y) / max(rect.h - 1, 1) * down
    return (y, x) if convention.swapped else (x, y)


def error(samples: Sequence[Sample], convention: Convention) -> float:
    """Median distance from the truth, as a fraction of the picture's diagonal."""
    if not samples:
        return math.inf
    distances = []
    for s in samples:
        fx, fy = fraction(s.x, s.y, (s.width, s.height), convention)
        distances.append(math.hypot((fx - s.true_x) * s.width, (fy - s.true_y) * s.height) / math.hypot(s.width, s.height))
    return statistics.median(distances)


def guess(samples: Sequence[Sample], tolerance: float = 0.05) -> Convention | None:
    """The convention that explains the answers, or None when none does or two do equally well.

    `tolerance` is the largest median miss still accepted, as a fraction of the diagonal. The
    winner must also be at least twice as good as the runner-up, so a lucky picture cannot
    decide it. Pictures of 1000 pixels across make norm1000 and pixels look alike: avoid them."""
    ranked = sorted(CANDIDATES, key=lambda c: error(samples, c))
    best, second = error(samples, ranked[0]), error(samples, ranked[1])
    if best > tolerance or second < 2 * best:
        return None
    return ranked[0]


# ---------------------------------------------------------------- refinement


def distance(point: tuple[int, int], rect: Rect) -> float:
    """Pixels from the point to the nearest edge of the rect, 0 inside it."""
    x, y = point
    dx = max(rect.x - x, 0, x - (rect.x + rect.w - 1))
    dy = max(rect.y - y, 0, y - (rect.y + rect.h - 1))
    return math.hypot(dx, dy)


def snap(point: tuple[int, int], elements: Iterable[Element], radius: float) -> Element | None:
    """The one clickable element a near miss was meant for, or None.

    None when the point is already on a clickable element, when nothing clickable is within
    `radius`, or when the second nearest is not at least twice as far (plus 2 pixels) as the
    nearest: then it is a guess, and a guess is not a click."""
    near: list[tuple[float, int, Element]] = []
    for element in elements:
        if not element.clickable or element.rect is None or element.rect.area == 0:
            continue
        gap = distance(point, element.rect)
        if gap == 0:
            return None
        if gap <= radius * 2 + 2:
            near.append((gap, element.rect.area, element))
    near.sort(key=lambda n: (n[0], n[1]))
    if not near or near[0][0] > radius:
        return None
    if len(near) > 1 and near[1][0] < 2 * near[0][0] + 2:
        return None
    return near[0][2]


def snap_radius(size: tuple[int, int], rect: Rect, picture_pixels: float = 6.0) -> float:
    """How far a snap may reach, in desktop pixels: a few pixels of the picture the model saw,
    because that is the grain its answers come in."""
    return picture_pixels * max(rect.w / max(size[0], 1), rect.h / max(size[1], 1))


def crop_around(point: tuple[int, int], rect: Rect, side: int) -> Rect:
    """A square of `side` desktop pixels centred on the point, moved to lie inside rect."""
    w, h = min(side, rect.w), min(side, rect.h)
    x = min(max(point[0] - w // 2, rect.x), rect.x + rect.w - w)
    y = min(max(point[1] - h // 2, rect.y), rect.y + rect.h - h)
    return Rect(x, y, w, h)


# ------------------------------------------------------------- still there?

PATCH_SIDE = 32  # desktop pixels around the point that must look the same before a click


def unchanged(before: Image, after: Image, *, step: int = 40, share: float = 0.04) -> bool:
    """True when two pictures of the same small area still show the same thing.

    A pixel counts as changed when any colour channel moved by more than `step` (of 255), which
    ignores JPEG and antialiasing noise. The patch counts as the same while at most `share` of
    its pixels changed: room for a blinking text cursor, not for a target that moved or was
    replaced. A different size is never the same."""
    if before.size != after.size or before.width * before.height == 0:
        return False
    old, new = before.convert("RGB").tobytes(), after.convert("RGB").tobytes()
    changed = sum(
        1
        for i in range(0, len(old), 3)
        if max(abs(old[i] - new[i]), abs(old[i + 1] - new[i + 1]), abs(old[i + 2] - new[i + 2])) > step
    )
    return changed <= share * (len(old) // 3)
