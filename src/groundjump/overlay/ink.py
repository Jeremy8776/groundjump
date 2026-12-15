"""What the pen draws and when. Pure: it is given the time and says how far the pen is.

Shapes arrive while the model is still writing. The pen draws them one after the other, and goes
faster when it is behind, so that a drawing is done soon after its last line came in.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .layout import Box

MARK_INK = (239, 68, 68)
DESKTOP = (1000.0, 560.0)  # the size of the drawing area when there is no window
MAX_LAG = 3.0
SPEED = 1500.0  # pixels a second, at 100% scaling
LIFT_SECONDS = 0.11  # from the end of one stroke to the start of the next

Point = tuple[float, float]
Colour = tuple[int, int, int]


@dataclass
class Shape:
    strokes: list[list[Point]]  # in screen pixels
    colour: Colour
    width: float
    fill: Colour | None = None
    asked: float = 0.0
    lengths: list[float] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.lengths = [sum(math.dist(a, b) for a, b in zip(s, s[1:], strict=False)) for s in self.strokes]

    @property
    def box(self) -> Box:
        xs, ys = zip(*(point for stroke in self.strokes for point in stroke), strict=True)
        edge = self.width / 2 + 3
        return min(xs) - edge, min(ys) - edge, max(xs) - min(xs) + 2 * edge, max(ys) - min(ys) + 2 * edge


@dataclass
class _Job:
    shape: int
    stroke: int
    seconds: float | None = None  # fixed when the pen sets off


class Pen:
    def __init__(self, scale: float = 1.0, lively: bool = True) -> None:
        self.scale, self.lively = scale, lively
        self.shapes: list[Shape] = []
        self.at: Point | None = None  # where the pen is, while it works
        self._jobs: list[_Job] = []
        self._left, self._started = (0.0, 0.0), 0.0  # where and when the current stroke began

    def add(self, shape: Shape, now: float, home: Point) -> None:
        """`home` is where the pen comes from when it is not at work."""
        if not self._jobs:
            self._left, self._started = home, now
        shape.asked = now
        self.shapes.append(shape)
        self._jobs += [_Job(len(self.shapes) - 1, n) for n in range(len(shape.strokes))]

    def clear(self) -> None:
        self.shapes, self._jobs, self.at = [], [], None

    def drawn(self, now: float) -> tuple[int, list[list[Point]]]:
        """How many shapes are finished, and the strokes so far of the one after those."""
        while self._jobs:
            job = self._jobs[0]
            shape = self.shapes[job.shape]
            stroke, length = shape.strokes[job.stroke], shape.lengths[job.stroke]
            if job.seconds is None:
                share = max(self.shapes[-1].asked + MAX_LAG - self._started, 0.0) / len(self._jobs)
                wish = LIFT_SECONDS + min(max(length / (SPEED * self.scale), 0.12), 1.1)
                job.seconds = min(wish, share) if self.lively else 0.0
            part = (now - self._started) / job.seconds if job.seconds > 0 else 1.0
            if part >= 1:
                self._started += job.seconds
                self._left = stroke[-1]
                self._jobs.pop(0)
                continue
            lift = LIFT_SECONDS / max(job.seconds, LIFT_SECONDS * 2)
            before = shape.strokes[: job.stroke]
            if part < lift:
                (x, y), (to_x, to_y), far = self._left, stroke[0], ease(part / lift)
                self.at = x + (to_x - x) * far, y + (to_y - y) * far
                return job.shape, before
            so_far = cut(stroke, length * ease((part - lift) / (1 - lift)))
            self.at = so_far[-1]
            return job.shape, [*before, so_far]
        self.at = None
        return len(self.shapes), []


def ease(part: float) -> float:
    part = min(max(part, 0.0), 1.0)
    return part * part * (3 - 2 * part)


def cut(points: list[Point], length: float) -> list[Point]:
    """The first part of a line. At least its first point."""
    out = [points[0]]
    for a, b in zip(points, points[1:], strict=False):
        step = math.dist(a, b)
        if step >= length:
            part = length / step if step else 0.0
            out.append((a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part))
            break
        out.append(b)
        length -= step
    return out


def placed(strokes: list[list[Point]], area: Box) -> tuple[list[list[Point]], float]:
    """From the drawing area, which is DESKTOP[0] wide, to the screen. Also gives pixels per unit."""
    left, top, wide, _ = area
    unit = wide / DESKTOP[0]
    return [[(left + x * unit, top + y * unit) for x, y in stroke] for stroke in strokes], unit


def middle_of(screen: Box) -> Box:
    """The drawing area without a window: as large as fits in the middle of the screen."""
    x, y, wide, high = screen
    unit = min(wide / DESKTOP[0], high / DESKTOP[1])
    w, h = DESKTOP[0] * unit, DESKTOP[1] * unit
    return x + (wide - w) / 2, y + (high - h) / 2, w, h


def mark(rect: Box, shape: str, scale: float) -> list[list[Point]]:
    """Around an element, the way a hand does it: not quite even, and past its own start."""
    x, y, wide, high = rect
    gap = 7 * scale
    if shape == "underline":
        low = y + high + gap / 2
        return [[(x - gap + (wide + 2 * gap) * n / 12, low + math.sin(n * 0.9) * 1.6 * scale) for n in range(13)]]
    if shape == "cross":
        return [[(x, y), (x + wide, y + high)], [(x + wide, y), (x, y + high)]]
    if shape == "box":
        left, top, right, low = x - gap, y - gap, x + wide + gap, y + high + gap
        bit = 2 * scale
        return [[(left, top - bit), (right, top), (right + bit, low), (left - bit, low + bit), (left, top - 3 * bit)]]
    # an ellipse through the corners would be too large for long text, so it bulges less there
    across, down = wide / 2 + gap + min(wide * 0.06, 26 * scale), high / 2 + gap + min(high * 0.2, 14 * scale)
    middle, points = (x + wide / 2, y + high / 2), []
    for n in range(73):
        part = n / 72
        angle = -2.2 + part * (2 * math.pi + 0.5)
        grow = 0.97 + 0.07 * part
        cos, sin = math.cos(angle), math.sin(angle)
        round_ = [math.copysign(abs(value) ** 0.8, value) for value in (cos, sin)]
        points.append((middle[0] + across * grow * round_[0], middle[1] + down * grow * round_[1]))
    return [points]
