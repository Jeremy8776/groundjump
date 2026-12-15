"""How large Groundjump writes on the screen. Kept when the user changes it, for the next start."""

from __future__ import annotations

import logging
from pathlib import Path

from .config import HOME, keep, recall
from .core.shown import SIZES

log = logging.getLogger("groundjump")
CHOICE = HOME / "text-size.txt"


def remembered(path: Path | None = None) -> int | None:
    """None when nothing usable was kept. 0 is the smallest size."""
    text = recall(path or CHOICE)
    return int(text) if text.isascii() and text.isdigit() and int(text) < SIZES else None


def remember(size: int, path: Path | None = None) -> None:
    """Never raises: the size has changed already, and only the next start would not know."""
    try:
        keep(path or CHOICE, str(size))
    except OSError as exc:
        log.warning("could not remember the text size: %s", exc)
