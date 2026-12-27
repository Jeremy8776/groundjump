"""One spelling for every key, so that the safety check and the keyboard mean the same key. Pure.

Each system takes several names for a key: "del" is "delete", and "control+w" closes a window just as "ctrl+w" does.
The rules in safety.py only know one name each, so every chord goes through `plain` first.

Invariants: `plain` never drops a part of a chord, because fewer parts could match a harmless rule. A name that is not
known here stays as it is, and tests/test_keynames.py walks the key table of every system to find those.
"""

from __future__ import annotations

import sys

MAC = sys.platform == "darwin"
MODIFIERS = frozenset({"ctrl", "alt", "shift", "cmd", "win"})
_NAMES = {
    "control": "ctrl", "option": "alt", "opt": "alt", "command": "cmd",
    "del": "delete", "forwarddelete": "delete", "return": "enter", "escape": "esc",
}  # fmt: skip
# Windows turns these characters into the key that types them
_CONTROL = str.maketrans({"\r": "enter", "\n": "enter", "\t": "tab", "\b": "backspace", "\x7f": "backspace", "\x1b": "esc"})


def plain(keys: str, mac: bool = MAC) -> str:
    """ "Control + Del" -> "ctrl+delete"."""
    text = keys.casefold().replace(" ", "").translate(_CONTROL)
    if text == "+":
        return "plus"
    system = {"meta": "cmd" if mac else "win", "super": "cmd" if mac else "win"}
    return "+".join({**_NAMES, **system}.get(part, part) for part in text.replace("++", "+plus").split("+") if part)


def on_windows_key(parts: set[str], mac: bool = MAC) -> set[str]:
    """The same chord with the Windows key by its own name. Except on a Mac, "cmd" presses that key too."""
    return parts if mac else {"win" if part == "cmd" else part for part in parts}


def unclear(parts: set[str]) -> bool:
    """A shortcut with a letter of another alphabet. The keyboard layout decides which key that is: ц is the W of a
    Russian keyboard, and Ctrl+W closes a window."""
    return bool(parts & (MODIFIERS - {"shift"})) and any(len(part) == 1 and not part.isascii() for part in parts)
