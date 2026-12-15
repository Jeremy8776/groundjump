"""Global keys for macOS and Linux (X11), with pynput. UNTESTED: written without such a machine.

Unlike the Windows version, the talk key is not swallowed, so the app in front also sees it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .base import Hotkeys, KeyBindings, KeyHandlers, PlatformError

_NAMES = {"pageup": "page_up", "pagedown": "page_down", "win": "cmd", "option": "alt", "control": "ctrl"}


def to_pynput(keys: str) -> str:
    """ "ctrl+alt+y" -> "<ctrl>+<alt>+y"."""
    parts = [_NAMES.get(p, p) for p in keys.casefold().replace(" ", "").split("+")]
    return "+".join(p if len(p) == 1 else f"<{p}>" for p in parts)


class PynputHotkeys(Hotkeys):
    def __init__(self, sending_esc: Callable[[], bool] = lambda: False) -> None:
        self._sending_esc = sending_esc
        self._listener: Any = None

    def start(self, bindings: KeyBindings, handlers: KeyHandlers) -> list[str]:
        from pynput import keyboard

        chords = {
            bindings.stop: handlers.stop,
            bindings.command_bar: handlers.command_bar,
            bindings.approve: handlers.approve,
            bindings.deny: handlers.deny,
        }
        hotkeys = [keyboard.HotKey(keyboard.HotKey.parse(to_pynput(k)), call) for k, call in chords.items() if k]
        talk = keyboard.HotKey.parse(to_pynput(bindings.talk))[-1] if bindings.talk else None
        talking = False

        def pressed(key: Any) -> None:
            nonlocal talking
            plain = self._listener.canonical(key)
            for hotkey in hotkeys:
                hotkey.press(plain)
            if key == keyboard.Key.esc and handlers.busy() and not self._sending_esc():
                handlers.stop()
            if talk is not None and plain == talk and not talking:
                talking = True
                handlers.talk(True)

        def released(key: Any) -> None:
            nonlocal talking
            plain = self._listener.canonical(key)
            for hotkey in hotkeys:
                hotkey.release(plain)
            if talking and plain == talk:
                talking = False
                handlers.talk(False)

        self._listener = keyboard.Listener(on_press=pressed, on_release=released)
        self._listener.start()
        self._listener.wait()
        if not self._listener.running:
            raise PlatformError("the stop key could not be set up, so I will not start")
        return []

    def close(self) -> None:
        if self._listener:
            self._listener.stop()
