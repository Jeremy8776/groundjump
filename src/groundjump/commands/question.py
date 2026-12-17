"""The words of the question before a command runs: every argument by name, and never a silent cut.

The bubble has little room, so long values are shortened there, and it says by how much. The terminal shows all
of it. Short values come first: a recipient must not hide behind a long text.
"""

from __future__ import annotations

import json
from typing import Any

LONG = 160  # characters of one value
ROOM = 1100  # characters of all of them together. The bubble cuts at 1500, see overlay/speech.py


def describe(args: dict[str, Any]) -> tuple[str, str]:
    """(short, whole). Both are the same when nothing had to be left out."""
    values = sorted(_flat(args), key=lambda pair: len(pair[1]))
    if not values:
        return "nothing else", "nothing else"
    whole = ", ".join(f"{name} = {value}" for name, value in values)
    shown, used = [], 0
    for name, value in values:
        cut = len(value) - LONG
        line = f"{name} = {value}" if cut <= 0 else f"{name} = {value[:LONG]}... ({cut} more characters)"
        if used + len(line) > ROOM:
            break
        shown.append(line)
        used += len(line) + 2
    if left := len(values) - len(shown):
        shown.append(f"AND {left} MORE THAT DO NOT FIT HERE")
    short = ", ".join(shown)
    return (short, whole) if short == whole else (f"{short}. The terminal shows all of it", whole)


def _flat(value: Any, name: str = "") -> list[tuple[str, str]]:
    """Nested arguments one by one, such as message.bcc, so that none is out of sight inside another."""
    if isinstance(value, dict) and value:
        return [pair for key, inner in value.items() for pair in _flat(inner, f"{name}.{visible(str(key))}".lstrip("."))]
    if isinstance(value, list) and value:
        return [pair for n, inner in enumerate(value, 1) for pair in _flat(inner, f"{name}[{n}]")]
    return [(name, visible(json.dumps(value, ensure_ascii=False)))]


def visible(text: str) -> str:
    """Characters that hide text or turn it around are written out."""
    return "".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in text)
