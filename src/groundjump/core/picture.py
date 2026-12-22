"""Shrink and encode a screenshot for a model, within that model's own limits."""

from __future__ import annotations

import io
import math
from typing import TYPE_CHECKING

from ..models.base import ModelCaps, Picture

if TYPE_CHECKING:
    from PIL.Image import Image

    from .elements import Rect

PATCH = 28  # pixels per visual token, per side
QUALITY = 80  # JPEG quality
CARET = 4  # pixels, the widest text cursor


def fit(width: int, height: int, max_edge: int, max_tokens: int) -> tuple[int, int]:
    """Largest size with the same shape inside both limits, so the provider never resizes it
    again. A second resize would silently shift every coordinate the model returns."""
    scale = min(1.0, max_edge / max(width, height))
    while True:
        w, h = max(int(width * scale), 1), max(int(height * scale), 1)
        if math.ceil(w / PATCH) * math.ceil(h / PATCH) <= max_tokens:
            return w, h
        scale *= 0.98


def encode(image: Image, caps: ModelCaps, quality: int = QUALITY) -> Picture:
    size = fit(image.width, image.height, caps.max_image_edge, caps.max_image_tokens)
    if size != image.size:
        image = image.resize(size, reducing_gap=2.0)
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, "JPEG", quality=quality)
    return Picture(buffer.getvalue(), *size)


def zoom(image: Image, shown: Rect, part: Rect, edge: int = 768) -> Image:
    """The piece of `image`, a picture of the desktop area `shown`, that shows `part`, enlarged so
    its long side is `edge` pixels. For a second look at small targets: the pointing benchmark
    (demo/sight.py) found it lifts hits on 16 to 24 pixel icons from 5-43% to 76-86%."""
    from PIL.Image import Resampling

    cut = piece(image, shown, part)
    factor = edge / max(cut.width, cut.height, 1)
    return cut.resize((max(1, round(cut.width * factor)), max(1, round(cut.height * factor))), Resampling.LANCZOS)


def enlarged(image: Image, shown: Rect, part: Rect) -> Image:
    """`part` for reading: at least 768 pixels on its long side, and never smaller than it is in `image`."""
    cut = piece(image, shown, part)
    return zoom(image, shown, part, max(768, cut.width, cut.height))


def piece(image: Image, shown: Rect, part: Rect) -> Image:
    """The part of `image`, a picture of the desktop area `shown`, that shows `part`. A picture may have more
    pixels than the desktop area, as on a Mac."""
    sx, sy = image.width / max(shown.w, 1), image.height / max(shown.h, 1)
    return image.crop((
        round((part.x - shown.x) * sx), round((part.y - shown.y) * sy),
        round((part.x - shown.x + part.w) * sx), round((part.y - shown.y + part.h) * sy),
    ))  # fmt: skip


def differs(before: Image, after: Image, step: int = 40) -> bool:
    """Whether a person would see a difference: a colour moved by more than `step` of 255 somewhere. A change
    that is only as wide as a blinking text cursor does not count."""
    from PIL import ImageChops

    if before.size != after.size:
        return True
    bands = ImageChops.difference(before.convert("RGB"), after.convert("RGB")).split()
    most = ImageChops.lighter(ImageChops.lighter(bands[0], bands[1]), bands[2])
    box = most.point([0] * (step + 1) + [255] * (255 - step)).getbbox()
    return box is not None and box[2] - box[0] > CARET
