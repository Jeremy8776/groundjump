"""Shrink and encode a screenshot for a model, within that model's own limits."""

from __future__ import annotations

import io
import math
from typing import TYPE_CHECKING

from ..models.base import ModelCaps, Picture

if TYPE_CHECKING:
    from PIL.Image import Image

PATCH = 28  # pixels per visual token, per side
QUALITY = 80  # JPEG quality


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
