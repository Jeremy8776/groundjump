"""Two ways to draw, kept apart: in the app in front with its own tools, or on the screen over the apps.

"Draw a house in Paint" has to end up in the picture that Paint saves. "Draw a house on my screen" must
not touch any app. The user's words decide, not the model, and the executor holds the model to it.
Where the words leave it open and a drawing app is in front, the user is asked once.
"""

from __future__ import annotations

import re

from .elements import Snapshot
from .fastpath import normalise_words
from .safety_words import DRAWING_APPS
from .screens import NAME

APP, SCREEN, EITHER = "app", "screen", "either"

# "paint" after one of these is the app of that name
_DRAWS = re.compile(
    r"\b(?:draw|drawing|sketch|doodle|scribble|illustrate|(?<!\bin )(?<!\binto )(?<!\buse )(?<!\bopen )(?<!\bwith )(?<!\bstart )paint)\b"
)
# "draw a circle around the total in the document" points something out, so the document is only where it is
_POINTS_OUT = re.compile(
    r"\b(?:(?:circle|ring|box|line|cross) (?:\w+ )?(?:around|round|under|through|over)|arrow .*\b(?:to|towards|at))\b"
)
_NAMES = "|".join(sorted({*DRAWING_APPS, "paint", "clip studio", "whiteboard"}, key=len, reverse=True))
_OWN = r"(?:(?:the|my|a|an|this|that|new|blank|empty|open|current) )*"
_TOOL = r"(?:(?:the|a|its) )?(?:(?:own|app|apps) )*(?:brush|pencil|pen tool|(?:drawing |paint )?tools?)"
_PARTS = "app|application|program|canvas|layer|artboard"
_PAGES = "document|page|picture|image|photo|file|slide|board|sheet"  # only means the app itself in a drawing app
_INTO = r"(?:in|into|inside|on|onto|using|with|use|open|launch|start)"
_SCREENS = r"(?:[a-z0-9]+ )?(?:screen|display|monitor|desktop|glass)"
_OVER = r"(?:on top(?: of)?|over (?:the|this|my|it|everything)|overlay)"
_ON_SCREEN = rf"(?:(?:on|over|onto|across) {_OWN}{_SCREENS}|{_OVER})"
_NOT = r"\b(?:not|dont|do not|never|instead of|rather than)(?: draw(?:ing)?| paint(?:ing)?| it| that)* "


def surface(text: str, snap: Snapshot, *, drawing: bool = False) -> str:
    """APP, SCREEN, EITHER when a drawing app is in front and the words do not say, or "" when this is
    not about drawing. `drawing`: the task already is, so "no, in Paint" is enough."""
    words = normalise_words(text)
    if not drawing and not _DRAWS.search(words):
        return ""
    found = told(words, snap)
    if found or drawing:
        return found
    if _POINTS_OUT.search(words):
        return ""
    return EITHER if snap.window and is_drawing_app(snap.window.app) else SCREEN


def told(text: str, snap: Snapshot) -> str:
    """APP or SCREEN when the words say so, else ""."""
    words = normalise_words(text)
    in_app = _in_app(snap)
    for pattern, other in ((in_app, SCREEN), (_ON_SCREEN, APP)):  # "not in Paint" means the other one
        if re.search(rf"{_NOT}{pattern}\b", words):
            return other
    app = re.search(rf"\b{in_app}\b", words)
    if app and _POINTS_OUT.search(words) and not re.search(rf"\b(?:with|using|use) {_TOOL}\b", words):
        app = None
    if app and re.search(rf"\b{_OVER}\b", words):
        return ""
    # "in Paint on my left screen": the screen only says where Paint is
    return APP if app else SCREEN if re.search(rf"\b{_ON_SCREEN}\b", words) else ""


def _in_app(snap: Snapshot) -> str:
    """Matches "in Paint", "on a new canvas", "with the brush", or a name of an app that is open."""
    open_now = {normalise_words(w.app) for w in [*([snap.window] if snap.window else []), *snap.windows]}
    names = "|".join([_NAMES, _PARTS, *(re.escape(app) for app in open_now if len(app) > 2)])
    if snap.window and is_drawing_app(snap.window.app):
        names += "|" + _PAGES
    return rf"(?:{_INTO} {_OWN}(?:{names})|(?:with|using|use) {_TOOL})"


def answered(text: str, snap: Snapshot) -> str:
    """What a reply to "in Paint, or on the screen?" chose. "" when that is not clear."""
    words = normalise_words(text)
    if found := told(words, snap):
        return found
    if re.search(rf"\b(?:{_NAMES}|app|program|canvas|inside|first)\b", words):
        return APP
    return SCREEN if re.search(r"\b(?:screen|over|top|overlay|second)\b", words) else ""


_SIDES = re.compile(r"\b(?:left|right|top|bottom|upper|lower|corner|middle|cent(?:re|er)|half)\b")
_ONTO = re.compile(
    r"\b(?:over|across|through|around|round|between|under|underneath|above|below|from|connect|connecting|link|linking|joining|"
    r"on(?! (?:[a-z0-9]+ ){0,3}(?:screen|display|monitor|desktop|glass)))\b"
)
_ANY_SCREEN = re.compile(r"\b(?:screen|display|monitor)s?\b")
_MOVES = re.compile(
    r"\b(?:put|move|send|bring|snap|dock|window|windows|arrange|tidy|minimi[sz]e|maximi[sz]e|restore|side by side|full ?screen|make room)\b"
)


def wish(at: str, screen: str, goals: list[str]) -> tuple[str, str]:
    """The place a model gave a drawing, without what the user never said. Small models add a corner of
    their own, and that would put the drawing over what is being read."""
    words = normalise_words(" ".join(goals))
    named = bool(_ANY_SCREEN.search(words))
    # in "on my left screen", left is not a side
    sides = re.sub(rf"\b{NAME}\b", " ", words)
    said = _ONTO.search(words) if at == "window" else _SIDES.search(sides)
    return at if said else "", screen if named else ""


def moves_windows(goals: list[str]) -> bool:
    """Whether the user also asked for windows to be moved, next to a drawing."""
    return bool(_MOVES.search(normalise_words(" ".join(goals))))


def is_drawing_app(app: str) -> bool:
    """Some have their version in the name, such as "gimp-2.10"."""
    return bool(re.match(rf"(?:{'|'.join(DRAWING_APPS)})(?: |$)", normalise_words(app)))
