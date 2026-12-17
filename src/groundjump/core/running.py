"""Where writing or opening something runs a program: terminals, boxes that take commands, and files.

A terminal is not the only place that runs what is typed. The address bar of Explorer, the Start menu and the
terminal inside a code editor do it too. Opening a file can also start one, and Explorer hides the ending that
would say so. Pure: it only says what it found, and safety.py decides what that means.

Every doubt about a file counts as a program, unless the user named that file.
"""

from __future__ import annotations

import re

from . import safety_words as words
from .elements import Element, Rect, Snapshot, Window, clip
from .safety_words import plain

EDITABLE = frozenset({"edit", "document", "combobox", "spinner"})
_UNCLEAR = frozenset({"pane", "window", "document", "custom", "group"})
_ITEMS = frozenset({"listitem", "dataitem"})
_ENDING = re.compile(r"\.(\w{1,12})$")
_NAME = re.compile(r"\w[\w&+'-]*(?: \w[\w&+'-]*)*")


def terminal(field: Element | None, app: str) -> str:
    """The terminal that has the keyboard, in words, or ""."""
    if app in words.TERMINALS:
        return "a terminal"
    if app in words.CODE_EDITORS and field and words.TERMINAL_PANE.match(plain(field.title)):
        return "the terminal of this editor"
    return ""


def maybe_terminal(field: Element | None, app: str) -> bool:
    """A code editor that does not say which part of it has the keyboard."""
    return app in words.CODE_EDITORS and (field is None or not field.title or field.role in _UNCLEAR)


def box(field: Element | None, window: Window | None, app: str) -> str:
    """A box whose text is run when Enter is pressed, in words, or ""."""
    if app == "explorer" and window and plain(window.title) in words.RUN_BOX:
        return "the Run box"
    if app == "explorer" and field and field.role in EDITABLE and words.FOLDER_BAR.fullmatch(plain(field.title)):
        return "the address bar of Explorer, which also runs commands"
    if app in words.LAUNCHERS and (field is None or field.role in EDITABLE):
        return "the search for apps, which also runs commands"
    return ""


def only_a_name(text: str, app: str) -> bool:
    """In the Start menu, the name of an app or a setting. Opening an app needs no yes elsewhere either."""
    return app in words.LAUNCHERS and (not text or _NAME.fullmatch(text) is not None)


def catastrophic(text: str) -> str:
    """What a command that may never run would do, or ""."""
    return next((effect for pattern, effect in words.CATASTROPHIC if pattern.search(text)), "")


# -------------------------------------------------------------------- files


def opens(target: Element | None, snapshot: Snapshot, app: str, said: str) -> str:
    """What a double click or Enter on `target` in a file manager may start, in words, or ""."""
    if app not in words.FILE_MANAGERS:
        return ""
    if target is None:
        return "what is selected, and I cannot read what that is"
    item = target if target.role in _ITEMS else _row_of(target, snapshot)
    return _starts(item, snapshot, app, said) if item else ""


def opens_selected(snapshot: Snapshot, app: str, said: str) -> str:
    """The same for "Open" in a menu, which does not say what it opens."""
    if app not in words.FILE_MANAGERS:
        return ""
    chosen = [e for e in snapshot.elements if e.selected and e.role in _ITEMS]
    if not chosen:
        return "what is selected, and I cannot read what that is"
    return next((found for e in chosen if (found := _starts(e, snapshot, app, said))), "")


def download(target: Element, app: str) -> str:
    """A program in a browser, or the button that opens whatever was downloaded."""
    if app not in words.BROWSERS or target.role in EDITABLE or target.role in {"text", "tab"}:
        return ""
    found = words.DOWNLOADED.fullmatch(plain(target.title)) or words.PROGRAM_NAME.search(target.title.casefold())
    return target.describe() if found else ""


def _starts(item: Element, snapshot: Snapshot, app: str, said: str) -> str:
    name = f'"{clip(item.title, 80)}"'
    ending = _ENDING.search(item.title.casefold())
    kind = plain(_type_of(item, snapshot))
    if (ending and ending[1] in words.PROGRAM_ENDINGS) or words.PROGRAM_TYPE.search(kind):
        return f"{name}, which is a program"
    # Explorer may hide the real ending, so there "invoice.pdf" can be a program as well
    sure = (kind and not words.SHORTCUT_TYPE.search(kind)) or (ending and app != "explorer")
    named = plain(item.title) and f" {plain(item.title)} " in f" {plain(said)} "
    return "" if sure or named else f"{name}, which may be a program"


def _type_of(item: Element, snapshot: Snapshot) -> str:
    """The Type column of Explorer, in the same row. "" when the view does not show it."""
    for e in snapshot.elements:
        if e.role == "edit" and plain(e.name) in words.TYPE_COLUMN and _within(e, item):
            return e.value
    return ""


def _row_of(target: Element, snapshot: Snapshot) -> Element | None:
    """The item that a name or a date inside it belongs to."""
    return next((e for e in snapshot.elements if e.role in _ITEMS and _within(target, e)), None)


def _within(inner: Element, outer: Element) -> bool:
    return bool(inner.rect and outer.rect and outer.rect.contains(Rect(*inner.rect.center, 0, 0)))
