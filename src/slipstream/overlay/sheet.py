"""The sheet of glass the pen draws on: one window, as large as the drawing, with soft edges.

Only the part that changed is drawn again. The whole drawing goes away together, some time after the
last line was added or when it is erased.
"""

from __future__ import annotations

import math
import time
import tkinter as tk
from typing import TYPE_CHECKING, Any

from . import native
from .ink import MARK_INK, Pen, Point, Shape, mark, middle_of, placed
from .layout import Box

if TYPE_CHECKING:
    from PIL.Image import Image

FADE_SECONDS = 0.3
MAX_FINE = 3  # drawn this many times larger, then shrunk, for smooth edges
MAX_PIXELS = 6_000_000  # a large part is drawn less finely, so that the bubble does not stutter

Area = tuple[int, int, int, int]  # left, top, right, bottom


class Sheet:
    def __init__(self, root: tk.Misc, scale: float, under: native.Sprite | None = None) -> None:
        self.root, self.scale = root, scale
        self.marked: list[Box] = []  # elements with something around them, for the bubble to keep clear of
        self._pen = Pen(scale, native.animations_on())
        self._sprite = native.Sprite(root, under)
        self._until = 0.0
        self._fading: float | None = None
        self._area: Area = (0, 0, 0, 0)  # the part of the desktop it covers
        self._done: Image | None = None  # with the finished shapes
        self._count, self._strokes = 0, []  # what is on screen: finished shapes, and strokes of the next

    def mark(self, rect: Box, shape: str, seconds: float, home: Point) -> None:
        self.marked = [*self.marked, rect] if self._fading is None else [rect]
        self._add(Shape(mark(rect, shape, self.scale), MARK_INK, 4 * self.scale), rect, seconds, home)

    def draw(self, event: dict[str, Any], home: Point) -> None:
        area = tuple(event["area"]) if event["area"] else middle_of(native.screen_of(self.root, None))
        strokes, unit = placed(event["strokes"], area)
        fill = tuple(event["fill"]) if event["fill"] else None
        width = max(event["width"] * unit, 1.5 * self.scale)
        self._add(Shape(strokes, tuple(event["colour"]), width, fill), area, event["seconds"], home)

    def _add(self, shape: Shape, near: Box, seconds: float, home: Point) -> None:
        now = time.perf_counter()
        if self._fading is not None:
            self._clear()
        self._pen.add(shape, now, home)
        self._until = max(self._until, now + seconds)
        screen = native.screen_of(self.root, [round(part) for part in near])
        x, y, wide, high = shape.box
        new = _clip(
            (math.floor(x), math.floor(y), math.ceil(x + wide), math.ceil(y + high)),
            (screen[0], screen[1], screen[0] + screen[2], screen[1] + screen[3]),
        )
        if new:
            self._grow(new)

    def erase(self) -> None:
        if self._pen.shapes and self._fading is None:
            self._fading = time.perf_counter()
            self.marked = []

    def tick(self) -> Point | None:
        """Draw what the pen has done since the last time. Returns where it is, while it works."""
        now = time.perf_counter()
        if self._fading is None and self._pen.shapes and now > self._until:
            self.erase()
        if self._fading is not None:
            alpha = 1 - (now - self._fading) / FADE_SECONDS
            if alpha > 0:
                self._sprite.move(self._area[0], self._area[1], alpha)
            else:
                self._clear()
            return None
        if not self._pen.shapes:
            return None
        count, strokes = self._pen.drawn(now)
        if (count, strokes) != (self._count, self._strokes) and self._done:
            self._show(count, strokes)
        return self._pen.at

    # ------------------------------------------------------------- pictures

    def _show(self, count: int, strokes: list[list[Point]]) -> None:
        assert self._done
        for shape in self._pen.shapes[self._count : count]:
            x, y, wide, high = shape.box
            whole = math.floor(x), math.floor(y), math.ceil(x + wide), math.ceil(y + high)
            if part := _clip(whole, self._area):
                picture = self._with(shape, shape.strokes, part, finished=True)
                self._done.paste(picture, (part[0] - self._area[0], part[1] - self._area[1]))
                self._sprite.patch(picture, part[0] - self._area[0], part[1] - self._area[1])
        before = self._strokes if count == self._count else []
        if strokes and (new := _new_part(before, strokes)):
            shape = self._pen.shapes[count]
            edge = shape.width / 2 + 3
            xs, ys = zip(*new, strict=True)
            part = _clip(
                (math.floor(min(xs) - edge), math.floor(min(ys) - edge), math.ceil(max(xs) + edge), math.ceil(max(ys) + edge)),
                self._area,
            )  # fmt: skip
            if part:
                picture = self._with(shape, strokes, part)
                self._sprite.patch(picture, part[0] - self._area[0], part[1] - self._area[1])
        self._count, self._strokes = count, strokes
        self._sprite.move(self._area[0], self._area[1])

    def _with(self, shape: Shape, strokes: list[list[Point]], part: Area, finished: bool = False) -> Image:
        """This part of the finished drawing, with these strokes on it."""
        assert self._done
        left, top = self._area[:2]
        under = self._done.crop((part[0] - left, part[1] - top, part[2] - left, part[3] - top))
        if finished and shape.fill:
            under = _laid(under, _mask(strokes, part, None), shape.fill)
        return _laid(under, _mask(strokes, part, shape.width), shape.colour)

    def _grow(self, new: Area) -> None:
        from PIL import Image as Pictures

        old = self._area
        if self._done:
            new = min(new[0], old[0]), min(new[1], old[1]), max(new[2], old[2]), max(new[3], old[3])
            if new == old:
                return
        bigger = Pictures.new("RGBA", (new[2] - new[0], new[3] - new[1]), (0, 0, 0, 0))
        if self._done:
            bigger.paste(self._done, (old[0] - new[0], old[1] - new[1]))
        self._area, self._done, self._strokes = new, bigger, []
        self._sprite.draw(bigger, new[0], new[1])

    def _clear(self) -> None:
        self._sprite.hide()
        self._pen.clear()
        self._done, self._fading, self._until = None, None, 0.0
        self._count, self._strokes, self._area = 0, [], (0, 0, 0, 0)


