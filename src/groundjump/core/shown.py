"""What Groundjump has put on screen for the user to read: the answer card and notes.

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
# With these words it is about Groundjump's own text, also when there is no answer on screen. "Make the
# text bigger" is not: without an answer that is an order for the app in front.
_WORDS = r"(?:(?:text|speech|chat|answer|message) )?(?:bubbles?|cards?|text|font|words|writing|letters|answers?|messages?|repl(?:y|ies)|captions?)"
_MINE = rf"(?:(?:your|groundjumps) (?:own )?{_WORDS}(?: size)?|(?:the |that |this )?(?:(?:text|speech|chat|answer) (?:bubble|card)s?|bubble)|the (?:size of|text in|words in) your {_WORDS}|the (?:bubble|font) you use|what you (?:say|write))"
_MORE = r"(?:(?P<more>a bit|a little|a lot|much|even|way|slightly|far) )?"
_WAY = r"(?P<way>bigger|larger|smaller|tinier)"
_OWN_SIZE = tuple(re.compile(pattern) for pattern in (
    rf"(?:(?:can|could|would|will) you |i (?:want|need|would like|d like)(?: you to)? |please |id like )*(?:make|show|have|get|set|turn|put|write|display)? ?{_MINE} (?:to be )?{_MORE}{_WAY}(?: again| so (?:that )?i can (?:read|see) (?:it|them|that)| than (?:this|that))?",
    rf"(?:make|use|write|show|i (?:want|need)) {_MORE}{_WAY} (?:text|font|words|letters|writing) in your {_WORDS}",
    rf"(?P<way>increase|enlarge|grow|zoom|raise|decrease|reduce|shrink|lower) (?:the (?:size|font size|text size) of )?{_MINE}(?: {_MORE}(?:size)?)?",
    rf"{_MINE} (?:is|are|looks?|seems?) {_MORE}(?:too |so |very |really |quite |just )*(?P<way>small|tiny|big|large|huge)(?: .*)?",
    rf"i (?:cant|cannot|can hardly|can barely|struggle to) (?:read|see) (?P<way>{_MINE})(?: .*small)?",
))  # fmt: skip
_SHRINKS = {"smaller", "tinier", "decrease", "reduce", "shrink", "lower", "big", "large", "huge"}
_IT = rf"(?:that|it|this|them|{_THING})"
_SIZE = re.compile(
    rf"(?:(?:make|show) {_IT} )?(?P<more>(?:a bit|a little|a lot|much|even) )?(?P<way>bigger|larger|smaller)(?: {_THING})?(?: again)?"
)
_NOTES = r"(?:the |this |that |these |those )?(?:notes?|labels?|arrows?)"
_CARD = r"(?:the |this |that |your )?(?:card|answer|bubble)"  # a message or a popup may well be the app's own
_HIDE = re.compile(
    rf"(?:hide|dismiss) (?:{_IT}|{_NOTES})|(?:clear|remove|close) (?:{_CARD}|{_NOTES})|take (?:that|it) away|(?:hide|dismiss)"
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
        self.on_size: Callable[[int], None] = lambda size: None  # the user chose another one
        self._text, self._near = "", None
        self._card_until = self._notes_until = self._ink_until = 0.0
        self._paths: list[str] = []  # of the drawing on screen, as the model wrote them
        self._paper: tuple[str, Rect | None] | None = None  # where that drawing is, and how the model put it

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

    def paper(self, wish: str) -> Rect | None:
        """Where the drawing on screen is, when the next line belongs there too. `wish` is what the model
        wrote about the place. Without a wish it goes on with the same drawing."""
        if self._paper and self._clock() < self._ink_until and wish in {"", self._paper[0]}:
            return self._paper[1]
        return None

    def draw(self, path: str, colour: str, fill: str, width: float, area: Rect | None, wish: str = "") -> None:
        """Raises DrawingError when the path cannot be read."""
        strokes = drawing.strokes(path)
        self._inked(DRAWING_SECONDS)
        if not self._paper or area != self._paper[1]:
            self._paper = wish, area
        self._paths.append(f"{path} colour={colour or 'red'} fill={fill or 'none'}{f' ({wish})' if wish else ''}")
        inside = drawing.colour(fill)
        self.events.emit(
            "draw", strokes=strokes, colour=drawing.colour(colour) or inside or drawing.INK, fill=inside,
            width=min(max(width, 1), 60), area=_list(area) if area and area.area else None,
            seconds=DRAWING_SECONDS,
        )  # fmt: skip

    def erase(self) -> None:
        self._ink_until, self._paths, self._paper = 0.0, [], None
        self.events.emit("erase")

    @property
    def drawn(self) -> str:
        """The drawing on screen, so that the model can add to it or change it."""
        text = "; ".join(self._paths) if self._clock() < self._ink_until else ""
        return text if len(text) <= MAX_REMEMBERED else text[:MAX_REMEMBERED] + "..."

    def _inked(self, seconds: float) -> None:
        now = self._clock()
        if now >= self._ink_until:
            self._paths, self._paper = [], None
        self._ink_until = max(self._ink_until, now + seconds)

    def order(self, text: str) -> bool:
        """True when this was about something on show, and has been done."""
        now, words = self._clock(), normalise_words(clean(text))
        card = self.visible and bool(self._text) and now < self._card_until + GRACE_SECONDS
        if self.visible and (match := (card and _SIZE.fullmatch(words)) or _own_size(words)):
            found = match.groupdict()
            self.resize("smaller" if found["way"] in _SHRINKS else "bigger", found.get("more") or "")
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

    def resize(self, way: str, more: str = "") -> str:
        """Larger or smaller words from now on. Returns what happened. An answer on screen changes, and
        without one a short line shows the new size."""
        steps = 2 if more.strip() in {"a lot", "much", "way", "far"} else 1
        before, self.size = self.size, min(max(self.size + (-steps if way == "smaller" else steps), 0), SIZES - 1)
        if self._clock() >= self._card_until + GRACE_SECONDS or not self._text:
            last = f"This is the {'smallest' if way == 'smaller' else 'largest'} size I have."
            self._text, self._near = last if before == self.size else "I will write in this size from now on.", None
        self._send()
        self.on_size(self.size)
        return "done, and shown to the user" if before != self.size else "that is the last size there is"

    def _send(self) -> None:
        seconds = reading_seconds(self._text)
        self._card_until = self._clock() + seconds
        near = _list(self._near) if self._near and self._near.area else None
        self.events.emit("card", text=self._text, size=self.size, seconds=seconds, near=near)


def _own_size(words: str) -> re.Match[str] | None:
    return next((match for pattern in _OWN_SIZE if (match := pattern.fullmatch(words))), None)


def _list(rect: Rect) -> list[int]:
    return [rect.x, rect.y, rect.w, rect.h]
