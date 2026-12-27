"""What pressing something is likely to do, by its name alone. Pure. The words are in safety_words.py.

A button is a command, so a risky word counts anywhere in its name. A link or a row in a list is mostly the name of what it
opens, so there the word has to stand where a command has it. Every doubt counts as a command.
"""

from __future__ import annotations

from . import safety_words as words
from .safety_words import plain


def risky(name: str, role: str) -> str:
    """Category of danger in a control's name, or "". """
    text = " ".join(words.HARMLESS.sub(" ", plain(name)).split())
    if role in {"edit", "document", "combobox", "text", "tab"}:
        return ""
    if role == "link" or role in words.ROWS:
        text = _command_in(text, name, role)
    elif text in words.WHOLE:
        return words.WHOLE[text]
    for category, pattern in words.RISKY.items():
        if pattern.search(text):
            return category
    return ""


def _command_in(text: str, name: str, role: str) -> str:
    """What is left to look for in a link or a row. These are mostly the names of what they open, so a risky word counts
    where a command has it: at the start. In a short link it counts anywhere, but not in a question such as "How to sell"."""
    if role in {"link", "treeitem"} and words.TRASH_FOLDER.fullmatch(text):
        return ""
    text = " ".join(words.THINGS.sub(" ", text).split())
    begins = _begins_a_command(text)
    if role == "link":
        short = len(text.split()) <= 6
        return text if begins or (short and not words.HEADLINE.match(text)) else ""
    if not begins or text.startswith("payment ") or words.FILE_NAME.fullmatch(name.strip()):
        return ""
    return text if len(text.split()) <= 4 or words.STRONG.match(text) else ""


def _begins_a_command(text: str) -> bool:
    """Also after words such as "yes" or "click here to"."""
    while text:
        if any(pattern.match(text) for pattern in words.RISKY.values()):
            return True
        first, _, text = text.partition(" ")
        if first not in words.FILLER:
            return False
    return False