def _clip(part: Area, to: Area) -> Area | None:
    left, top, right, low = max(part[0], to[0]), max(part[1], to[1]), min(part[2], to[2]), min(part[3], to[3])
    return (left, top, right, low) if left < right and top < low else None


def _new_part(before: list[list[Point]], now: list[list[Point]]) -> list[Point]:
    """The points that were added, with the one before them."""
    if not before or len(before) > len(now):
        return [point for stroke in now for point in stroke]
    last = len(before) - 1
    return [*now[last][max(len(before[last]) - 2, 0) :], *(point for stroke in now[last + 1 :] for point in stroke)]


def _mask(strokes: list[list[Point]], part: Area, width: float | None) -> Image:
    """Where the ink is, from 0 to 255. Without a width: the inside of the strokes."""
    from PIL import Image as Pictures
    from PIL import ImageDraw

    size = part[2] - part[0], part[3] - part[1]
    fine = min(MAX_FINE, max(int(math.sqrt(MAX_PIXELS / (size[0] * size[1]))), 1))
    mask = Pictures.new("L", (size[0] * fine, size[1] * fine), 0)
    draw = ImageDraw.Draw(mask)
    for stroke in strokes:
        points = [((x - part[0]) * fine, (y - part[1]) * fine) for x, y in stroke]
        if width is None:
            if len(points) > 2:
                draw.polygon(points, fill=255)
            continue
        draw.line(points, fill=255, width=max(round(width * fine), 1), joint="curve")
        radius = width * fine / 2
        for x, y in (points[0], points[-1]):
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=255)
    return mask.resize(size, Pictures.Resampling.BOX) if fine > 1 else mask


def _laid(under: Image, mask: Image, colour: tuple[int, int, int]) -> Image:
    from PIL import Image as Pictures

    ink = Pictures.new("RGBA", under.size, (*colour, 0))
    ink.putalpha(mask)
    return Pictures.alpha_composite(under, ink)
