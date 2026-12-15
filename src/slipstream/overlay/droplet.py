"""Draws the droplet: a soft round body with a point towards the cursor, a tail when it moves, and eyes."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from .character import Look
from .follow import RADIUS, Point

if TYPE_CHECKING:
    from PIL.Image import Image

HALF = 46  # the picture reaches this far from the middle, at 100%
INK = (13, 27, 32)
_FINE = 3  # drawn larger, then shrunk, for smooth edges


def outline(look: Look, radius: float, points: int = 56) -> list[Point]:
    """The edge of the body round (0, 0)."""
    k, cos, sin = look.stretch, math.cos(look.angle), math.sin(look.angle)
    edge = []
    for n in range(points):
        a = 2 * math.pi * n / points
        off = math.remainder(a - look.tip, 2 * math.pi)
        r = radius * (1 + look.wobble * (math.sin(3 * a + look.phase) + 0.6 * math.sin(2 * a - 1.3 * look.phase)))
        r *= 1 + 0.42 * max(1 - 1.6 * k, 0) * math.exp(-((off / 0.3) ** 2))
        x, y = r * math.cos(a), r * math.sin(a)
        ahead, across = x * cos + y * sin, y * cos - x * sin
        if ahead < 0:  # the tail: longer and narrower
            back = min(-ahead / radius, 1.0)
            across *= 1 - 0.62 * min(k, 1) * back * back
            ahead *= 1 + 0.75 * k
        ahead, across = ahead * (1 + 0.16 * k), across * (1 - 0.2 * k)
        edge.append((ahead * cos - across * sin, ahead * sin + across * cos))
    return edge


def picture(look: Look, half: int, scale: float) -> Image:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    size, unit = half * 2 * _FINE, scale * _FINE
    radius = RADIUS * look.size
    middle = (half * _FINE + look.shift[0] * RADIUS * unit, half * _FINE + look.shift[1] * RADIUS * unit)
    body = [(middle[0] + x * unit, middle[1] + y * unit) for x, y in outline(look, radius)]

    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).polygon(body, fill=255)
    mask = mask.resize((half * 2, half * 2), Image.Resampling.BOX)
    rim = mask.filter(ImageFilter.MaxFilter(3))
    shadow = ImageChops.offset(rim, 0, round(2 * scale)).filter(ImageFilter.GaussianBlur(3 * scale))
    image = Image.new("RGBA", (half * 2, half * 2), (0, 0, 0, 0))
    image.putalpha(shadow.point([n * 110 // 255 for n in range(256)]))
    image.alpha_composite(_tinted(rim, (255, 255, 255), 235))
    image.alpha_composite(_tinted(mask, look.colour, 255))

    detail = Image.new("RGBA", (size, size), (255, 255, 255, 0))
    draw = ImageDraw.Draw(detail)
    _shine(draw, middle, radius * unit)
    _eyes(draw, look, middle, radius * unit)
    detail = detail.resize((half * 2, half * 2), Image.Resampling.BOX)
    detail.putalpha(ImageChops.darker(detail.getchannel("A"), mask))
    image.alpha_composite(detail)
    return image


def _tinted(mask: Image, colour: tuple[int, int, int], strength: int) -> Image:
    from PIL import Image

    layer = Image.new("RGBA", mask.size, (*colour, 0))
    layer.putalpha(mask if strength == 255 else mask.point([n * strength // 255 for n in range(256)]))
    return layer


def _shine(draw, middle: Point, r: float) -> None:
    x, y = middle
    draw.ellipse([x - 0.62 * r, y - 0.82 * r, x + 0.25 * r, y - 0.32 * r], fill=(255, 255, 255, 95))


def _eyes(draw, look: Look, middle: Point, r: float) -> None:
    x, y = middle[0] + look.look[0] * 0.3 * r, middle[1] + look.look[1] * 0.26 * r
    wide, high, line = 0.135 * r, 0.27 * r * look.eyes, max(round(0.11 * r), 1)
    for way in (-1, 1):
        at = x + way * 0.33 * r
        if look.smile or look.eyes < 0.05:
            box = [at - 0.2 * r, y - 0.16 * r, at + 0.2 * r, y + 0.2 * r]
            draw.arc(box, *((190, 350) if look.smile else (10, 170)), fill=(*INK, 255), width=line)
            continue
        draw.ellipse([at - wide, y - high, at + wide, y + high], fill=(*INK, 255))
        if look.eyes > 0.45:
            spark = 0.06 * r
            draw.ellipse([at - spark + 0.03 * r, y - high * 0.6 - spark, at + spark + 0.03 * r, y - high * 0.6 + spark],
                         fill=(255, 255, 255, 235))  # fmt: skip
