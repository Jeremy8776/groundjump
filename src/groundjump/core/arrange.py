"""Where a window can go, and how people say it: "minimise this", "put Chrome on the left".

Only layout lives here. Moving a window loses nothing, so it needs no confirmation; closing one
can lose work and is deliberately not part of this.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .elements import Rect, Window
from .matching import normalise

# place -> (left, top, right, bottom) as parts of the screen
PARTS: dict[str, tuple[float, float, float, float]] = {
    "left": (0, 0, 0.5, 1), "right": (0.5, 0, 1, 1), "top": (0, 0, 1, 0.5), "bottom": (0, 0.5, 1, 1),
    "top_left": (0, 0, 0.5, 0.5), "top_right": (0.5, 0, 1, 0.5),
    "bottom_left": (0, 0.5, 0.5, 1), "bottom_right": (0.5, 0.5, 1, 1),
}  # fmt: skip
PLACES = ("minimise", "maximise", "restore", "next_screen", *PARTS)

_THIS = {"", "this", "it", "that", "this window", "the window", "that window", "window", "current window"}
_SHOW = re.compile(r"^(?P<v>minimi[sz]e|hide|maximi[sz]e|restore|unminimi[sz]e)(?:\s+(?P<what>.+))?$")
_FULL = re.compile(r"^(?:make|put|set)\s+(?P<what>.+?)\s+(?:to\s+|into\s+)?(?:maximi[sz]ed|full\s?(?:width|screen|size))$")
_SIDE = r"(?P<side>(?:(?:top|bottom|upper|lower)\s+)?(?:left|right)|top|bottom)(?:\s+(?:half|side|corner|quarter))?"
_PUT = re.compile(rf"^(?:put|move|snap|make|dock|bring|place)\s+(?P<what>.+?)\s+(?:(?:on|in|to|into|at)\s+)?(?:the\s+)?{_SIDE}(?:\s+of the screen)?$")  # fmt: skip
_SCREEN = re.compile(r"^(?:put|move|send|bring)\s+(?P<what>.+?)\s+(?:on|to|onto)\s+(?:the\s+|my\s+)?(?:other|next|second)\s+(?:screen|display|monitor)$")  # fmt: skip
_VERBS = {"minimi": "minimise", "hide": "minimise", "maximi": "maximise", "restor": "restore", "unmini": "restore"}


def spoken_place(words: str) -> tuple[str, str] | None:
    """Plain lower-case words -> (place, which window). The window is "" for the one in front."""
    if match := _SHOW.match(words):
        place = _VERBS[match["v"][:6]]
    elif match := _FULL.match(words):
        place = "maximise"
    elif match := _SCREEN.match(words):
        place = "next_screen"
    elif match := _PUT.match(words):
        place = match["side"].replace("upper", "top").replace("lower", "bottom").replace(" ", "_")
    else:
        return None
    what = match["what"] or ""
    return place, "" if what in _THIS else what


def find_window(spoken: str, windows: Sequence[Window]) -> Window | None:
    """The window meant by a name such as "chrome" or "my notes". None unless it is clear."""
    wanted = re.sub(r"^(?:the|my)\s+|\s+window$", "", normalise(spoken))
    if not wanted:
        return None
    exact = [w for w in windows if wanted in {normalise(w.app), normalise(w.title)}]
    if exact:
        return exact[0]  # windows are listed front to back
    asked = set(wanted.split())
    close = [w for w in windows if asked <= {*normalise(w.title).split(), *normalise(w.app).split()}]
    return close[0] if close and len({w.app for w in close}) == 1 else None


def placed(screen: Rect, place: str) -> Rect:
    """The part of `screen` that `place` stands for, without gaps between neighbours."""
    left, top, right, bottom = PARTS[place]
    x, y = round(screen.x + screen.w * left), round(screen.y + screen.h * top)
    return Rect(x, y, round(screen.x + screen.w * right) - x, round(screen.y + screen.h * bottom) - y)


def carried(window: Rect, old: Rect, new: Rect) -> Rect:
    """The same relative place and size on another screen."""
    across, down = new.w / max(old.w, 1), new.h / max(old.h, 1)
    w, h = min(round(window.w * across), new.w), min(round(window.h * down), new.h)
    x = new.x + round((window.x - old.x) * across)
    y = new.y + round((window.y - old.y) * down)
    return Rect(min(max(x, new.x), new.x + new.w - w), min(max(y, new.y), new.y + new.h - h), w, h)
