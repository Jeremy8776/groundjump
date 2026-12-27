"""Where a window can go, and how people say it: "minimise this", "put Chrome on the left".

Only layout lives here. Moving a window loses nothing, so it needs no confirmation; closing one
can lose work and is deliberately not part of this.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from .appnames import MAKER
from .elements import Rect, Window
from .matching import normalise
from .screens import NAME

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
_ON_SCREEN = re.compile(rf"^(?P<rest>.+?) (?:(?:over |across )?(?:on|to|onto|in|into|of) )(?:the |my )?(?P<screen>{NAME})$")
_CARRY = re.compile(r"^(?:put|move|send|bring|throw|drag|place|shift|show) (?P<what>.+)$")
_OTHER = re.compile(r"(?:other|next) (?:screen|display|monitor)")
_ON = re.compile(r"\s*\((?:on )?screen \d+\)\s*$", re.I)  # how a Snapshot shows a model where a window is
_DASH = re.compile(r"\s+[\u2013\u2014]\s+")
_LONG = 15
_VERBS = {"minimi": "minimise", "hide": "minimise", "maximi": "maximise", "restor": "restore", "unmini": "restore"}


def spoken_place(words: str) -> tuple[str, str, str] | None:
    """Plain lower-case words -> (place, which window, which screen). The window is "" for the one in
    front, and the screen "" for the one it is on. The place is "" when only a screen was named."""
    if (match := _ON_SCREEN.match(words)) and (found := _on_screen(match["rest"], match["screen"])):
        return found
    place = _place(words)
    return (*place, "") if place else None


def _on_screen(rest: str, screen: str) -> tuple[str, str, str] | None:
    """ "put this", "maximise this" or "put this on the left half", and then the name of a screen."""
    if found := _place(rest):
        return (*found, screen) if found[0] not in {"minimise", "restore"} else None
    if match := _CARRY.match(rest):
        what = "" if match["what"] in _THIS else match["what"]
        return ("next_screen", what, "") if _OTHER.fullmatch(screen) else ("", what, screen)
    return None


def _place(words: str) -> tuple[str, str] | None:
    if match := _SHOW.match(words):
        place = _VERBS[match["v"][:6]]
    elif match := _FULL.match(words):
        place = "maximise"
    elif match := _PUT.match(words):
        place = match["side"].replace("upper", "top").replace("lower", "bottom").replace(" ", "_")
    else:
        return None
    what = match["what"] or ""
    return place, "" if what in _THIS else what


def find_window(spoken: str, windows: Sequence[Window], front: Window | None = None, *, loose: bool = True) -> Window | None:
    """The window meant by a name such as "chrome" or "my notes", from the user or from a model. None unless it is clear.
    `front`: the window in front, when another one is wanted if there is a choice, as in "switch to Chrome". Without
    `loose`, a part of the name of an app does not count."""
    for name in _names(spoken):
        for fits in _WAYS if loose else _WAYS[:-1]:
            found = [w for w in windows if fits(name, w)]
            if not found:
                continue
            if fits is not _titled and len({w.app for w in found}) > 1:
                return None
            others = [w for w in found if front is None or w.id != front.id]
            if front and len(others) > 1 and fits not in (_titled, _is_app, _ends_in_app):
                return None
            if front and not others and fits is _part_of_app:  # "system" in Settings is a page of it, not SystemSettings
                return None
            return (others or found)[0]  # they are listed front to back
    return None


def _names(spoken: str) -> list[str]:
    """The name as it is, and without what is only said or shown around it: "the Discord window", "Discord (screen 2)"."""
    plain = normalise(_ON.sub("", spoken))
    bare = re.sub(r"^(?:the|my)\s+|\s+(?:window|app)$", "", plain)
    return [name for name in dict.fromkeys((normalise(spoken), plain, bare, MAKER.sub("", bare))) if name]


def _titled(name: str, window: Window) -> bool:
    return name == normalise(window.title)


def _is_app(name: str, window: Window) -> bool:
    """ "windows terminal" is windowsterminal."""
    return name.replace(" ", "") == normalise(window.app).replace(" ", "")


def _ends_in_app(name: str, window: Window) -> bool:
    """The last part of a title names the app: "Report - Word" is of winword, and "Downloads - File Explorer" of explorer."""
    head, dash, app = _DASH.sub(" - ", window.title).rpartition(" - ")
    return bool(dash and head) and MAKER.sub("", normalise(app)) == MAKER.sub("", name)


def _cut_short(name: str, window: Window) -> bool:
    """A long title is shown to a model without its end."""
    return len(name) >= _LONG and normalise(window.title).startswith(name)


def _in_words(name: str, window: Window) -> bool:
    return set(name.split()) <= {*normalise(window.title).split(), *normalise(window.app).split()}


def _part_of_app(name: str, window: Window) -> bool:
    """ "terminal" is a part of windowsterminal. Not shorter ones: "word" is inside many names."""
    app = normalise(window.app).replace(" ", "")
    return len(name) >= 5 and (app.startswith(name) or app.endswith(name))


_WAYS = (_titled, _is_app, _ends_in_app, _cut_short, _in_words, _part_of_app)  # the surest first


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
