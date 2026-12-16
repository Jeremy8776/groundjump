"""Films the README's demo. Run on Windows from the repository: `uv run python docs/art/demo.py`.

The window in it is a drawing and the order is a script, but the bubble, its words and the green
pointer are the overlay's own classes. They get a clock, a cursor and a screen that exist only here,
so nothing is opened and the film comes out the same every time. Needs ffmpeg and the Figtree font.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFilter
from stills import HERE, INK, WHITE, font

from groundjump.overlay import bubble, pointer
from groundjump.overlay.character import speech, words

SIZE, SCALE, RATE = (1200, 700), 1.7, 25
SECONDS = 13.0
GROUND, LINE, GREY = (153, 246, 228), (214, 222, 226), (110, 124, 132)
NAME, KEYS = "Groundjump", {"talk": "f9", "approve": "ctrl+alt+y", "deny": "ctrl+alt+n"}

# the window, and the middle of what is in it
WINDOW = (70, 50, 900, 620)
FIELDS = {"To": 168, "Subject": 244, "Message": 320}
SEND = (110, 540, 160, 64)

ORDER = "Write Andrew an email about lunch on Friday and send it"
QUESTION = 'OK to press button "Send" (in "New message")?'
# when, what: the same events that the engine sends to the overlay
SCRIPT = (
    (0.5, "state", "listening", ""),
    (0.9, "heard", "Write Andrew an email"),
    (1.6, "heard", ORDER),
    (2.9, "state", "thinking", ""),
    (3.7, "state", "acting", "Type into To"),
    (3.7, "go", (800, 168), "left"),
    (4.1, "fill", "To", "Andrew"),
    (4.5, "state", "acting", "Type into Subject"),
    (4.5, "go", (800, 244), "left"),
    (4.9, "fill", "Subject", "Lunch on Friday"),
    (5.3, "state", "acting", "Type into Message"),
    (5.3, "go", (800, 341), "left"),
    (5.7, "fill", "Message", "Hi Andrew,\nare you free for lunch on Friday?"),
    (6.3, "state", "confirm", QUESTION),
    (8.8, "state", "acting", ""),
    (8.8, "heard", "Yes"),
    (9.5, "state", "acting", "Press Send"),
    (9.5, "go", (190, 572), "left"),
    (9.9, "send",),
    (10.4, "state", "idle", "Sent to Andrew."),
    (10.4, "rest",),
)  # fmt: skip


class Stage:
    """Stands in for Windows: the clock, the cursor, the screen, and the sprites on it."""

    def __init__(self) -> None:
        self.now, self.sprites = 0.0, []

    def sprite(self, *_: object) -> Sprite:
        self.sprites.append(Sprite())
        return self.sprites[-1]

    def cursor(self) -> SimpleNamespace:
        return SimpleNamespace(x=430, y=396, shown=True, held=False)


class Sprite:
    def __init__(self) -> None:
        self.image, self.at, self.alpha = None, (0, 0), 0.0

    def load(self, image: Image.Image) -> Image.Image:
        return image

    def show(self, image: Image.Image, x: int, y: int, alpha: float = 1.0) -> None:
        self.image, self.at, self.alpha = image, (x, y), alpha

    draw = show

    def move(self, x: int, y: int, alpha: float = 1.0) -> None:
        self.at, self.alpha = (x, y), alpha

    def hide(self) -> None:
        self.alpha = 0.0

    def onto(self, frame: Image.Image) -> None:
        if not self.image or self.alpha <= 0:
            return
        image = self.image.convert("RGBA")
        image.putalpha(image.getchannel("A").point([round(n * self.alpha) for n in range(256)]))
        layer = Image.new("RGBA", frame.size, (0, 0, 0, 0))
        layer.paste(image, (round(self.at[0]), round(self.at[1])))
        frame.alpha_composite(layer)


def window(filled: dict[str, str], sent: bool) -> Image.Image:
    """A made-up mail window. It is nobody's real app."""
    image = Image.new("RGBA", SIZE, GROUND)
    x, y, wide, high = WINDOW
    shade = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    ImageDraw.Draw(shade).rounded_rectangle([x, y + 10, x + wide, y + high + 10], 22, fill=(*INK, 70))
    image.alpha_composite(shade.filter(ImageFilter.GaussianBlur(14)))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([x, y, x + wide, y + high], 22, fill=WHITE)
    draw.rounded_rectangle([x, y, x + wide, y + 70], 22, fill=INK, corners=(True, True, False, False))
    draw.text((x + 40, y + 35), "New message", font=font(28, 700), fill=WHITE, anchor="lm")
    if sent:
        draw.text((x + 40, 168), "Message sent", font=font(40, 800), fill=INK, anchor="lm")
        return image
    for name, middle in FIELDS.items():
        draw.text((x + 40, middle), name, font=font(26, 500), fill=GREY, anchor="lm")
        if name != "Message":
            draw.line([x + 40, middle + 38, x + wide - 40, middle + 38], fill=LINE, width=2)
        for n, row in enumerate(filled.get(name, "").split("\n")):
            draw.text((x + 180, middle + n * 42), row, font=font(28, 600), fill=INK, anchor="lm")
    left, top, w, h = SEND
    draw.rounded_rectangle([left, top, left + w, top + h], 32, fill=INK)
    draw.text((left + w / 2, top + h / 2), "Send", font=font(28, 700), fill=WHITE, anchor="mm")
    return image


