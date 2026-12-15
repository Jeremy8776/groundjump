"""What Slipstream has put on screen for the user to read: the answer card and notes.

The engine keeps track of it, not the overlay, because "bigger" and "hide that" are about the card
only while there is one. Otherwise they are ordinary orders. Nothing here asks a model.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from . import drawing
from .elements import Rect
from .events import Events
from .fastpath import clean, normalise_words

SIZES, START_SIZE = 7, 2
NOTE_SECONDS, MARK_SECONDS, DRAWING_SECONDS = 12.0, 20.0, 120.0
MAX_REMEMBERED = 2000  # characters of a drawing that the model is shown again
GRACE_SECONDS = 4.0  # saying and hearing "bigger" takes time, and the card may just have gone

_THING = r"(?:the |this |that )?(?:card|answer|text|message|popup)"
_IT = rf"(?:that|it|this|them|{_THING})"
_SIZE = re.compile(
    rf"(?:(?:make|show) {_IT} )?(?P<more>(?:a bit|a little|a lot|much|even) )?(?P<way>bigger|larger|smaller)(?: {_THING})?(?: again)?"
)
_NOTES = r"(?:the |this |that |these |those )?(?:notes?|labels?|arrows?)"
_HIDE = re.compile(
    rf"(?:hide|dismiss|clear|remove) (?:{_IT}|{_NOTES})|close (?:{_THING}|{_NOTES})|take (?:that|it) away|(?:hide|dismiss)"
)
_ERASE = re.compile(
    r"(?:hide|clear|remove|erase|wipe|rub out) (?:that|it|this|them|everything|"
    r"(?:all )?(?:the |this |that |these |those |your )?(?:drawings?|sketch|circles?|marks?|lines?|screen))|erase|wipe"
)


def reading_seconds(text: str) -> float:
    return min(5.0 + 0.45 * len(text.split()), 60.0)


class Shown:
    def __init__(self, events: Events, clock: Callable[[], float] = time.monotonic, drawing: bool = True) -> None:
        self.events, self._clock, self._drawing = events, clock, drawing
        self.visible = True  # false when there is no overlay, so there is nothing to make bigger
        self.size = START_SIZE  # what the user chose stays for the next cards
        self._text, self._near = "", None
        self._card_until = self._notes_until = self._ink_until = 0.0
        self._paths: list[str] = []  # of the drawing on screen, as the model wrote them

    @property
    def can_draw(self) -> bool:
        return self.visible and self._drawing

    def card(self, text: str, near: Rect | None) -> None:
        if text.strip():
            self._text, self._near = text.strip(), near
            self._send()

    def note(self, rect: Rect, text: str) -> None:
        self._notes_until = self._clock() + NOTE_SECONDS
        self.events.emit("label", rect=_list(rect), text=text, seconds=NOTE_SECONDS)

    def mark(self, rect: Rect, shape: str) -> None:
        self._inked(MARK_SECONDS)
        self.events.emit("mark", rect=_list(rect), shape=shape, seconds=MARK_SECONDS)

    def draw(self, path: str, colour: str, fill: str, width: float, window: Rect | None) -> None:
        """Raises DrawingError when the path cannot be read."""
        strokes = drawing.strokes(path)
        self._inked(DRAWING_SECONDS)
        self._paths.append(f"{path} colour={colour or 'red'} fill={fill or 'none'}")
        inside = drawing.colour(fill)
        self.events.emit(
            "draw", strokes=strokes, colour=drawing.colour(colour) or inside or drawing.INK, fill=inside,
            width=min(max(width, 1), 60), area=_list(window) if window and window.area else None,
            seconds=DRAWING_SECONDS,
        )  # fmt: skip

    def erase(self) -> None:
        self._ink_until, self._paths = 0.0, []
        self.events.emit("erase")

    @property
    def drawn(self) -> str:
        """The drawing on screen, so that the model can add to it or change it."""
        text = "; ".join(self._paths) if self._clock() < self._ink_until else ""
        return text if len(text) <= MAX_REMEMBERED else text[:MAX_REMEMBERED] + "..."

    def _inked(self, seconds: float) -> None:
        now = self._clock()
        if now >= self._ink_until:
            self._paths = []
        self._ink_until = max(self._ink_until, now + seconds)

    def order(self, text: str) -> bool:
        """True when this was about something on show, and has been done."""
        now, words = self._clock(), normalise_words(clean(text))
        card = self.visible and bool(self._text) and now < self._card_until + GRACE_SECONDS
        if card and (match := _SIZE.fullmatch(words)):
            steps = 2 if (match["more"] or "").strip() in {"a lot", "much"} else 1
            self.size = min(max(self.size + (-steps if match["way"] == "smaller" else steps), 0), SIZES - 1)
            self._send()
            return True
        if (card or (self.visible and now < self._notes_until)) and _HIDE.fullmatch(words):
            self._text, self._card_until, self._notes_until = "", 0.0, 0.0
            self.events.emit("hide")
            if now < self._ink_until:
                self.erase()
            return True
        if self.visible and now < self._ink_until and _ERASE.fullmatch(words):
            self.erase()
            return True
        return False

    def _send(self) -> None:
        seconds = reading_seconds(self._text)
        self._card_until = self._clock() + seconds
        near = _list(self._near) if self._near and self._near.area else None
        self.events.emit("card", text=self._text, size=self.size, seconds=seconds, near=near)


def _list(rect: Rect) -> list[int]:
    return [rect.x, rect.y, rect.w, rect.h]
