"""What Slipstream has put on screen for the user to read: the answer card and notes.

The engine keeps track of it, not the overlay, because "bigger" and "hide that" are about the card
only while there is one. Otherwise they are ordinary orders. Nothing here asks a model.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from .elements import Rect
from .events import Events
from .fastpath import clean, normalise_words

SIZES, START_SIZE = 7, 2
NOTE_SECONDS = 12.0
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


def reading_seconds(text: str) -> float:
    return min(5.0 + 0.45 * len(text.split()), 60.0)


class Shown:
    def __init__(self, events: Events, clock: Callable[[], float] = time.monotonic) -> None:
        self.events, self._clock = events, clock
        self.visible = True  # false when there is no overlay, so there is nothing to make bigger
        self.size = START_SIZE  # what the user chose stays for the next cards
        self._text, self._near = "", None
        self._card_until = self._notes_until = 0.0

    def card(self, text: str, near: Rect | None) -> None:
        if text.strip():
            self._text, self._near = text.strip(), near
            self._send()

    def note(self, rect: Rect, text: str) -> None:
        self._notes_until = self._clock() + NOTE_SECONDS
        self.events.emit("label", rect=_list(rect), text=text, seconds=NOTE_SECONDS)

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
            return True
        return False

    def _send(self) -> None:
        seconds = reading_seconds(self._text)
        self._card_until = self._clock() + seconds
        near = _list(self._near) if self._near and self._near.area else None
        self.events.emit("card", text=self._text, size=self.size, seconds=seconds, near=near)


def _list(rect: Rect) -> list[int]:
    return [rect.x, rect.y, rect.w, rect.h]
