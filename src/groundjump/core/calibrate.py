"""Finds how a model points, from a few synthetic pictures whose answer is known.

Each picture is a plain window with one red circle somewhere off its diagonal. The pictures
differ in width and height, and none is 1000 pixels across, so "pixels", "0 to 1000" and
swapped axes each predict different numbers. The model is asked exactly as the engine asks
it: the real system prompt, the picture encoded by core/picture, the reply parsed by
ActionStream. The result is a `Convention` for core/pointing, or None when the answers fit
no convention, in which case clicking by sight should stay off for that model.

Nothing here knows which model it is talking to.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

from PIL import Image, ImageDraw

from ..models.base import Model, Picture, ReplyCut, Request
from . import pointing
from .actions import Action, ActionStream
from .picture import encode
from .prompt import system_prompt, user_prompt

# picture size, and where the circle's centre is as fractions of it
LAYOUT = (((1280, 720), (0.72, 0.30)), ((720, 1100), (0.25, 0.80)), ((1500, 640), (0.15, 0.62)), ((900, 900), (0.84, 0.58)))
ORDER = "click the red circle"
# Calibration measures how a model points, not whether it chooses to, so it is told to point.
NOTE = "Nothing in this window is in the list. Point at it in the picture with click_at."
MARKER = "c4l1b"


@dataclass
class Calibration:
    convention: pointing.Convention | None
    error: float  # median miss of that convention, as a fraction of the picture's diagonal
    seconds: float  # wall time of the whole calibration
    samples: list[pointing.Sample] = field(default_factory=list)


def picture(size: tuple[int, int], at: tuple[float, float]) -> Image.Image:
    image = Image.new("RGB", size, (245, 245, 245))
    draw = ImageDraw.Draw(image)
    w, h = size
    draw.rectangle((0, 0, w - 1, 31), fill=(225, 225, 230))
    for gx in range(0, w, 80):
        draw.line((gx, 32, gx, h), fill=(232, 232, 232))
    radius = max(12, min(w, h) // 30)
    cx, cy = at[0] * w, at[1] * h
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(220, 30, 30))
    return image


def screen_text(title: str) -> str:
    """What the engine shows a model for a window that exposes no elements."""
    return f'window "{title}" app=unknown'


async def ask_point(model: Model, system: str, order: str, pic: Picture, notes: list[str] | None = None) -> tuple[Action | None, float, str]:
    """The first click_at of the model's reply, how long it took to arrive, and the reply so far."""
    user = user_prompt(
        goals=[order], earlier=[], history=[], screen=screen_text("Window"), marker=MARKER,
        notes=["A picture of the window is attached.", *(notes or [])],
    )  # fmt: skip
    parser, text, start = ActionStream(), [], time.perf_counter()
    stream = model.stream(Request(system=system, user=user, picture=pic, max_tokens=200))
    try:
        async for chunk in stream:
            text.append(chunk)
            for item in parser.feed(chunk):
                if isinstance(item, Action) and item.do == "click_at":
                    return item, time.perf_counter() - start, "".join(text)
    except ReplyCut:
        pass  # it went on without pointing, which is an answer too
    finally:
        await stream.aclose()  # type: ignore[attr-defined]
    return None, time.perf_counter() - start, "".join(text)


async def calibrate(model: Model, os_name: str, told: str = "") -> Calibration:
    """Asks the model about each calibration picture and returns the convention that fits.
    `told`: the coordinate line the system prompt uses, as in ModelCaps.coordinates."""
    caps = replace(model.caps, coordinates=told) if told else model.caps
    system = system_prompt(caps, [], os_name)
    start, samples = time.perf_counter(), []
    for size, at in LAYOUT:
        pic = encode(picture(size, at), caps)
        action, _, _ = await ask_point(model, system, ORDER, pic, [NOTE])
        if action is not None and action.x is not None and action.y is not None:
            samples.append(pointing.Sample(action.x, action.y, pic.width, pic.height, *at))
    convention = pointing.guess(samples) if len(samples) >= 3 else None
    best = pointing.error(samples, convention) if convention else float("inf")
    return Calibration(convention, best, time.perf_counter() - start, samples)
