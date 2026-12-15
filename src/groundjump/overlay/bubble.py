"""The bubble beside the user's cursor: a droplet with eyes, and the words it has to say.

It puts the pure parts together (`Follow` for the place, `Character` for the behaviour) and draws
them in two small windows that let every click through. It can stand in for `Card`.
"""

from __future__ import annotations

import re
import time
import tkinter as tk
from dataclasses import replace

from . import native
from .character import BUSY, Character, Look, Speech
from .droplet import HALF, picture
from .follow import Follow, Point, Spot, Spring, speech_box
from .layout import Box, inside
from .native import Sprite
from .speech import Page

_NUMBER = re.compile(r"\d+")
BORROWED_SECONDS = 0.7  # a scroll or drag by Groundjump itself is over by then


class Bubble:
    def __init__(self, root: tk.Misc, scale: float) -> None:
        self.root, self.scale, self.half = root, scale, round(HALF * scale)
        self.text, self.size, self._until = "", Speech.size, 0.0  # the answer card. The size is for all words
        self.box: Box | None = None  # where the words stand, while they stand still
        self.avoid: list[Box] = []
        at = native.cursor()
        self._cursor: Point = (at.x, at.y) if at else (0, 0)
        self.follow = Follow(self._cursor, scale)
        self.middle: Point = self.follow.step(0, 0, self._cursor, self._screen).middle
        self.character = Character(lively=native.animations_on())
        self._words, self._body = Sprite(root), Sprite(root)
        self._speech: Speech | None = None
        self._page: Page | None = None
        self._wide, self._high = Spring(0, 20, 0.7), Spring(0, 20, 0.7)
        self._new_since = 0.0  # when the words on show were new
        self._alpha, self._words_alpha = 0.0, 0.0
        self._last = time.perf_counter()
        # what is on screen, to skip pictures that would look the same
        self._drawn: tuple[Look, tuple[int, int], float] | None = None
        self._drawn_words: tuple[tuple[object, ...], tuple[int, int], float] | None = None

    # ------------------------------------------------------- the same as Card

    @property
    def lowest(self) -> Sprite:
        return self._body

    def show(self, text: str, size: int, seconds: float, *_: object) -> None:
        self.text, self.size, self._until = text, size, time.perf_counter() + seconds

    def hide(self) -> None:
        self.text = ""

    @property
    def card(self) -> tuple[str, int] | None:
        if self.text and time.perf_counter() > self._until:
            self.text = ""
        return (self.text, self.size) if self.text else None

    # ------------------------------------------------------------- each frame

    def say(self, mood: str, speech: Speech | None) -> None:
        now = time.perf_counter()
        speech = replace(speech, size=self.size) if speech else None
        telling = mood == "idle" and speech is not None and speech.step is not None
        self.character.feel("telling" if telling else mood, now)
        if speech == self._speech:
            return
        before, self._speech = self._speech, speech
        if speech:
            self.character.poke(now)
            _, _, wide, high = self._screen(self._cursor)
            self._page = Page(speech, (wide, high), self.scale)
            # a number that counts up is the same sentence, so it is not written again every second
            if not before or _NUMBER.sub("", speech.title + speech.detail) != _NUMBER.sub("", before.title + before.detail):
                self._new_since = now

    def tick(self, pointer: Point | None) -> None:
        """`pointer` is where the drawn pointer is at work."""
        now, at = time.perf_counter(), native.cursor()
        seconds, self._last = now - self._last, now
        if at:
            self._cursor = at.x, at.y
        size = self._page.size if self._speech and self._page else (0.0, 0.0)
        spot = self.follow.step(
            now, seconds, self._cursor, self._screen, size,
            calm=bool(self._speech and self._speech.calm), avoid=self.avoid,
            patience=BORROWED_SECONDS if self.character.state in BUSY else 0.12,
        )  # fmt: skip
        self.middle = spot.middle
        self.box = speech_box(spot.middle, spot.side, size, self.scale) if self.follow.parked else None

        tip = self._cursor[0] - spot.middle[0], self._cursor[1] - spot.middle[1]
        watch = (pointer[0] - spot.middle[0], pointer[1] - spot.middle[1]) if pointer else tip
        look = self.character.step(now, seconds, spot.speed, tip, watch)
        self._alpha = _towards(self._alpha, self._presence(at, now), seconds * 12)
        self._draw_words(now, seconds, spot, size)
        self._draw_body(look, spot)

    def _presence(self, at: native.Cursor | None, now: float) -> float:
        """Out of the way when it has nothing to tell and the user is busy."""
        if at is None:
            return 0.0
        if self._speech or self.character.state in {*BUSY, "confirm", "asking"}:
            return 1.0
        if not at.shown:
            return 0.0
        if at.held:
            return 0.35
        return 0.6 if self.character.asleep(now) else 1.0

    def _draw_body(self, look: Look, spot: Spot) -> None:
        place = round(spot.middle[0]) - self.half, round(spot.middle[1]) - self.half
        alpha = round(self._alpha, 2)
        before, self._drawn = self._drawn, (look, place, alpha)
        if before == self._drawn:
            return
        if alpha < 0.02:
            self._body.hide()
        elif before and before[0] == look:
            self._body.move(*place, alpha)
        else:
            self._body.draw(picture(look, self.half, self.scale), *place, alpha)

    def _draw_words(self, now: float, seconds: float, spot: Spot, size: Point) -> None:
        """The shape flows from one size to the next. Without words it goes back into the droplet."""
        lively = self.character.lively
        if lively:
            wide, high = self._wide.step(size[0], seconds), self._high.step(size[1], seconds)
        else:
            self._wide.value, self._high.value = wide, high = size
        goal = 0.0 if not self._speech else 0.25 if spot.covered else 1.0
        self._words_alpha = _towards(self._words_alpha, goal, seconds * 22)
        alpha = round(min(self._words_alpha, self._alpha), 2)
        if not self._page or alpha < 0.02 or wide < 4 or high < 4:
            self._words.hide()
            self._drawn_words = None
            return
        if self._speech and abs(wide - size[0]) < 0.6 and abs(high - size[1]) < 0.6:
            wide, high = size
        written = (now - self._new_since - 0.06) / self._page.writing_seconds if lively and not self._page.speech.yours else 1.0
        shape = round(wide), round(high), min(round(written, 3), 1.0), self._page
        box = speech_box(spot.middle, spot.side, (wide, high), self.scale)
        place = round(box[0]), round(box[1])
        before, self._drawn_words = self._drawn_words, (shape, place, alpha)
        if before == self._drawn_words:
            return
        if before and before[0] == shape:
            self._words.move(*place, alpha)
        else:
            self._words.draw(self._page.picture((wide, high), shape[2]), *place, alpha)

    def _screen(self, at: Point) -> Box:
        return native.screen_of(self.root, [round(at[0]), round(at[1]), 1, 1])

    def beside(self, size: Point) -> Point:
        """A place for the command box, where the words would be."""
        box = speech_box(self.middle, self.follow.side, size, self.scale)
        return inside(box, self._screen(self._cursor))[:2]


def _towards(value: float, goal: float, part: float) -> float:
    value += (goal - value) * min(part, 1)
    return goal if abs(goal - value) < 0.01 else value
