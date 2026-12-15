"""Synthetic app windows with known targets, for measuring how well a model points.

Everything is drawn with Pillow from a fixed seed, so two runs see the same pixels and a change
in the numbers is a change in the model or the code, never in the pictures. No desktop is read.

Each scene is one window: its picture at desktop resolution, and the clickable things in it with
their rectangles in window pixels. Items with an `order` are asked for. `kind` says how hard a
target is: "icon" (both sides 16 to 24 logical pixels), "row" (a thin but wide strip, such as a
cell or a menu word) or "button" (anything larger).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

from ..core.elements import Rect

COLOURS = {
    "red": (220, 40, 40), "blue": (40, 90, 230), "green": (30, 170, 60), "yellow": (240, 200, 20),
    "purple": (140, 50, 200), "orange": (245, 130, 20), "pink": (240, 100, 180), "teal": (20, 160, 160),
}  # fmt: skip
SHAPES = ("circle", "square", "triangle", "diamond", "cross", "star", "ring", "bar")
WORDS = (
    "plum", "cedar", "maple", "quartz", "harbour", "violet", "copper", "falcon", "meadow", "orbit", "pepper", "saffron",
    "tundra", "willow", "zephyr", "amber", "basil", "cobalt", "delta", "ember", "fjord", "garnet", "hazel", "indigo",
    "juniper", "kestrel", "lagoon", "marble", "nectar", "onyx", "pebble", "quill", "raven", "sorrel", "thistle", "umber",
)  # fmt: skip
THEMES = {
    "light": {"bg": (250, 250, 250), "bar": (232, 232, 236), "line": (200, 200, 206), "text": (20, 20, 24),
              "soft": (110, 110, 120), "panel": (255, 255, 255), "accent": (0, 103, 192)},
    "dark": {"bg": (32, 32, 36), "bar": (44, 44, 50), "line": (70, 70, 78), "text": (235, 235, 240),
             "soft": (150, 150, 160), "panel": (40, 40, 44), "accent": (96, 170, 255)},
}  # fmt: skip


@dataclass(frozen=True)
class Item:
    rect: Rect  # window pixels
    kind: str  # icon, row or button
    order: str = ""  # what a user would say to get it pressed; empty: not asked for


@dataclass
class Scene:
    name: str
    image: Image.Image
    items: list[Item] = field(default_factory=list)

    @property
    def asked(self) -> list[Item]:
        return [item for item in self.items if item.order]


class _Pen:
    """Drawing in logical pixels, scaled like a display at 100% or 150%."""

    def __init__(self, width: int, height: int, theme: str, scale: float) -> None:
        self.t, self.s = THEMES[theme], scale
        self.image = Image.new("RGB", (width, height), self.t["bg"])
        self.d = ImageDraw.Draw(self.image)
        self.fonts: dict[int, ImageFont.FreeTypeFont] = {}
        self.items: list[Item] = []

    def px(self, value: float) -> int:
        return round(value * self.s)

    def font(self, size: int) -> ImageFont.FreeTypeFont:
        size = self.px(size)
        if size not in self.fonts:
            self.fonts[size] = ImageFont.load_default(size)  # type: ignore[assignment]
        return self.fonts[size]

    def text(self, x: int, y: int, words: str, size: int = 12, colour: tuple[int, int, int] | None = None) -> int:
        """Draws text with its top left at x, y, and returns its width."""
        font = self.font(size)
        self.d.text((x, y), words, fill=colour or self.t["text"], font=font)
        return round(self.d.textlength(words, font=font))

    def box(self, rect: Rect, fill: tuple[int, int, int], outline: tuple[int, int, int] | None = None) -> None:
        self.d.rectangle((rect.x, rect.y, rect.x + rect.w - 1, rect.y + rect.h - 1), fill=fill, outline=outline)

    def add(self, rect: Rect, kind: str, order: str = "") -> Item:
        item = Item(rect, kind, order)
        self.items.append(item)
        return item

    def title_bar(self, title: str, ask: bool) -> int:
        """Title, and minimise, maximise and close buttons. Returns its height."""
        h, w = self.px(32), self.image.width
        self.box(Rect(0, 0, w, h), self.t["bar"])
        self.text(self.px(12), self.px(8), title, 12)
        bw = self.px(46)
        for i, name in enumerate(("minimise", "maximise", "close")):
            rect = Rect(w - bw * (3 - i), 0, bw, h)
            cx, cy, r = rect.x + bw // 2, h // 2, self.px(5)
            if name == "minimise":
                self.d.line((cx - r, cy, cx + r, cy), fill=self.t["text"], width=max(1, self.px(1)))
            elif name == "maximise":
                self.d.rectangle((cx - r, cy - r, cx + r, cy + r), outline=self.t["text"], width=max(1, self.px(1)))
            else:
                self.d.line((cx - r, cy - r, cx + r, cy + r), fill=self.t["text"], width=max(1, self.px(1)))
                self.d.line((cx - r, cy + r, cx + r, cy - r), fill=self.t["text"], width=max(1, self.px(1)))
            self.add(rect, "button", "click the minimise button in the title bar" if ask and name == "minimise" else "")
        return h

    def icon(self, rect: Rect, shape: str, colour: str) -> None:
        c, pad = COLOURS[colour], max(2, rect.w // 8)
        x0, y0, x1, y1 = rect.x + pad, rect.y + pad, rect.x + rect.w - 1 - pad, rect.y + rect.h - 1 - pad
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        stroke = max(2, rect.w // 6)
        if shape == "circle":
            self.d.ellipse((x0, y0, x1, y1), fill=c)
        elif shape == "square":
            self.d.rectangle((x0, y0, x1, y1), fill=c)
        elif shape == "triangle":
            self.d.polygon([(mx, y0), (x1, y1), (x0, y1)], fill=c)
        elif shape == "diamond":
            self.d.polygon([(mx, y0), (x1, my), (mx, y1), (x0, my)], fill=c)
        elif shape == "cross":
            self.d.line((x0, y0, x1, y1), fill=c, width=stroke)
            self.d.line((x0, y1, x1, y0), fill=c, width=stroke)
        elif shape == "star":
            import math

            points = []
            for k in range(10):
                radius = (x1 - x0) / 2 if k % 2 == 0 else (x1 - x0) / 5
                angle = -math.pi / 2 + k * math.pi / 5
                points.append((mx + radius * math.cos(angle), my + radius * math.sin(angle)))
            self.d.polygon(points, fill=c)
        elif shape == "ring":
            self.d.ellipse((x0, y0, x1, y1), outline=c, width=stroke)
        else:  # bar
            self.d.rectangle((x0, my - stroke, x1, my + stroke), fill=c)

    def filler(self, area: Rect, rng: random.Random, lines: int) -> None:
        """Body text that is not clickable, so the picture is not empty around the targets."""
        y = area.y + self.px(10)
        for _ in range(lines):
            if y > area.y + area.h - self.px(20):
                break
            words = " ".join(rng.choice(WORDS) for _ in range(rng.randint(4, 12)))
            self.text(area.x + self.px(14), y, words, 11, self.t["soft"])
            y += self.px(20)


def _pairs(rng: random.Random, n: int) -> list[tuple[str, str]]:
    pairs = [(c, s) for c in COLOURS for s in SHAPES]
    rng.shuffle(pairs)
    chosen: list[tuple[str, str]] = []
    for colour, shape in pairs:  # no two icons share a colour, so "the red one" has one answer
        if all(colour != c for c, _ in chosen):
            chosen.append((colour, shape))
        if len(chosen) == n:
            break
    return chosen


def toolbar(rng: random.Random, size: tuple[int, int], theme: str, scale: float, icon: int) -> Scene:
    p = _Pen(*size, theme, scale)
    top = p.title_bar("Report - Editor", rng.random() < 0.3)
    menus = ("File", "Edit", "View", "Insert", "Format", "Tools", "Help")
    x, mh = p.px(8), p.px(24)
    asked_menu = rng.choice(menus[1:])
    for name in menus:
        w = p.text(x + p.px(8), top + p.px(5), name, 12) + p.px(16)
        p.add(Rect(x, top, w, mh), "row", f"open the {name} menu" if name == asked_menu else "")
        x += w
    top += mh
    th = p.px(icon + 12)
    p.box(Rect(0, top, p.image.width, th), p.t["bar"])
    side, gap, x = p.px(icon), p.px(6), p.px(8)
    pairs = _pairs(rng, 8)
    asked = set(rng.sample(range(len(pairs)), 2))
    for i, (colour, shape) in enumerate(pairs):
        rect = Rect(x, top + p.px(6), side, side)
        p.icon(rect, shape, colour)
        p.add(rect, "icon", f"click the {colour} {shape} icon in the toolbar" if i in asked else "")
        x += side + gap
        if i % 3 == 2:
            p.d.line((x, top + p.px(6), x, top + th - p.px(6)), fill=p.t["line"])
            x += gap
    top += th
    p.filler(Rect(0, top, p.image.width, p.image.height - top - p.px(24)), rng, 60)
    sb = p.image.height - p.px(24)
    p.box(Rect(0, sb, p.image.width, p.px(24)), p.t["bar"])
    zw = p.text(p.image.width - p.px(90), sb + p.px(5), "Zoom 100%", 11) + p.px(12)
    p.add(Rect(p.image.width - p.px(96), sb, zw, p.px(24)), "row", "click the zoom level in the status bar")
    return Scene("toolbar", p.image, p.items)


def grid(rng: random.Random, size: tuple[int, int], theme: str, scale: float) -> Scene:
    p = _Pen(*size, theme, scale)
    top = p.title_bar("Budget - Sheets", rng.random() < 0.3)
    cw, ch, left = p.px(72), p.px(20), p.px(40)
    top += p.px(30)
    cols = min(26, (p.image.width - left) // cw)
    rows = (p.image.height - top - ch) // ch
    words = list(WORDS) * 40
    rng.shuffle(words)
    seen: dict[str, int] = {}
    cells: list[tuple[Rect, str]] = []
    for c in range(cols):
        x = left + c * cw
        p.box(Rect(x, top, cw, ch), p.t["bar"], p.t["line"])
        p.text(x + cw // 2 - p.px(4), top + p.px(4), chr(65 + c), 11)
    for r in range(rows):
        y = top + ch + r * ch
        p.box(Rect(0, y, left, ch), p.t["bar"], p.t["line"])
        p.text(p.px(6), y + p.px(4), str(r + 1), 11)
        for c in range(cols):
            rect = Rect(left + c * cw, y, cw, ch)
            p.box(rect, p.t["panel"], p.t["line"])
            if rng.random() < 0.55:
                word = words.pop()
                seen[word] = seen.get(word, 0) + 1
                p.text(rect.x + p.px(4), y + p.px(4), word, 11)
                cells.append((rect, word))
    unique = [i for i, (_, word) in enumerate(cells) if seen[word] == 1]
    asked = set(rng.sample(unique, min(3, len(unique))))
    for i, (rect, word) in enumerate(cells):
        p.add(rect, "row", f"click the cell that says {word}" if i in asked else "")
    return Scene("grid", p.image, p.items)


def dialog(rng: random.Random, size: tuple[int, int], theme: str, scale: float) -> Scene:
    p = _Pen(*size, theme, scale)
    top = p.title_bar("Photos", rng.random() < 0.3)
    p.filler(Rect(0, top, p.image.width, p.image.height - top), rng, 80)
    w, h = p.px(440), p.px(250)
    box = Rect((p.image.width - w) // 2, (p.image.height - h) // 2, w, h)
    p.box(box, p.t["panel"], p.t["line"])
    p.text(box.x + p.px(16), box.y + p.px(12), "Print settings", 14)
    y = box.y + p.px(48)
    asked = rng.sample(["colour", "landscape", "cancel", "apply", "help"], 3)
    tick = p.px(16)
    p.d.rectangle((box.x + p.px(16), y, box.x + p.px(16) + tick, y + tick), outline=p.t["text"], width=max(1, p.px(1)))
    lw = p.text(box.x + p.px(40), y + p.px(1), "Use colour", 12)
    p.add(Rect(box.x + p.px(16), y, p.px(24) + lw, tick), "row", "tick the Use colour box" if "colour" in asked else "")
    y += p.px(36)
    for name in ("Portrait", "Landscape"):
        p.d.ellipse((box.x + p.px(16), y, box.x + p.px(16) + tick, y + tick), outline=p.t["text"], width=max(1, p.px(1)))
        lw = p.text(box.x + p.px(40), y + p.px(1), name, 12)
        order = "choose Landscape" if name == "Landscape" and "landscape" in asked else ""
        p.add(Rect(box.x + p.px(16), y, p.px(24) + lw, tick), "row", order)
        y += p.px(28)
    hx = box.x + p.px(16)
    p.d.ellipse((hx, box.y + h - p.px(36), hx + p.px(20), box.y + h - p.px(16)), outline=p.t["accent"], width=max(1, p.px(2)))
    p.text(hx + p.px(7), box.y + h - p.px(34), "?", 12, p.t["accent"])
    p.add(Rect(hx, box.y + h - p.px(36), p.px(20), p.px(20)), "icon", "click the help icon in the dialog" if "help" in asked else "")
    bw, bh = p.px(88), p.px(30)
    for i, name in enumerate(("Apply", "Cancel")):
        rect = Rect(box.x + w - (bw + p.px(12)) * (2 - i), box.y + h - bh - p.px(12), bw, bh)
        p.box(rect, p.t["bar"], p.t["line"])
        p.text(rect.x + p.px(20), rect.y + p.px(8), name, 12)
        p.add(rect, "button", f"click {name}" if name.casefold() in asked else "")
    return Scene("dialog", p.image, p.items)


def settings(rng: random.Random, size: tuple[int, int], theme: str, scale: float) -> Scene:
    p = _Pen(*size, theme, scale)
    top = p.title_bar("Settings", rng.random() < 0.3)
    nav = ("System", "Bluetooth", "Network", "Display", "Sound", "Privacy", "Updates", "Accounts")
    nw, nh = p.px(180), p.px(36)
    asked_nav = rng.choice(nav[1:])
    for i, name in enumerate(nav):
        rect = Rect(p.px(8), top + p.px(12) + i * nh, nw, nh - p.px(4))
        p.text(rect.x + p.px(12), rect.y + p.px(9), name, 12)
        p.add(rect, "button", f"click {name} in the side list" if name == asked_nav else "")
    rows = ("Night light", "Battery saver", "Location", "Auto rotate", "Hotspot", "Focus assist", "Captions", "Sticky keys")
    rows = rows[: max(3, (p.image.height - top - p.px(40)) // p.px(56))]
    asked = rng.sample(range(len(rows)), 2)
    info = rng.choice([i for i in range(len(rows)) if i not in asked])
    x0, right = nw + p.px(32), p.image.width - p.px(24)
    for i, name in enumerate(rows):
        y = top + p.px(16) + i * p.px(56)
        p.box(Rect(x0, y, right - x0, p.px(48)), p.t["panel"], p.t["line"])
        lw = p.text(x0 + p.px(16), y + p.px(16), name, 12)
        ix = x0 + p.px(24) + lw
        p.d.ellipse((ix, y + p.px(16), ix + p.px(16), y + p.px(32)), outline=p.t["soft"], width=max(1, p.px(1)))
        p.text(ix + p.px(6), y + p.px(17), "i", 10, p.t["soft"])
        p.add(Rect(ix, y + p.px(16), p.px(16), p.px(16)), "icon", f"click the info icon next to {name}" if i == info else "")
        sw = Rect(right - p.px(64), y + p.px(14), p.px(40), p.px(20))
        on = rng.random() < 0.5 and i not in asked
        p.d.rounded_rectangle((sw.x, sw.y, sw.x + sw.w, sw.y + sw.h), radius=sw.h // 2,
                              fill=p.t["accent"] if on else None, outline=p.t["soft"], width=max(1, p.px(1)))  # fmt: skip
        knob = sw.x + sw.w - sw.h if on else sw.x
        p.d.ellipse((knob + p.px(4), sw.y + p.px(4), knob + sw.h - p.px(4), sw.y + sw.h - p.px(4)), fill=p.t["text"])
        p.add(sw, "row", f"turn on the switch for {name}" if i in asked else "")
    return Scene("settings", p.image, p.items)


def palette(rng: random.Random, size: tuple[int, int], theme: str, scale: float) -> Scene:
    p = _Pen(*size, theme, scale)
    top = p.title_bar("Sketch", rng.random() < 0.3)
    tool, gap = p.px(24), p.px(6)
    pairs = _pairs(rng, 8)
    asked = set(rng.sample(range(8), 2))
    for i, (colour, shape) in enumerate(pairs):
        rect = Rect(p.px(8) + (i % 2) * (tool + gap), top + p.px(12) + (i // 2) * (tool + gap), tool, tool)
        p.icon(rect, shape, colour)
        p.add(rect, "icon", f"click the {colour} {shape} tool" if i in asked else "")
    canvas = Rect(p.px(80), top + p.px(12), p.image.width - p.px(96), p.image.height - top - p.px(60))
    p.box(canvas, (255, 255, 255), p.t["line"])
    sw = p.px(16)
    names = list(COLOURS)
    rng.shuffle(names)
    asked_swatch = rng.choice(names)
    for i, name in enumerate(names):
        rect = Rect(canvas.x + i * (sw + p.px(4)), canvas.y + canvas.h + p.px(14), sw, sw)
        p.box(rect, COLOURS[name], p.t["line"])
        p.add(rect, "icon", f"pick the {name} colour swatch" if name == asked_swatch else "")
    return Scene("palette", p.image, p.items)


# name, builder, theme, scale, window size. Wide and tall windows, 100% and 150%, light and dark.
PLAN = (
    ("toolbar", "light", 1.0, (1280, 800), 16), ("toolbar", "dark", 1.5, (1920, 1200), 16),
    ("toolbar", "light", 1.0, (2560, 1080), 24), ("toolbar", "dark", 1.0, (1024, 768), 24),
    ("grid", "light", 1.0, (1280, 800), 0), ("grid", "dark", 1.5, (1920, 1080), 0), ("grid", "light", 1.0, (1920, 1080), 0),
    ("dialog", "light", 1.0, (1280, 800), 0), ("dialog", "dark", 1.5, (1600, 1000), 0), ("dialog", "light", 1.0, (2560, 1440), 0),
    ("settings", "light", 1.0, (800, 1400), 0), ("settings", "dark", 1.5, (1000, 1600), 0),
    ("settings", "light", 1.0, (1280, 800), 0),
    ("palette", "light", 1.0, (1280, 800), 0), ("palette", "dark", 1.5, (1920, 1080), 0),
    ("palette", "dark", 1.0, (2560, 1080), 0),
)  # fmt: skip


def scenes(seed: int = 7) -> list[Scene]:
    rng = random.Random(seed)
    out = []
    for name, theme, scale, size, icon in PLAN:
        if name == "toolbar":
            scene = toolbar(rng, size, theme, scale, icon)
        else:
            scene = {"grid": grid, "dialog": dialog, "settings": settings, "palette": palette}[name](rng, size, theme, scale)
        scene.name = f"{name}-{theme}-{int(scale * 100)}-{size[0]}x{size[1]}"
        out.append(scene)
    return out
