"""Draws the still pictures of the README. Run from the repository: `uv run python docs/art/stills.py`.

The droplet is not redrawn here: every one comes out of the overlay's own `droplet.picture`, so the
pictures cannot drift away from what is on the screen. Needs the free Figtree font to be installed.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from groundjump.overlay.character import STATES, Look, rgb
from groundjump.overlay.droplet import INK, picture

HERE = Path(__file__).parent
YELLOW, WHITE = (250, 204, 21), (255, 255, 255)  # the yellow of the app's own notes
_FONTS = Path.home() / "AppData/Local/Microsoft/Windows/Fonts"
UP, RIGHT_UP = -math.pi / 2, -math.pi / 4


def font(size: int, weight: int = 600) -> ImageFont.FreeTypeFont:
    name = "Figtree-VariableFont_wght.ttf"
    try:
        face = ImageFont.truetype(name, size)
    except OSError:
        face = ImageFont.truetype(_FONTS / name, size)
    face.set_variation_by_axes([weight])
    return face


def droplet(scale: float, mood: str = "acting", **look) -> Image.Image:
    """One droplet in the colour of `mood`, with its middle in the middle of the picture."""
    return picture(
        Look(**{"colour": rgb(STATES[mood][0]), "tip": RIGHT_UP, **look}), round(62 * scale), scale
    )


def put(image: Image.Image, sprite: Image.Image, x: float, y: float) -> None:
    image.alpha_composite(sprite, (round(x - sprite.width / 2), round(y - sprite.height / 2)))


# ---------------------------------------------------------------- the banner


def banner() -> None:
    """The droplet is the dot of the j, and it has just jumped off."""
    wide, high, ground = 1600, 600, 446
    image = Image.new("RGBA", (wide, high), YELLOW)
    ImageDraw.Draw(image).rectangle([0, ground, wide, high], fill=INK)

    face = font(258, 900)
    left = round((wide - face.getlength("Groundjump")) / 2)
    letters = Image.new("L", (wide, high), 0)
    ImageDraw.Draw(letters).text((left, ground), "Groundjump", font=face, fill=255, anchor="ls")
    start = left + face.getlength("Ground")
    middle = _drop_the_dot(letters, round(start), round(start + face.getlength("j")))
    _level(letters, ground)
    # dark letters above the ground, yellow ones below it
    tone = Image.new("RGBA", (wide, high), INK)
    ImageDraw.Draw(tone).rectangle([0, ground, wide, high], fill=YELLOW)
    image.paste(tone, (0, 0), letters)

    put(image, droplet(3.3, stretch=0.7, angle=UP, tip=UP, look=(0.0, -0.6), eyes=1.15), middle, 116)
    line = "Talk to your computer. It works the app in front of you."
    ImageDraw.Draw(image).text((left + 14, 522), line, font=font(38), fill=WHITE, anchor="lm")
    image.convert("RGB").save(HERE / "banner.png", optimize=True)


def _level(letters: Image.Image, ground: int) -> None:
    """Round letters hang a little below the line. Only those that really go on down may cross it."""
    deep = letters.crop((0, ground + 10, letters.width, letters.height))
    for x in range(letters.width):
        if not deep.crop((x, 0, x + 1, deep.height)).getbbox():
            letters.paste(0, (x, ground, x + 1, letters.height))


def _drop_the_dot(letters: Image.Image, left: int, right: int) -> float:
    """Takes the dot off the j between `left` and `right`. Returns the middle of its stem."""
    column = letters.crop((left, 0, right, letters.height))
    rows = [column.crop((0, y, column.width, y + 1)).getbbox() for y in range(column.height)]
    top = next(y for y, used in enumerate(rows) if used)
    gap = next(y for y in range(top, len(rows)) if not rows[y])
    letters.paste(0, (left, 0, right, gap))
    stem = next(used for used in rows[gap:] if used)
    return left + (stem[0] + stem[2]) / 2


# ----------------------------------------------------------------- the moods

MOODS = {
    "ready": ("idle", {}),
    "listening": ("listening", {"size": 1.12, "eyes": 1.2, "wobble": 0.03, "phase": 2.0}),
    "thinking": ("thinking", {"look": (0.5, -0.75), "wobble": 0.055, "phase": 1.0}),
    "working": ("acting", {"look": (0.8, -0.5)}),
    "asking": ("confirm", {"eyes": 1.25}),
    "done": ("telling", {"smile": True}),
    "problem": ("error", {"eyes": 0.7}),
    "stopped": ("stopped", {"size": 0.82, "eyes": 0.5, "look": (0.0, 0.8)}),
    "muted": ("muted", {"size": 0.8, "eyes": 0.6}),
    "asleep": ("idle", {"size": 0.62, "eyes": 0.0}),
}


def moods() -> None:
    for name, (state, look) in MOODS.items():
        sprite = droplet(3.0, state, **look)
        edge = (sprite.width - 168) // 2
        sprite.crop((edge, edge, edge + 168, edge + 168)).save(HERE / f"mood-{name}.png", optimize=True)


# -------------------------------------------------------- the way of an order


def path() -> None:
    """What happens between your words and the press of a button."""
    wide, high, fine = 1600, 900, 2  # drawn larger, then shrunk, for smooth edges
    image = Image.new("RGBA", (wide * fine, high * fine), YELLOW)
    draw = ImageDraw.Draw(image)
    big, small = font(46 * fine, 800), font(36 * fine, 500)

    def write(
        x: float, y: float, words: str, face: ImageFont.FreeTypeFont, ink: tuple[int, int, int]
    ) -> None:
        draw.text((x * fine, y * fine), words, font=face, fill=ink, anchor="lm")

    def box(x: int, y: int, w: int, h: int, title: str, detail: str, dark: bool = False) -> None:
        edges = [part * fine for part in (x, y, x + w, y + h)]
        draw.rounded_rectangle(edges, 34 * fine, fill=INK if dark else WHITE)
        write(x + 40, y + h / 2 - 27, title, big, WHITE if dark else INK)
        write(x + 40, y + h / 2 + 29, detail, small, WHITE if dark else INK)

    def line(*points: tuple[int, int]) -> None:
        (x0, y0), (x, y) = points[-2:]
        a = math.atan2(y - y0, x - x0)
        end = x - 12 * math.cos(a), y - 12 * math.sin(a)  # the line stops inside the arrow head
        draw.line(
            [(px * fine, py * fine) for px, py in (*points[:-1], end)],
            fill=INK,
            width=8 * fine,
            joint="curve",
        )
        wings = [(x - 26 * math.cos(a + t), y - 26 * math.sin(a + t)) for t in (0.5, -0.5)]
        draw.polygon([(px * fine, py * fine) for px, py in ((x, y), *wings)], fill=INK)

    box(60, 70, 640, 150, "You give an order", "by voice, or typed")
    box(900, 70, 640, 150, "It reads the window", "names of buttons and fields")
    line((700, 145), (892, 145))
    line((1060, 220), (1060, 262), (380, 262), (380, 302))
    line((1220, 220), (1220, 302))
    box(60, 310, 640, 150, "A simple order", "runs at once, no model")
    box(900, 310, 640, 150, "Anything else", "your model picks the steps")
    line((380, 460), (380, 542))
    line((1220, 460), (1220, 542))
    box(
        60, 550, 1480, 130, "Safety check before every action", "plain code, it never asks a model", dark=True
    )
    ends = (
        ("acting", {}, "Does it"),
        ("confirm", {"eyes": 1.25}, "Asks you first"),
        ("error", {"eyes": 0.7}, "Refuses"),
    )
    for x, (mood, look, words) in zip((130, 620, 1190), ends, strict=True):
        line((x, 680), (x, 738))
        put(image, droplet(2.2 * fine, mood, tip=UP, **look), x * fine, 800 * fine)
        write(x + 62, 800, words, big, INK)
    image = image.resize((wide, high), Image.Resampling.LANCZOS)
    image.convert("RGB").save(HERE / "path.png", optimize=True)


if __name__ == "__main__":
    banner()
    moods()
    path()
