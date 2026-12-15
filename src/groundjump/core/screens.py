"""Which screens there are, where each one is, and how people name them. Pure.

Screens are numbered as Groundjump lists them: the main one is 1, the others follow from left to
right. Places are desktop pixels, so a screen left of or above the main one has negative ones.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .elements import Rect


@dataclass(frozen=True)
class Screen:
    rect: Rect
    work: Rect  # without the taskbar or dock
    main: bool = False
    scale: float = 1.0  # 1.5 when everything on it is shown at 150%
    id: int = 0  # the backend's own reference

    @property
    def portrait(self) -> bool:
        return self.rect.h > self.rect.w


_KIND = r"(?:screen|display|monitor)"
_WHICH = (
    r"(?:(?:very |far )?(?:left|right|top|bottom|upper|lower|middle|cent(?:re|er)|left hand|right hand)|main|primary|"
    r"other|next|first|second|third|fourth|1st|2nd|3rd|4th|portrait|vertical|tall|upright|landscape|horizontal|wide|"
    r"big|bigger|biggest|large|larger|largest|small|smaller|smallest)"
)
_SIDE = r"(?:left|right|above|below|top|bottom|middle)"
NAME = (
    rf"(?:{_WHICH} {_KIND}|{_KIND} (?:number )?(?:\d|one|two|three|four|five|six)|"
    rf"{_KIND} (?:(?:on|at|to|in) (?:the |my )?{_SIDE}|above|below))"
)
_NUMBERS = {"one": 1, "first": 1, "1st": 1, "two": 2, "second": 2, "2nd": 2, "three": 3, "third": 3, "3rd": 3,
            "four": 4, "fourth": 4, "4th": 4, "five": 5, "six": 6}  # fmt: skip
_ASKS = re.compile(
    rf"(?:how many|what|which) {_KIND}s (?:do i have|have i got|are there|can you see|do you see|are connected)(?: connected)?"
    rf"|(?:list|show me|tell me|describe|identify) (?:all )?(?:of )?(?:my|the) {_KIND}s"
    rf"|(?:what|which) {_KIND} (?:is (?:this|it|that)(?: window)?(?: on)?|am i (?:on|using)|are (?:we|you) on)"
)


def ordered(screens: Sequence[Screen]) -> list[Screen]:
    """The main one first, then from left to right. A screen's number is its place in this list."""
    return sorted(screens, key=lambda s: (not s.main, s.rect.x, s.rect.y))


def asks_about_screens(words: str) -> bool:
    return bool(_ASKS.fullmatch(words))


def screen_at(rect: Rect | None, screens: Sequence[Screen]) -> Screen | None:
    """The screen that shows most of `rect`."""
    shared = [(part.area, n) for n, s in enumerate(screens) if rect and (part := s.rect.shared(rect))]
    return screens[max(shared, key=lambda found: (found[0], -found[1]))[1]] if shared else None


def after(here: Screen | None, screens: Sequence[Screen]) -> Screen | None:
    """The next one to the right, and after the last one the first. None when there is no other."""
    row = sorted(screens, key=lambda s: (s.rect.x, s.rect.y))
    if len(row) < 2:
        return None
    return row[(row.index(here) + 1) % len(row)] if here in row else row[0]


def find_screen(name: str, screens: Sequence[Screen], here: Screen | None = None) -> Screen | None:
    """The screen meant by "left", "my second screen", "screen 3" or "the screen above". `here` is the
    one in use. None when it is not clear, or when there is no such screen."""
    words = re.sub(rf"\b(?:the|my|a|{_KIND}|number|hand|very|far)\b", " ", name.casefold()).split()
    if not words:
        return None
    if words[0] in {"to", "above", "below"}:  # "the screen to the left": seen from here
        return _neighbour(words[-1], screens, here) if here else None
    word = words[-1]
    number = int(word) if word.isdigit() else _NUMBERS.get(word, 0)
    if number:
        return screens[number - 1] if number <= len(screens) else None
    if word in {"main", "primary"}:
        return next((s for s in screens if s.main), None)
    if word in {"other", "next"}:
        return after(here, screens)
    if word in {"portrait", "vertical", "tall", "upright"}:
        return _only([s for s in screens if s.portrait])
    if word in {"landscape", "horizontal", "wide"}:
        return _only([s for s in screens if not s.portrait])
    if word.startswith(("big", "large", "small")):
        sizes = sorted(screens, key=lambda s: s.rect.area, reverse=not word.startswith("small"))
        return sizes[0] if len(sizes) > 1 and sizes[0].rect.area != sizes[1].rect.area else None
    if word in {"middle", "centre", "center"}:
        for beyond in (_left_of, _above):
            between = [s for s in screens if _count(s, screens, beyond) == _count(s, screens, _turned(beyond)) > 0]
            if len(between) == 1:
                return between[0]
        return None
    beyond = _BEYOND.get(word)
    # the left screen has none to its left and at least one to its right
    return beyond and _only([s for s in screens if not _count(s, screens, beyond) and _count(s, screens, _turned(beyond))])


