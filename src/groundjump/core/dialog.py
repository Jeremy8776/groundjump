"""What a small window asks, by its own words: "Delete 3 files?", or that something is not saved. Pure.

"OK" and "No" say nothing by themselves, so the text around them has to say what they do.
"""

from __future__ import annotations

from . import safety_words as words
from .elements import EDITABLE, Element, Snapshot
from .risk import risky
from .safety_words import plain

SIZE = 40  # elements. A window with more is not a question
_SENTENCE = 200  # characters. A longer text is an article, not a question


def risk(snapshot: Snapshot) -> tuple[str, str] | None:
    """The category of danger that it talks about, and the text that does."""
    if len(snapshot.elements) > SIZE:
        return None
    return next(((category, text) for text in texts(snapshot) if (category := risky(text, "button"))), None)


def texts(snapshot: Snapshot) -> list[str]:
    """What the window says, without its buttons."""
    title = [snapshot.window.title] if snapshot.window else []
    return title + [e.name for e in snapshot.elements if e.role in {"text", "pane", "group", "window", "document"}]


def loses(name: str, snapshot: Snapshot) -> bool:
    """A bare "No" or "Leave" in a window that says that something is not saved."""
    return plain(name) in words.LOSES and _unsaved(snapshot)


def _unsaved(snapshot: Snapshot) -> bool:
    return any(len(text) <= _SENTENCE and words.LOSES_WORK.search(plain(text)) for text in texts(snapshot))


def answers_unsaved(field: Element | None, snapshot: Snapshot) -> bool:
    """Whether a letter could press "No" or "Don't save": a small window asks about unsaved work, and no field takes the letter."""
    if (field and field.role in EDITABLE) or len(snapshot.elements) > SIZE or not _unsaved(snapshot):
        return False
    names = [plain(e.title) for e in snapshot.elements if e.role == "button"]
    return any(name in words.LOSES or words.UNSAVED.search(name) for name in names)
