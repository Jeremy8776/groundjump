"""What went wrong in the overlay, for `groundjump doctor` and for whoever looks for the cause.

Only the kind of an error and the place in a program are kept, never its text: that could quote the screen. A missing
part is the exception, because its name is the whole message and comes from the program itself.
"""

from __future__ import annotations

import contextlib
import re
import time
from pathlib import Path, PureWindowsPath

from ..config import HOME

PLACE = HOME / "overlay-problems.txt"
_AT = re.compile(r'^\s*File "(?P<file>[^"]+)", line (?P<line>\d+)', re.M)
_KIND = re.compile(r"^(?P<kind>[A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning))(?::|$)", re.M)
_MISSING = re.compile(r"^ModuleNotFoundError: (No module named '[\w.]+')", re.M)


def write(what: str, place: Path | None = None) -> None:
    place = place or PLACE
    with contextlib.suppress(OSError):
        place.parent.mkdir(exist_ok=True)
        with place.open("a", encoding="utf-8") as file:
            file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {what}\n")


def ended(code: int | None, printed: str) -> str:
    """Why the process ended, from its exit code and what it printed as an error."""
    if missing := _MISSING.findall(printed):
        return missing[-1]
    kinds, places = _KIND.findall(printed), _AT.findall(printed)
    if kinds and places:
        file, line = places[-1]
        return f"{kinds[-1]} at {PureWindowsPath(file).name}:{line}"  # it knows both kinds of slashes
    if kinds:
        return kinds[-1]
    if code is None:
        return "no answer"
    return f"ended with code {code if abs(code) < 1000 else hex(code & 0xFFFFFFFF)}"  # Windows gives crashes in hex


def latest(place: Path | None = None) -> str:
    """The last line that was kept, or ""."""
    try:
        lines = (place or PLACE).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    return next((line for line in reversed(lines) if line.strip()), "")
