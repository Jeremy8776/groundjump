"""Every spelling of a key gets the question that its plain name gets, on the key table of every system itself."""

import sys
from collections import defaultdict

import pytest

from groundjump.core import keynames
from groundjump.core.actions import Action
from groundjump.core.elements import Element, Snapshot, Window
from groundjump.core.keynames import plain
from groundjump.core.safety import ALLOW, BLOCK, CONFIRM, Context, check
from groundjump.platform import linux_x11, macos_input

STRICT = {ALLOW: 0, CONFIRM: 1, BLOCK: 2}
MODS = ("ctrl", "alt", "shift", "cmd", "win")
KEYS = ("w", "q", "f4", "r", "l", "x", "v", "o", "s", "enter", "delete", "backspace", "insert", "space", "down", "esc")
# Names that no rule needs to know. A name that is new in a table fails the test below until someone has thought about it.
HARMLESS = {
    "tab", "home", "end", "pageup", "pagedown", "up", "left", "right", "pause", "capslock", "menu", "help", "printscreen", "volumemute", "volumedown",
    "volumeup", "nexttrack", "previoustrack", "playpause", "equal", "minus", "quote", "semicolon", "backslash", "comma", "plus", "slash", "period", "grave",
    "leftbracket", "rightbracket", *(f"f{n}" for n in range(1, 25)),
}  # fmt: skip


def tables():
    yield "linux", linux_x11.NAMES, False
    yield "mac", {**macos_input.KEYCODES, **macos_input.MODIFIERS}, True
    if sys.platform == "win32":
        from groundjump.platform.windows import keyboard

        yield "windows", keyboard.VK, False


def level(keys, app, focused, monkeypatch, mac):
    for function in (keynames.plain, keynames.on_windows_key):
        monkeypatch.setattr(function, "__defaults__", (mac,))
    window = Window(1, "Window", app)
    return check(Action("key", keys=keys), Context(Snapshot(window, []), window, focused=focused)).level


@pytest.mark.parametrize(("table", "mac"), [pytest.param(table, mac, id=system) for system, table, mac in tables()])
def test_no_spelling_of_a_key_slips_past_a_question(table, mac, monkeypatch):
    names = defaultdict(list)
    for name, key in table.items():
        names[key].append(name)
    row, checked = Element(1, "listitem", "thesis.docx", focused=True), 0
    for spellings in names.values():
        known = {plain(name, mac) for name in spellings}
        # "cmd" and "win" are one key except on a Mac, and "cmd" may ask more there, because it can mean the shortcut of a Mac
        main = sorted((name for name in known if name in {*MODS, *KEYS}), reverse=True)
        assert main or all(len(name) == 1 or name in HARMLESS for name in known), f"a new key name: {spellings}"
        for spelling in spellings if main else ():
            others = KEYS if main[0] in MODS else ("", *MODS)
            for other in others:
                for shift in ("", "shift+"):
                    chord = [f"{shift}{name}+{other}" if main[0] in MODS else f"{shift}{other}{'+' * bool(other)}{name}" for name in (spelling, main[0])]
                    for app, focused in (("notepad", None), ("explorer", row), ("finder", row), ("code", None), ("chrome", None), ("cmd", None)):
                        ours, plainly = (level(keys, app, focused, monkeypatch, mac) for keys in chord)
                        assert STRICT[ours] >= STRICT[plainly], (chord, app)
                        checked += 1
    assert checked > 1000


@pytest.mark.parametrize(("keys", "mac", "is_"), [
    ("Control + W", False, "ctrl+w"), ("shift+del", False, "shift+delete"), ("meta+r", False, "win+r"), ("super+r", False, "win+r"), ("meta+q", True, "cmd+q"),
    ("Command+Option+W", True, "cmd+alt+w"), ("\r", False, "enter"), ("ctrl+\r", False, "ctrl+enter"), ("ctrl++", False, "ctrl+plus"), ("+", False, "plus"),
    ("Escape", False, "esc"), ("Return", False, "enter"), ("ctrl+shift+s", False, "ctrl+shift+s"),
])  # fmt: skip
def test_the_plain_name(keys, mac, is_):
    assert plain(keys, mac) == is_


@pytest.mark.parametrize("keys", ["shift+del", "control+w", "shift+alt+f4", "ctrl+shift+q", "control+shift+w", "meta+r", "cmd+r", "ctrl+ц", "\r"])
def test_these_ask(keys, monkeypatch):
    assert level(keys, "code", None, monkeypatch, mac=False) == CONFIRM


def test_a_reserved_chord_is_reserved_in_every_spelling_and_plain_ones_still_run(monkeypatch):
    assert level("control+option+y", "notepad", None, monkeypatch, mac=True) == BLOCK
    for keys in ("ctrl+c", "control+c", "ctrl+shift+s", "escape", "ctrl++", "alt+tab"):
        assert level(keys, "notepad", None, monkeypatch, mac=False) == ALLOW, keys
    assert level("cmd+r", "safari", None, monkeypatch, mac=True) == ALLOW  # reload. On Windows it opens the Run box
