"""What pressing something is likely to do, by its name alone. Pure. The words are in safety_words.py.

A risky word counts anywhere in a name, whatever it is the name of. There are two exceptions, both for what is mostly
called after the thing that it opens:
- a link or a row whose whole name is clearly that of a thing: an email, a file, a channel, a page about something;
- a link of more than six words, which is a headline unless it begins like a command.

Invariant: every doubt counts as a command. "Drop it like it's hot" may be a song, and it gets a question.
"""

from __future__ import annotations

import re

from . import safety_words as words
from .safety_words import plain

_LONG = 6  # words. A longer link is a headline


def risky(name: str, role: str) -> str:
    """Category of danger in a control's name, or "". """
    whole = plain(name)
    if role in {"edit", "document", "combobox", "text", "tab"} or words.HARMLESS_WHOLE.fullmatch(whole):
        return ""
    text = " ".join(words.HARMLESS.sub(" ", whole).split())
    if role == "link" or role in words.ROWS:
        if _names_a_thing(name, text, role):
            return ""
        if role == "link" and len(text.split()) > _LONG:  # "Are you ready? Subscribe today" is an advert
            sentences = [plain(name), *map(plain, re.split(r"[?!\n]", name))]
            if not any(_begins_a_command(" ".join(words.THINGS.sub(" ", s).split())) for s in sentences):
                return ""
    elif text in words.WHOLE:
        return words.WHOLE[text]
    return _command(text)


def _command(text: str) -> str:
    return next((category for category, pattern in words.RISKY.items() if pattern.search(text)), "")


def _names_a_thing(name: str, text: str, role: str) -> bool:
    """Whether this can only be the name of what it opens. `text`: the name in plain words."""
    name = name.strip()
    if role in {"link", "treeitem"} and words.TRASH_FOLDER.fullmatch(text):
        return True
    if words.THING.fullmatch(text) or words.FILE_NAME.fullmatch(name) or words.CHANNEL.fullmatch(name):
        return True
    if words.HOW_TO.fullmatch(name):  # one question and nothing after it: "How to pay, and buy it" does more than ask
        return not _tells_to_act(text)
    return role in words.ROWS and _is_a_message(name)


def _is_a_message(name: str) -> bool:
    """An email or a chat in a list: who, about what, and when. Not when it begins with something to do."""
    if words.ANSWER.match(name):
        return True
    if state := words.MAIL_STATE.match(name):
        return bool(words.MAIL_BODY.match(name, state.end())) and not _tells_to_act(plain(name[state.end():]))
    first, *rest = re.split(r"[,;\n|·•]", name)
    if _command(plain(first)) or not plain(first) or words.WHEN.fullmatch(first) or any(_tells_to_act(plain(part)) for part in rest):
        return False
    return any(words.ANSWER.match(part) for part in rest) or (len(rest) > 1 and any(words.WHEN.fullmatch(part) for part in rest))


def _tells_to_act(text: str) -> bool:
    """Whether a part of it begins like a command, however long it is. An email called "Pay the invoice" does too, and gets a question."""
    parts = re.split(r"\b(?:and|or|then)\b", words.THINGS.sub("-", text))
    return any(_begins_a_command(part.strip()) for part in parts)


def _begins(text: str) -> bool:
    return any(pattern.match(text) for pattern in words.RISKY.values())


def _begins_a_command(text: str) -> bool:
    """Also after words such as "yes" or "click here to"."""
    while text:
        if _begins(text):
            return True
        first, _, text = text.partition(" ")
        if first not in words.FILLER:
            return False
    return False
