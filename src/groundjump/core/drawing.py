"""Reads the drawings a model writes. Pure.

Models know SVG paths well, so a drawing is a path in the syntax of SVG's "d". The drawing area is
WIDE units across, and as many down as fit its shape, so a circle stays round.
A path becomes strokes: lists of points, close enough together to look curved.
"""

from __future__ import annotations

import math
import re

from .arrange import PARTS
from .elements import Rect

WIDE = 1000.0
DESKTOP_HIGH = 560.0  # the area without a window, in the middle of the main screen
MAX_POINTS = 6000
INK = (239, 68, 68)
SHAPES = ("circle", "box", "underline", "cross")
PAPER = (1000, 700)  # units. What a picture is drawn on, unless it goes over the window
SPOTS = ("window", "middle", *PARTS)

Point = tuple[float, float]
_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_REST = re.compile(r"[\s,]*")
_TAKES = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


class DrawingError(ValueError):
    """The path cannot be read."""


def height(window: Rect | None) -> int:
    """How many units the area is high."""
    return round(WIDE * window.h / window.w) if window and window.area else round(DESKTOP_HIGH)


def strokes(path: str) -> list[list[Point]]:
    """The strokes of an SVG path. Raises DrawingError rather than drawing half of one."""
    pen = _Pen()
    for command, numbers in _commands(path):
        pen.do(command, numbers)
        if pen.count > MAX_POINTS:
            raise DrawingError("the path is too long")
    found = [stroke for stroke in pen.strokes if len(stroke) > 1]
    if not found:
        raise DrawingError("the path draws nothing")
    if not all(abs(part) < 1e5 for stroke in found for point in stroke for part in point):
        raise DrawingError("the path is far outside the drawing area")
    return found


def within(path: str, area: Rect) -> list[list[tuple[int, int]]]:
    """The strokes of a path on a canvas in an app, in screen pixels. None of them leaves the canvas,
    because the mouse button is down all the way. Raises DrawingError."""
    unit = area.w / WIDE
    return [
        [(min(max(round(area.x + x * unit), area.x), area.x + area.w - 1),
          min(max(round(area.y + y * unit), area.y), area.y + area.h - 1)) for x, y in stroke]
        for stroke in strokes(path)
    ]  # fmt: skip


def colour(name: str) -> tuple[int, int, int] | None:
    """A CSS colour name or #rrggbb. None when it is neither, or "none"."""
    from PIL import ImageColor

    try:
        return ImageColor.getrgb(name.strip())[:3]
    except ValueError:
        return None


def _commands(path: str) -> list[tuple[str, list[float]]]:
    if _REST.sub("", _TOKEN.sub("", path)):
        raise DrawingError("it has something in it that is not part of an SVG path")
    out: list[tuple[str, list[float]]] = []
    tokens = _TOKEN.findall(path)
    at = 0
    while at < len(tokens):
        command = tokens[at]
        if not command.isalpha():
            raise DrawingError("it must start with M, and a number follows Z or comes before M")
        at += 1
        takes = _TAKES[command.upper()]
        first = True
        while first or (takes and at < len(tokens) and not tokens[at].isalpha()):
            numbers = tokens[at : at + takes]
            if len(numbers) < takes or any(n.isalpha() for n in numbers):
                raise DrawingError(f"{command} needs {takes} numbers")
            out.append((command, [float(n) for n in numbers]))
            at += takes
            if command in "Mm":  # more pairs after a move are lines
                command = "L" if command == "M" else "l"
            first = False
    if out and out[0][0] not in "Mm":
        raise DrawingError("it must start with M")
    return out


class _Pen:
    def __init__(self) -> None:
        self.strokes: list[list[Point]] = []
        self.count = 0
        self._at = self._start = self._bend = (0.0, 0.0)
        self._last = ""

    def do(self, command: str, n: list[float]) -> None:
        kind, (x, y) = command.upper(), self._at
        if command.islower() and kind != "Z":
            n = self._absolute(kind, n, x, y)
        # S and T go on smoothly from the bend before, when there was one of the same sort
        smooth = (2 * x - self._bend[0], 2 * y - self._bend[1])
        if kind == "M":
            self._at = self._start = (n[0], n[1])
            self.strokes.append([self._at])
        elif kind == "Z":
            self._line(self._start)
        elif kind in "LHV":
            self._line((n[0], y) if kind == "H" else (x, n[0]) if kind == "V" else (n[0], n[1]))
        elif kind in "CS":
            first = (n[0], n[1]) if kind == "C" else smooth if self._last in {"C", "S"} else self._at
            self._bend, end = (n[-4], n[-3]), (n[-2], n[-1])
            self._curve([self._at, first, self._bend, end])
        elif kind in "QT":
            self._bend = (n[0], n[1]) if kind == "Q" else smooth if self._last in {"Q", "T"} else self._at
            self._curve([self._at, self._bend, (n[-2], n[-1])])
        else:
            self._arc(*n)
        self._last = kind

    @staticmethod
    def _absolute(kind: str, n: list[float], x: float, y: float) -> list[float]:
        if kind == "A":
            return [*n[:5], n[5] + x, n[6] + y]
        if kind == "V":
            return [n[0] + y]
        return [part + (y if i % 2 else x) for i, part in enumerate(n)]

    def _line(self, to: Point) -> None:
        if self._last == "Z" and self.strokes[-1][-1] == self._at:  # a new shape from the same start
            self.strokes.append([self._at])
        self.strokes[-1].append(to)
        self._at = to
        self.count += 1

    def _curve(self, points: list[Point]) -> None:
        steps = _steps(sum(math.dist(a, b) for a, b in zip(points, points[1:], strict=False)))
        for i in range(1, steps + 1):
            part, row = i / steps, points
            while len(row) > 1:
                row = [
                    (a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part)
                    for a, b in zip(row, row[1:], strict=False)
                ]
            self._line(row[0])

    def _arc(self, rx: float, ry: float, turn: float, large: float, sweep: float, x: float, y: float) -> None:
        """From two ends to a centre, as in the SVG standard, appendix B.2.4."""
        (x0, y0), rx, ry = self._at, abs(rx), abs(ry)
        if not rx or not ry or (x0, y0) == (x, y):
            self._line((x, y))
            return
        cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        dx, dy = (x0 - x) / 2, (y0 - y) / 2
        a, b = cos * dx + sin * dy, cos * dy - sin * dx
        grow = max(math.sqrt((a / rx) ** 2 + (b / ry) ** 2), 1.0)  # too small to reach: make it fit
        rx, ry = rx * grow, ry * grow
        under = (rx * b) ** 2 + (ry * a) ** 2
        root = math.sqrt(max((rx * ry) ** 2 - under, 0) / under) * (-1 if bool(large) == bool(sweep) else 1)
        ca, cb = root * rx * b / ry, -root * ry * a / rx
        cx, cy = cos * ca - sin * cb + (x0 + x) / 2, sin * ca + cos * cb + (y0 + y) / 2
        start, end = math.atan2((b - cb) / ry, (a - ca) / rx), math.atan2((-b - cb) / ry, (-a - ca) / rx)
        way = end - start
        if sweep and way < 0:
            way += 2 * math.pi
        elif not sweep and way > 0:
            way -= 2 * math.pi
        steps = _steps(abs(way) * max(rx, ry))
        for i in range(1, steps):
            angle = start + way * i / steps
            p, q = rx * math.cos(angle), ry * math.sin(angle)
            self._line((cx + cos * p - sin * q, cy + sin * p + cos * q))
        self._line((x, y))


def _steps(length: float) -> int:
    return min(max(math.ceil(min(length, 1e4) / 8), 4), 90)
