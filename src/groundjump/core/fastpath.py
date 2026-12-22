"""Turn simple orders into actions with no model call.

`plan()` returns a list of actions, or None when the order is not clearly one of the simple
shapes. None is always safe: the caller hands the order to the model instead.

Several presses ("press A, B and C", "press next three times", "keep pressing next until finish")
are only planned when every name is one exact match, and a name that itself has "and" or a comma
in it is never split.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from . import everyday
from .actions import Action
from .arrange import find_window, spoken_place
from .elements import Element, Snapshot
from .matching import find
from .screens import asks_about_screens, describe, find_screen
from .web import named_site

_POLITE = re.compile(
    r"^(?:(?:ok|okay|now|and|then|please|just|no|actually|sorry|can you|could you|would you|hey)[,\s]+)+", re.I
)
_TRAIL = re.compile(r"(?:[,\s]+(?:please|now|thanks|thank you|for me))+$", re.I)
# Nothing but these words may be in it: "stop stop, please" is for us, "stop the music" is an order.
_HALT = r"(?:stop|cancel|abort|halt|never ?mind|forget it)"
_STOP = re.compile(
    rf"(?:(?:ok|okay|oh|no|please|just|hey|right|wait|hang on|hold on) )*{_HALT}(?: (?:{_HALT}|it|that|this|there|now|everything|please|no|wait))*"
)
AGREE = r"(?:yes|yeah|yep|yup|sure|ok|okay|confirm(?:ed)?|of course|(?:please )?(?:go ahead|go on|do it|do that|send it))"
_YES = re.compile(rf"{AGREE}(?: (?:{AGREE}|then|please|thanks|thank you))*")
REFUSE = r"(?:no|nope|nah|deny|not now|not yet|leave it|(?:please )?(?:dont|do not)(?: (?:do|send|press) (?:it|that))?)"
_NO = re.compile(rf"{REFUSE}(?: (?:{REFUSE}|thanks|thank you|please))*")

_COUNTS = {"once": 1, "twice": 2, "a": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ten": 10}
_COUNT = r"(?:\s+(?P<n>\d+|once|twice|one|two|three|four|five|ten)(?:\s+times?)?)?"
_ARROW = re.compile(rf"^(?:(?:press|go|move|arrow)\s+)?(?P<d>left|right|up|down)(?:\s+arrow)?{_COUNT}$")
_SCROLL = re.compile(
    r"^(?:scroll|page)\s+(?:to\s+(?:the\s+)?)?(?P<d>up|down|left|right|top|bottom)"
    r"(?P<more>\s+(?:some more|more|further|a lot(?: more| further)?|a (?:little )?bit(?: more| further)?|a little(?: more| further)?))?$"
)
_SCROLL_ON = re.compile(r"^(?:keep scrolling|scroll (?:some )?more)$")
_PRESS = re.compile(r"^(?P<v>press|click|tap|hit|push|select|choose|open|launch|start|run|play|check|tick|uncheck|untick|double click|right click)"
                    r"\s+(?:on\s+)?(?P<what>.+)$", re.I)  # fmt: skip
_STARTS = {"open", "launch", "start", "run", "play"}
_CLICKS = {"press", "click", "tap", "hit", "push", "double click", "right click"}
EXACT = everyday.EXACT
_TIMES = re.compile(r"^(?P<what>.+?)\s+(?:(?P<n>\d+|two|three|four|five|ten)\s+times|(?P<w>twice))$", re.I)
_UNTIL = re.compile(
    r"^(?:keep\s+)?(?:press|click|tap|hit|push)(?:ing)?\s+(?:on\s+)?(?P<what>.+?)\s+until\s+"
    r"(?:it says|you see|you get to|you reach|i see|there is|it shows)?\s*(?:an?\s+|the\s+)?(?P<until>.+?)"
    r"(?:\s+(?:appears|shows|shows up|comes up|is there))?$", re.I)  # fmt: skip
_AND = re.compile(r"(\s*,\s*and\s+|\s*,\s*|\s+and\s+)", re.I)
_TYPE = re.compile(r"^(?:type in|type|dictate)[:\s]+(?P<text>.+)$", re.I | re.S)
# "type an email to Andrew" asks for one to be written, not for those words
_COMPOSE = re.compile(
    r"^(?:(?:me|him|her|them|us) )?(?:an?|some|the|my|another|up|out)\s+(?:[\w-]+\s+){0,2}"
    r"(?:e-?mails?|letters?|poems?|messages?|stor(?:y|ies)|repl(?:y|ies)|notes?|lists?|summar(?:y|ies)|essays?|paragraphs?|sentences?|"
    r"intro(?:duction)?|description|post|invitation|joke|haiku|limerick|recipe|text|answer|box|field|bar)\b", re.I)  # fmt: skip
_SET = re.compile(r"^(?:set|change)\s+(?P<field>.+?)\s+to\s+(?P<text>.+)$", re.I | re.S)
_FOCUS = re.compile(r"^(?:focus|go to|switch to|jump to|bring up|show me|show)\s+(?P<what>.+)$", re.I)
_MARK = re.compile(
    r"^(?:(?P<v>circle|ring|underline|cross out)|(?:draw|put) (?:a |an )?(?P<n>circle|ring|box|line|cross)"
    r" (?:around|round|under|through|over))\s+(?P<what>.+)$", re.I)  # fmt: skip
_SHAPES = {"ring": "circle", "cross out": "cross", "line": "underline"}

_KEYS = {
    "enter": "enter", "return": "enter", "escape": "esc", "esc": "esc", "tab": "tab", "space": "space",
    "spacebar": "space", "backspace": "backspace", "delete": "delete", "home": "home", "end": "end",
    "page up": "pageup", "page down": "pagedown",
}  # fmt: skip
_SHORTCUTS = {
    "undo": "undo", "undo that": "undo", "redo": "redo", "copy": "copy", "copy that": "copy", "paste": "paste",
    "select all": "select_all", "save": "save", "go back": "back", "back": "back", "new tab": "new_tab",
    "next tab": "next_tab",
}  # fmt: skip
_MODIFIERS = {"control": "ctrl", "ctrl": "ctrl", "alt": "alt", "shift": "shift", "command": "cmd", "option": "alt"}

_RESUME = re.compile(
    r"(?:continue|carry on|go on|keep going|resume|finish (?:it|that|the job|the task))"
    r"(?: (?:with (?:it|that)|from there|where you (?:left off|stopped|were)))?"
)


def clean(text: str) -> str:
    text = " ".join(text.strip().split()) if "\n" not in text else text.strip()
    text = _TRAIL.sub("", _POLITE.sub("", text.rstrip(".!? ")))
    return text.strip()


def is_stop(text: str) -> bool:
    return bool(_STOP.fullmatch(normalise_words(text)))


def is_resume(text: str) -> bool:
    """Go on with the order that was stopped. Nothing else may be in it: "continue shopping" is a button."""
    return bool(_RESUME.fullmatch(normalise_words(clean(text))))


def is_yes(text: str) -> bool:
    return bool(_YES.fullmatch(normalise_words(text)))


def is_no(text: str) -> bool:
    return bool(_NO.fullmatch(normalise_words(text)))


def opens_an_order(word: str) -> bool:
    """Is this the first word of a simple order, such as "open" or "scroll"? """
    trial = f"{word} something"
    return (
        word in {"scroll", "page", "draw", "put", "move", "make", "send", "write", "hide", "clear", "erase", "wipe",
                 "search", "google", "close", "refresh", "reload", "zoom", "mute", "unmute",
                 "go", "turn", "visit", "pause", "skip"}
        or bool(_ARROW.match(word) or any(shape.match(trial) for shape in (_PRESS, _TYPE, _FOCUS, _MARK)))
        or word in {"set", "change", *_KEYS, *_SHORTCUTS}
        or bool(_POLITE.match(trial))
    )


def is_whole(words: str) -> bool:
    """A key or a shortcut, which is an order without any more words: "copy", "enter"."""
    return words in _KEYS or words in _SHORTCUTS


def normalise_words(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold().replace("'", "").replace("’", "")).split())


def split_steps(text: str) -> list[str]:
    """"press A then press B" -> two orders. Text to type is never split."""
    if _TYPE.match(clean(text)) or _SET.match(clean(text)):
        return [text]
    parts = [p for p in re.split(r"\s*(?:,\s*)?\b(?:and then|then)\b\s*", text.strip()) if p.strip()]
    return parts or [text]


def plan(
    text: str,
    snapshot: Snapshot,
    shortcuts: dict[str, str],
    has_app: Callable[[str], bool] = lambda name: False,
) -> list[Action] | None:
    """One simple order -> actions. `shortcuts` maps names like "copy" to this OS's chord."""
    order = clean(text)
    words = normalise_words(order)
    if not words:
        return None

    if match := _TYPE.match(order):
        return None if _COMPOSE.match(match["text"]) else [Action("type", text=match["text"])]
    if match := _SET.match(order):
        field, _ = find(match["field"], snapshot.elements, need="set")
        return [Action("set", id=field.id, text=match["text"])] if field else None
    if match := _SCROLL.match(words):
        more = match["more"] or ""
        return [Action("scroll", dir=match["d"], amount=10 if "lot" in more else 1 if "bit" in more or "little" in more else 4)]
    if _SCROLL_ON.match(words):
        return [Action("scroll", dir="down", amount=4)]
    if asks_about_screens(words):
        return [Action("say", text=describe(snapshot.screens, snapshot.screen))]
    if found := spoken_place(words):
        return _arrange(*found, snapshot)
    if words in _SHORTCUTS:
        return _whole_or_chord(words, shortcuts)
    if found := everyday.plan(order, words, snapshot, shortcuts, has_app):
        return found
    if match := _ARROW.match(words):
        return [Action("key", keys=match["d"], times=_count(match["n"]))]
    if match := _UNTIL.match(order):
        return _until(match["what"], match["until"], snapshot)
    if match := _PRESS.match(order):
        return _press(match["v"].casefold(), match["what"], snapshot, has_app)
    if match := _MARK.match(order):
        element, quality = find(match["what"], snapshot.elements, need="see")
        shape = (match["v"] or match["n"]).casefold()
        # a loose match may be the caption of what the user means, so let the model look
        return [Action("mark", id=element.id, shape=_SHAPES.get(shape, shape))] if element and quality >= 0.96 else None
    if match := _FOCUS.match(order):
        return _focus(match["what"], snapshot)
    if words in _KEYS:
        return [Action("key", keys=_KEYS[words])]
    return None


