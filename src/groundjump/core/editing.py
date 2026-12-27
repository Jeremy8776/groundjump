"""Apps and pages for making documents, where one yes covers the ordinary edits.

Slides, texts and tables take dozens of small steps, and each of them can be undone. Asking for every one teaches
people to say yes without reading. So the questions about typing, Enter, deleting on the page and clicks that cannot
be read become ONE question here, see safety.check. It holds until Groundjump ends, for that program, or for that one
document in a browser. What reaches other people or cannot be undone still asks every time.

A page chooses its own title, so in a browser the address decides. Only when the bar cannot be read does the title.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import safety_words as words
from . import web
from .elements import Snapshot, Window

_PAGES = re.compile(
    r"^(?:docs\.google\.com/(?:presentation|document|spreadsheets|drawings)/|(?:www\.)?canva\.com/design/|(?:www\.)?figma\.com/(?:design|file|slides|board)/"
    r"|(?:powerpoint|word|excel)\.cloud\.microsoft/|[\w-]+\.officeapps\.live\.com/|excalidraw\.com/|gamma\.app/docs/|app\.pitch\.com/|pitch\.com/)"
)
_DIALOG_SIZE = 40  # elements. A window with more is not a question
_TITLES = re.compile(r" - (?:Google (?:Slides|Docs|Sheets|Drawings)|Canva)(?: |$)")


def document(app: str, window: Window | None, snapshot: Snapshot) -> str:
    """A name for what is being edited, the same for as long as it is the same thing. "" when this is no editor."""
    if window is None or window.framed or _dialog(window, snapshot):
        return ""
    if app in words.EDITORS or any(app.startswith(name) for name in words.DRAWING_APPS):
        return f"{app}:{window.pid or window.id}"  # with its dialogs, which are windows of their own
    if app not in words.BROWSERS:
        return ""
    if (url := address(snapshot)) is None:
        return f"{app}:{window.title}" if _TITLES.search(window.title) else ""
    parts = urlsplit(url)
    page = f"{(parts.hostname or '').casefold()}{parts.path}"
    return f"{app}:{'/'.join(page.split('/')[:4])}" if _PAGES.match(page) else ""


def address(snapshot: Snapshot) -> str | None:
    """Where the address bar of this browser says it is, "" when that is no address, or None without a bar."""
    for e in snapshot.elements:
        if e.role in {"edit", "combobox"} and words.ADDRESS_BAR.search(words.plain(e.name)):
            return web.typed(e.value)
    return None


def _dialog(window: Window, snapshot: Snapshot) -> bool:
    """A dialog for files, where deleting deletes a file and not something on the page, or one about unsaved work."""
    if words.FILE_DIALOG.fullmatch(words.plain(window.title)):
        return True
    if len(snapshot.elements) > _DIALOG_SIZE:
        return False
    named = [(e.role, words.plain(e.name)) for e in snapshot.elements]
    files = any(words.DELETES_FILE.search(name) for role, name in named if role in {"text", "pane", "group", "window"})
    return files or any(words.UNSAVED.search(name) for role, name in named if role != "document")
