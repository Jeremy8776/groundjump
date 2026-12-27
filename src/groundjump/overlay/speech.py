"""Draws the bubble's words: a dark rounded shape that can have any size while it grows.

Windows draws the letters, because it finds a font for every language, which Pillow does not. The
text is drawn once. Each picture then only cuts the shape, so that growing stays smooth.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes as w
from functools import lru_cache
from typing import TYPE_CHECKING

from .character import Speech
from .follow import Point

if TYPE_CHECKING:
    from PIL.Image import Image

BACK, INK, DIM, DOT = (14, 16, 21), (255, 255, 255), (168, 175, 187), (45, 212, 191)
POINTS = (13, 17, 22, 29, 38, 50, 66)  # one per size of card the engine can ask for
CAPTION = (9, 10, 11, 14, 18, 23, 30)  # the same for captions and questions
YOURS, SOLID, FAINT = (205, 210, 218), 247, 205  # the user's own words: greyer, on a fainter shape without an edge
MAX_TEXT = 1500
MORE = "It goes on. The terminal shows all of it"
_WRAP, _CALCULATE, _NO_PREFIX, _BREAK_WORDS = 0x10, 0x400, 0x800, 0x2000


class Page:
    """Words laid out in their final size."""

    def __init__(self, speech: Speech, screen: Point, scale: float) -> None:
        self.speech, self.scale = speech, scale
        card = speech.step is not None
        self.pad = (22 * scale, 15 * scale) if card else (14 * scale, 8 * scale)
        sizes = POINTS if card else CAPTION
        self.radius = round((20 if card else 17) * scale)
        room = screen[0] * 0.8 - 2 * self.pad[0], screen[1] * 0.9 - 2 * self.pad[1]
        strong = not speech.yours  # thin letters, no edge and no pen: Groundjump is not the one who speaks
        step = min(max((speech.step or 0) if card else speech.size, 0), len(sizes) - 1)
        cut = len(speech.title) > MAX_TEXT
        text = speech.title[:MAX_TEXT] + "…" if cut else speech.title
        while True:
            height = round(sizes[step] * 96 / 72 * scale)
            # what to do about it is under the words, and never makes way for them
            self._detail, below = self._under(speech.detail, sizes[step], cut, room[0])
            # a comfortable line at this size, so that larger text also gets a wider card
            self._title = text_mask(text, height, strong, round(min(height * 19, room[0])))
            if self._title.height > room[1] * 0.5:  # a long answer: rather wide than tall
                self._title = text_mask(text, height, strong, round(min(height * 34, room[0])))
            if self._title.width <= room[0] and self._title.height + below <= room[1]:
                break
            if step == 0:
                cut = True
                self._detail, below = self._under(speech.detail, sizes[step], cut, room[0])
                break
            step -= 1
        self._line = round(height * 1.33)
        if self._title.height + below > room[1]:  # too long at any size: whole lines only, and MORE says that it goes on
            lines = max(int((room[1] - below) // self._line), 1)
            self._title = self._title.crop((0, 0, self._title.width, min(lines * self._line, self._title.height)))
        wide, high = self._title.size
        if self._detail:
            wide, high = max(wide, self._detail.width), high + below
        self.size = (
            min(wide + 2 * self.pad[0], screen[0] - 2 * scale),
            min(high + 2 * self.pad[1], screen[1] - 2 * scale),
        )
        self._rows = self._measure()

    def _under(self, detail: str, points: int, cut: bool, room: float) -> tuple[Image | None, int]:
        """The smaller words under the title, and the height they take."""
        text = "\n".join(part for part in (MORE if cut else "", detail) if part)
        if not text:
            return None, 0
        small = points * (0.6 if self.speech.step is not None else 1)  # under an answer, which is large already
        mask = text_mask(text, round(13.5 * small / 11 * self.scale), False, round(min(380 * small / 11 * self.scale, room)))
        return mask, mask.height + round(2 * self.scale)

    @property
    def writing_seconds(self) -> float:
        """Long enough to see it being written, too short to wait for."""
        return min(0.08 + len(self.speech.title) / 400, 0.35)

    def _measure(self) -> list[tuple[int, int, int]]:
        """Top, bottom and width of each line of the title."""
        rows = []
        for top in range(0, self._title.height, self._line):
            low = min(top + self._line, self._title.height)
            used = self._title.crop((0, top, self._title.width, low)).getbbox()
            if used:
                rows.append((top, low, used[2]))
        return rows

    def written(self, part: float) -> tuple[Image, tuple[int, int] | None]:
        """The title as far as it has been written, and where the pen is."""
        if part >= 1 or not self._rows:
            return self._title, None
        from PIL import Image

        left = sum(row[2] for row in self._rows) * max(part, 0)
        shown = Image.new("L", self._title.size, 0)
        for top, low, wide in self._rows:
            upto = round(min(left, wide))
            shown.paste(self._title.crop((0, top, upto, low)), (0, top))
            left -= wide
            if left <= 0:
                return shown, (upto, (top + low) // 2)
        return shown, None

    def picture(self, size: Point, part: float = 1.0) -> Image:
        """`size` is how large the shape is now, and `part` how much has been written."""
        from PIL import Image, ImageChops, ImageDraw

        whole = max(round(size[0]), 2), max(round(size[1]), 2)
        radius = min(self.radius, whole[0] // 2, whole[1] // 2)
        shape = rounded_mask(whole, radius)
        image = Image.new("RGBA", whole, (*BACK, 255))
        title, pen = self.written(part)
        at = round(self.pad[0]), round(self.pad[1])
        image.paste(Image.new("RGBA", title.size, (*(YOURS if self.speech.yours else INK), 255)), at, title)
        if pen:
            r = max(self._line * 0.17, 2)
            x, y = at[0] + pen[0] + r * 2, at[1] + pen[1]
            ImageDraw.Draw(image).ellipse([x - r, y - r, x + r, y + r], fill=(*DOT, 255))
        if self._detail and part >= 1:
            low = at[0], at[1] + title.height + round(2 * self.scale)
            image.paste(Image.new("RGBA", self._detail.size, (*DIM, 255)), low, self._detail)
        line = max(round(self.scale), 1)  # a thin light edge, so it also shows on a dark background
        if min(whole) > 4 * line + 2 and not self.speech.yours:
            inner = Image.new("L", whole, 0)
            small = whole[0] - 2 * line, whole[1] - 2 * line
            inner.paste(rounded_mask(small, max(radius - line, 1)), (line, line))
            image.paste((62, 68, 80, 255), (0, 0), ImageChops.subtract(shape, inner))
        solid = FAINT if self.speech.yours else SOLID
        image.putalpha(shape.point([n * solid // 255 for n in range(256)]))
        return image


def rounded_mask(size: tuple[int, int], radius: int) -> Image:
    from PIL import Image

    mask = Image.new("L", size, 255)
    right, low = size[0] - radius, size[1] - radius
    for corner, at in zip(_corners(radius), ((0, 0), (right, 0), (0, low), (right, low)), strict=True):
        mask.paste(corner, at)
    return mask


@lru_cache(64)
def _corners(radius: int) -> tuple[Image, ...]:
    from PIL import Image, ImageDraw

    radius = max(radius, 1)
    disc = Image.new("L", (radius * 8, radius * 8), 0)
    ImageDraw.Draw(disc).ellipse([0, 0, radius * 8 - 1, radius * 8 - 1], fill=255)
    disc = disc.resize((radius * 2, radius * 2), Image.Resampling.BOX)
    return tuple(disc.crop((x, y, x + radius, y + radius)) for y in (0, radius) for x in (0, radius))


class _Bitmap(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD), ("width", w.LONG), ("height", w.LONG), ("planes", w.WORD), ("bits", w.WORD),
        ("compression", w.DWORD), ("rest", w.DWORD * 5),
    ]  # fmt: skip


def text_mask(text: str, height: int, strong: bool, wrap: int) -> Image:
    """White letters on black, wrapped at `wrap` pixels. Windows only."""
    from PIL import Image

    gdi, user32 = ctypes.WinDLL("gdi32"), ctypes.WinDLL("user32")
    for call in (gdi.CreateCompatibleDC, gdi.CreateDIBSection, gdi.SelectObject, gdi.CreateFontW):
        call.restype = ctypes.c_void_p
    gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    gdi.DeleteObject.argtypes = gdi.DeleteDC.argtypes = [ctypes.c_void_p]
    dc = ctypes.c_void_p(gdi.CreateCompatibleDC(None))
    face = "Segoe UI Semibold" if strong else "Segoe UI"
    font = ctypes.c_void_p(gdi.CreateFontW(-height, 0, 0, 0, 600 if strong else 400, 0, 0, 0, 1, 0, 0, 4, 0, face))
    first, bitmap = gdi.SelectObject(dc, font), None
    try:
        box, how = w.RECT(0, 0, wrap, 0), _WRAP | _NO_PREFIX | _BREAK_WORDS
        user32.DrawTextW(dc, text, -1, ctypes.byref(box), how | _CALCULATE)
        wide, high = max(box.right, 1), max(box.bottom, 1)
        info, bits = _Bitmap(ctypes.sizeof(_Bitmap), wide, -high, 1, 32), ctypes.c_void_p()
        bitmap = ctypes.c_void_p(gdi.CreateDIBSection(dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0))
        if not bits.value:
            return Image.new("L", (wide, high), 0)
        blank = gdi.SelectObject(dc, bitmap)
        gdi.SetTextColor(dc, 0xFFFFFF)
        gdi.SetBkMode(dc, 1)
        user32.DrawTextW(dc, text, -1, ctypes.byref(box), how)
        gdi.GdiFlush()
        data = ctypes.string_at(bits, wide * high * 4)
        gdi.SelectObject(dc, blank)
    finally:
        gdi.SelectObject(dc, first)
        for thing in (bitmap, font):
            if thing:
                gdi.DeleteObject(thing)
        gdi.DeleteDC(dc)
    return Image.frombytes("RGBX", (wide, high), data).getchannel(1)