def _whole_or_chord(words: str, shortcuts: dict[str, str]) -> list[Action] | None:
    chord = shortcuts.get(_SHORTCUTS[words])
    return [Action("key", keys=chord)] if chord else None


def _press(verb: str, what: str, snapshot: Snapshot, has_app: Callable[[str], bool]) -> list[Action] | None:
    element, quality = find(what, snapshot.elements)
    how = {"double click": "double", "right click": "right"}.get(verb, "left")
    if verb in _CLICKS and quality < EXACT and (many := _counted(what, snapshot, how) or _listed(what, snapshot, how)):
        return None if element else many  # a loose match of the whole is a second way to read it
    chord = None if verb in {*_STARTS, "select", "choose"} else _chord(what)
    # A key name wins over a loose element match, but never over an exact one.
    if chord and quality < 0.97:
        return [Action("key", keys=chord)]
    if verb in _STARTS and quality < 0.97:
        if has_app(what):
            return [Action("open", app=what)]
        if url := named_site(what):
            return [Action("browse", url=url)]
        if verb != "open":  # "start", "run" and "play" mean too many things for a loose match
            return None
    if element is None:
        return None
    wanted = {"check": True, "tick": True, "uncheck": False, "untick": False}.get(verb)
    if wanted is not None and element.checked is wanted:
        return [Action("say", text=f"{element.name} is already {'on' if wanted else 'off'}.")]
    return [Action("click", id=element.id, how=how)]