def arrow(image: Image.Image, x: float, y: float) -> None:
    """The user's own mouse, which nobody moves."""
    shape = [(0, 0), (0, 17), (4, 13.2), (6.8, 19.6), (9.4, 18.4), (6.7, 12.2), (12.2, 12.2)]
    fine = 4
    layer = Image.new("RGBA", (30 * fine, 40 * fine), (0, 0, 0, 0))
    points = [((px * SCALE + 3) * fine, (py * SCALE + 3) * fine) for px, py in shape]
    ImageDraw.Draw(layer).polygon(points, fill=WHITE, outline=(0, 0, 0), width=round(1.6 * fine))
    image.alpha_composite(layer.resize((30, 40), Image.Resampling.LANCZOS), (round(x) - 3, round(y) - 3))


def film(folder: Path) -> None:
    stage = Stage()
    clock = SimpleNamespace(perf_counter=lambda: stage.now)
    bubble.time = pointer.time = clock
    bubble.Sprite = pointer.Sprite = stage.sprite
    screen = (-1000, -600, 3200, 1900)  # the film shows a part of it
    bubble.native = SimpleNamespace(
        cursor=stage.cursor, animations_on=lambda: True, screen_of=lambda *_: screen
    )
    drop = bubble.Bubble(None, SCALE)
    drop.avoid = [SEND]  # as in the app, its words stay off the button they are about
    drop.character._rng.seed(4)  # the same blinks every time
    dart = pointer.Pointer(None, SCALE, drop.middle)
    events, filled, sent = list(SCRIPT), {}, False
    state, text, message, yours = "idle", "", "", False

    for n in range(round(SECONDS * RATE)):
        stage.now = n / RATE
        while events and events[0][0] <= stage.now:
            _, kind, *rest = events.pop(0)
            if kind == "state":
                state, text = rest
                message, yours = (text, False) if state == "idle" else ("", False)
            elif kind == "heard":
                message, yours = rest[0], True
            elif kind == "go":
                dart.go(*rest[0], rest[1])
            elif kind == "fill":
                filled[rest[0]] = rest[1]
            elif kind == "send":
                sent = True
            elif kind == "rest":
                dart.rest()
        mood, title, detail = words(state, text, message, "open", NAME, KEYS)
        shown = speech(mood, title, detail, message=bool(message), hint=False, card=None, yours=yours)
        drop.say(state, shown)
        drop.tick(dart.place)
        dart.tick(drop.middle)
        frame = window(filled, sent)
        at = stage.cursor()
        arrow(frame, at.x, at.y)
        for sprite in stage.sprites:
            sprite.onto(frame)
        frame.convert("RGB").save(folder / f"{n:04}.png", compress_level=1)


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        film(Path(folder))
        tones = "split[a][b];[a]palettegen=max_colors=160:stats_mode=full[p];[b][p]paletteuse=dither=none:diff_mode=rectangle"
        command = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(RATE), "-i", f"{folder}/%04d.png"]
        subprocess.run([*command, "-vf", tones, "-loop", "0", str(HERE / "demo.gif")], check=True)


if __name__ == "__main__":
    main()
