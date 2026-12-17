"""Groundjump's own settings, which only the user may change.

The settings file holds the permission mode, the trusted tools and where the screen text goes. A model that could
write it in a text editor could give itself more rights at the next start. So any step that may write there is a question
in every mode. Pure. It goes by names, because a window rarely shows the whole path: a `config.toml` of another
program is asked about too.
"""

from __future__ import annotations

import re

from .actions import Action
from .elements import Element, Snapshot, Window

_FOLDER = re.compile(r"\.groundjump\b", re.I)
_TITLE = re.compile(r"(?:^|[\\/*\s])(?:config|groundjump)\.toml\b|\.groundjump\b", re.I)
_PATH = re.compile(r"(?:^|[\\/\"])(?:config|groundjump)\.toml\"?$|\.groundjump\b", re.I)
_WRITES = frozenset({"click", "click_at", "drag", "paint", "set", "type", "key"})
_PATH_LENGTH = 400  # a longer value is a text that only mentions the folder


def settings(action: Action, window: Window | None, target: Element | None, snapshot: Snapshot) -> bool:
    """Whether this step may change them."""
    if action.do == "call":
        return bool(_FOLDER.search(str(action.args)))
    if action.do not in _WRITES:
        return False
    if window and _TITLE.search(window.title):
        return True
    if (target and _TITLE.search(target.title)) or _PATH.search(action.text.strip()):
        return True
    fields = (e.value for e in snapshot.elements if e.role in {"edit", "combobox"})  # the name in a Save dialog
    return any(len(value) < _PATH_LENGTH and _PATH.search(value.strip()) for value in fields)
