"""Groundjump's own pointer. The real mouse stays where the user left it.

Most actions go through the accessibility tree and move no mouse at all, so without this the user
cannot follow the work.
"""

from __future__ import annotations

import time
import tkinter as tk
from typing import TYPE_CHECKING

from .motion import Frame, Glide
from .native import Sprite

if TYPE_CHECKING:
    from PIL.Image import Image

FILL, EDGE = (45, 212, 191), (255, 255, 255)
_DART = ((0, 0), (25, 9.5), (13.5, 13.5), (9.5, 25))  # the tip is the place it points at
_HALF = 46  # the picture reaches this far from the tip, at 100% scaling
_RINGS = 14


class Pointer:
    def __init__(self, root: tk.Misc, scale: float, home: tuple[float, float]) -> None:
        self.half = round(_HALF * scale)
        self.glide = Glide(home)
        self.sprite = Sprite(root)
        self._plain = self.sprite.load(picture(self.half, scale))
        self._rings = [self.sprite.load(picture(self.half, scale, n / _RINGS)) for n in range(_RINGS)]
        self._last: object = None

    def go(self, x: int, y: int, act: str) -> None:
        self.glide.go(x, y, act, time.perf_counter())

    def carry(self, x: float, y: float) -> None:
        self.glide.carry(x, y, time.perf_counter())

    @property
    def place(self) -> tuple[float, float] | None:
        """Where it is, while it is shown."""
        frame = self.glide.at(time.perf_counter())
        return (frame.x, frame.y) if frame else None

    def rest(self) -> None:
        self.glide.rest(time.perf_counter())

    def tick(self, home: tuple[float, float]) -> Frame | None:
        """`home` is where the bubble is now. Returns what was drawn."""
        self.glide.home = home
        frame = self.glide.at(time.perf_counter())
        if frame != self._last:
            self._draw(frame)
        return frame

    def _draw(self, frame: Frame | None) -> None:
        self._last = frame
        if frame is None:
            self.sprite.hide()
            return
        bitmap = self._plain if frame.ring is None else self._rings[min(int(frame.ring * _RINGS), _RINGS - 1)]
        self.sprite.show(bitmap, frame.x - self.half, frame.y - self.half, frame.alpha)


def picture(half: int, scale: float, ring: float | None = None) -> Image:
    """The pointer with its tip in the middle. `ring`: how far a click has spread, 0 to 1."""
    from PIL import Image, ImageDraw, ImageFilter

    fine = 4  # draw larger, then shrink, for smooth edges
    size, unit = half * 2 * fine, scale * fine
    middle = half * fine
    image = Image.new("RGBA", (size, size), (*FILL, 0))
    if ring is not None:
        radius, fade = (8 + 32 * (1 - (1 - ring) ** 2)) * unit, 1 - ring
        circle = [middle - radius, middle - radius, middle + radius, middle + radius]
        draw = ImageDraw.Draw(image)
        draw.ellipse(circle, fill=(*FILL, round(70 * fade)), outline=(*FILL, round(255 * fade)), width=round(3.5 * unit))
    press = 0.86 if ring is not None and ring < 0.4 else 1.0
    shape = [(middle + x * unit * press, middle + y * unit * press) for x, y in _DART]
    outline = [*shape, shape[0], shape[1]]

    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(shadow)
    lower = [(x, y + 1.5 * unit) for x, y in outline]
    draw.line(lower, fill=(0, 0, 0, 150), width=round(6 * unit), joint="curve")
    draw.polygon(lower, fill=(0, 0, 0, 150))
    image = Image.alpha_composite(image, shadow.filter(ImageFilter.GaussianBlur(2.2 * unit)))

    draw = ImageDraw.Draw(image)
    draw.line(outline, fill=(*EDGE, 255), width=round(5 * unit), joint="curve")
    draw.polygon(shape, fill=(*FILL, 255))
    return image.resize((half * 2, half * 2), Image.Resampling.LANCZOS)
