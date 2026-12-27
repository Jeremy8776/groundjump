"""What the user calls it. Asked at the first start, changed by saying "can I call you Jarvis?".

The name also wakes the open microphone, so a word that is part of ordinary orders cannot be one.
A name that was spoken is kept the way speech recognition wrote it, because it will write it that
way again.
"""

from __future__ import annotations

import re
from pathlib import Path

from .config import HOME, ConfigError, keep, recall
from .core.fastpath import clean, is_no, is_stop, is_yes, normalise_words, opens_an_order

DEFAULT = "Groundjump"
CHOICE = HOME / "name.txt"
_CALL = re.compile(
    r"^(?:(?:can|may|could|shall|should) (?:i|we) (?:just )?call you|"
    r"(?:ill|i will|im going to|i am going to|i want to|i would like to|id like to|let me|lets) (?:just )?call you|"
    r"(?:change|set) your name to|(?:from now on )?your (?:new )?name is(?: now)?|rename yourself(?: to| as)?|call yourself|"
    r"(?:from now on )?(?:youre|you are)(?: now)? called) (?P<name>.+)$"
)
_ASKS = re.compile(r"^(?:whats|what is|tell me) your name$|^what (?:are you called|do i call you|should i call you)$")
_TAIL = re.compile(r" (?:from now on|from here on|instead|now|then|ok|okay|please)$")
_NOT_A_NAME = set(
    "back later tomorrow tonight again you me it that this him her them us something anything else what who sir "
    "a an the and or not bigger smaller hide quit exit help mic microphone".split()
)


def asked(text: str) -> str | None:
    """The name the user wants to give, "" when they ask what it is, or None for any other order."""
    words = normalise_words(clean(text))
    if _ASKS.match(words):
        return ""
    if not (match := _CALL.match(words)):
        return None
    name = match["name"]
    while (shorter := _TAIL.sub("", name)) != name:
        name = shorter
    return name.title()


def problem(name: str) -> str:
    """Why this cannot be the name, or "" when it can."""
    words = normalise_words(name).split()
    if not words or len(words) > 3 or len(name) > 30:
        return "A name has one to three words, and 30 letters at most."
    if len("".join(words)) < 3 or not re.fullmatch(r"[^\W_]+", "".join(words)):
        return "That is too short to hear well. Use at least three letters."
    plain = " ".join(words)
    if is_stop(plain) or is_yes(plain) or is_no(plain) or opens_an_order(words[0]) or words[0] in _NOT_A_NAME:
        return f'"{name}" already means something in an order, so I could not tell them apart.'
    return ""


def without(text: str, name: str) -> str:
    """A typed order, without the name in front of it."""
    return re.sub(rf"^\s*(?:hey |hi |ok |okay )?{re.escape(name)}\b[\s,.:;!?-]*(?=\S)", "", text, flags=re.I)


def remembered(path: Path | None = None) -> str:
    """Checked again, because the file may have been edited by hand, and the model is told the name."""
    name = recall(path or CHOICE)
    return "" if problem(name) else name


def remember(name: str, path: Path | None = None) -> None:
    try:
        keep(path or CHOICE, name)
    except OSError as exc:
        raise ConfigError(f"could not remember the name: {exc}") from exc