def _exact(name: str, snapshot: Snapshot) -> Element | None:
    element, quality = find(name, snapshot.elements)
    return element if quality >= EXACT else None


def _counted(what: str, snapshot: Snapshot, how: str) -> list[Action] | None:
    """"press next three times": a reflex that may press the same thing again, because the user counted."""
    match = _TIMES.match(what)
    element = _exact(match["what"], snapshot) if match else None
    if not (match and element):
        return None
    times = 2 if match["w"] else _count(match["n"])
    return [Action("repeat", name=element.name, times=times, how=how)]


def _listed(what: str, snapshot: Snapshot, how: str) -> list[Action] | None:
    """"press 1, 2 and 3": one click each. Pieces are joined again where the joined words are a name
    themselves, and when that leaves two ways to read it, it is not clear."""
    parts = _AND.split(what)  # name, separator, name, ...
    names, joins = parts[::2], parts[1::2]
    if len(names) < 2:
        return None
    found: list[Element] = []
    start = 0
    while start < len(names):
        runs = (names[start] + "".join(joins[k] + names[k + 1] for k in range(start, end)) for end in range(start, len(names)))
        fits = [(end, element) for end, run in enumerate(runs, start) if (element := _exact(run, snapshot))]
        if len(fits) != 1:
            return None
        start, element = fits[0][0] + 1, fits[0][1]
        found.append(element)
    return [Action("click", id=element.id, how=how) for element in found] if len(found) > 1 else None


def _until(what: str, until: str, snapshot: Snapshot) -> list[Action] | None:
    """"keep pressing next until finish": a reflex, see reflex.py."""
    element = _exact(what, snapshot)
    return [Action("repeat", name=element.name, until=until, times=0)] if element else None


def _focus(what: str, snapshot: Snapshot) -> list[Action] | None:
    if window := find_window(what, snapshot.windows):
        return [Action("focus_window", title=window.title)]
    element, _ = find(what, snapshot.elements)
    return [Action("click", id=element.id)] if element else None


def _arrange(place: str, what: str, screen: str, snapshot: Snapshot) -> list[Action] | None:
    window = find_window(what, snapshot.windows) if what else snapshot.window
    if window is None:
        return None
    if screen and snapshot.screens and not find_screen(screen, snapshot.screens, snapshot.screen):
        return [Action("say", text=f"I am not sure which screen you mean. {describe(snapshot.screens, snapshot.screen)}")]
    return [Action("window", to=place, title=window.title if what else "", screen=screen)]


def _chord(what: str) -> str | None:
    words = normalise_words(what).removeprefix("the ").removesuffix(" key")
    if words in _KEYS:
        return _KEYS[words]
    parts = words.split()
    mods = []
    while parts and parts[0] in _MODIFIERS:
        mods.append(_MODIFIERS[parts.pop(0)])
    rest = " ".join(parts)
    key = _KEYS.get(rest) or (rest if re.fullmatch(r"[a-z0-9]|f\d{1,2}|up|down|left|right", rest) else None)
    if not key or (not mods and len(key) == 1):  # "press 7" means a button, not a keystroke
        return None
    return "+".join([*mods, key])


def _count(word: str | None) -> int:
    if not word:
        return 1
    return min(int(word), 50) if word.isdigit() else _COUNTS[word]