def spoken_names(words: str, screens: Sequence[Screen], here: Screen | None) -> str:
    """What the names of screens in an order stand for, for the model, which tends to take "on my left
    screen" for the left half of this one. "" when there are none."""
    found = {name: s for name in re.findall(rf"\b{NAME}\b", words) if (s := find_screen(name, screens, here))}
    return " ".join(f'With "{name}" the user means "screen":{screens.index(s) + 1}.' for name, s in found.items())


def describe(screens: Sequence[Screen], here: Screen | None = None) -> str:
    """For the user: "what screens do I have?" """
    if not screens:
        return "I cannot tell which screens there are on this system."
    if len(screens) == 1:
        return f"You have one screen, {_size(screens[0])}."
    lines = [f"{n}. {title(s, screens).capitalize()}, {_size(s)}" for n, s in enumerate(screens, 1)]
    if here:
        lines.append(f"This window is on {title(here, screens)}.")
    return f"You have {len(screens)} screens.\n" + "\n".join(lines)


def for_model(screens: Sequence[Screen]) -> str:
    """One line, in the numbers the model uses."""
    parts = [f"{n} = {_side(s, screens) or 'main'}, {_size(s)}" for n, s in enumerate(screens, 1)]
    return "screens: " + "; ".join(parts)


def title(screen: Screen, screens: Sequence[Screen]) -> str:
    """ "the main screen", "the screen left of the main one" """
    side = _side(screen, screens)
    return f"the screen {side}" if side else "the main screen"


def _side(screen: Screen, screens: Sequence[Screen]) -> str:
    main = next((s for s in screens if s.main), None)
    if screen.main or main is None:
        return "" if screen.main else f"at {screen.rect.x}, {screen.rect.y}"
    up = "above" if _above(screen, main) else "below" if _above(main, screen) else ""
    across = "left of" if _left_of(screen, main) else "right of" if _left_of(main, screen) else ""
    return f"{' and '.join(part for part in (up, across) if part) or 'next to'} the main one"


def _size(screen: Screen) -> str:
    scaled = f", scaled to {round(screen.scale * 100)}%" if abs(screen.scale - 1) > 0.01 else ""
    return f"{screen.rect.w} x {screen.rect.h}{', portrait' if screen.portrait else ''}{scaled}"


# Screens are rarely lined up exactly, so a small overlap does not count.
def _left_of(a: Screen, b: Screen) -> bool:
    return a.rect.x + a.rect.w <= b.rect.x + min(a.rect.w, b.rect.w) / 10


def _above(a: Screen, b: Screen) -> bool:
    return a.rect.y + a.rect.h <= b.rect.y + min(a.rect.h, b.rect.h) / 10


_Beyond = Callable[[Screen, Screen], bool]


def _turned(beyond: _Beyond) -> _Beyond:
    return lambda a, b: beyond(b, a)


_BEYOND: dict[str, _Beyond] = {
    "left": _left_of, "right": _turned(_left_of), "top": _above, "upper": _above, "above": _above,
    "bottom": _turned(_above), "lower": _turned(_above), "below": _turned(_above),
}  # fmt: skip


def _count(screen: Screen, screens: Sequence[Screen], beyond: _Beyond) -> int:
    """How many screens lie on that side of `screen`."""
    return sum(1 for other in screens if other is not screen and beyond(other, screen))


def _neighbour(side: str, screens: Sequence[Screen], here: Screen) -> Screen | None:
    beyond = _BEYOND.get(side)
    there = [s for s in screens if beyond and s is not here and beyond(s, here)]
    (x, y) = here.rect.center
    return min(there, key=lambda s: abs(s.rect.center[0] - x) + abs(s.rect.center[1] - y), default=None)


def _only(found: list[Screen]) -> Screen | None:
    return found[0] if len(found) == 1 else None
