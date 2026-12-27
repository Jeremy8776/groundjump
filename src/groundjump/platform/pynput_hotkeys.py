"""Global keys for macOS and Linux (X11), with pynput. UNTESTED: written without such a machine.

Unlike the Windows version, the talk key is not swallowed, so the app in front also sees it.

Invariants: `start` only returns when keys are really being listened to. Keys that Groundjump sends itself never stop its
task or start the microphone. When it is not certain who pressed a key, it counts as the user's.
"""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable
from typing import Any

from .base import Hotkeys, KeyBindings, KeyHandlers, PlatformError

READY_S = 3.0  # to start listening
DIES_S = 0.2  # a listener that the system refused says that it is ready, and ends right after
OWN_S = 0.3  # how long after sending a key it can still come by here
_SAME = {"escape": "esc", "return": "enter", "del": "delete"}
_ADVICE = {"darwin": "Allow this terminal in System Settings, Privacy & Security, in both Accessibility and Input Monitoring, then open it again"}
_X11 = "Check that your X server has the RECORD extension: xdpyinfo -ext RECORD"
_NAMES = {"pageup": "page_up", "pagedown": "page_down", "win": "cmd", "option": "alt", "control": "ctrl"}


def to_pynput(keys: str) -> str:
    """ "ctrl+alt+y" -> "<ctrl>+<alt>+y"."""
    parts = [_NAMES.get(p, p) for p in keys.casefold().replace(" ", "").split("+")]
    return "+".join(p if len(p) == 1 else f"<{p}>" for p in parts)


def _listens(listener: Any) -> bool:
    """pynput's `wait` never returns when the listener fails before it is ready, so it waits on a thread of its own. And
    `running` stays true after the system refused it, so only a living thread counts."""
    waiting = threading.Thread(target=listener.wait, name="groundjump-keys-ready", daemon=True)
    waiting.start()
    waiting.join(READY_S)
    if waiting.is_alive():
        return False
    threading.Thread.join(listener, DIES_S)  # pynput's own join would wait for its last event
    return bool(listener.is_alive())


def _main(keys: str) -> str:
    """The key itself, without Ctrl and the like: "ctrl+shift+Escape" -> "esc"."""
    name = keys.casefold().replace(" ", "").split("+")[-1]
    return _SAME.get(name, name)


class OwnKeys:
    """What Groundjump is pressing itself right now. The backend says so, and the listener asks, on its own thread."""

    def __init__(self) -> None:
        self._until: dict[str, float] = {}

    def marking(self, keys: str, guard: Callable[[], None]) -> Callable[[], None]:
        """`guard`, which runs right before each press, and then notes the press. Not any earlier: it can take
        seconds until the user has let go of Ctrl."""
        name = _main(keys)

        def check() -> None:
            guard()
            self._until[name] = time.monotonic() + OWN_S

        return check

    def sends(self, keys: str) -> bool:
        return time.monotonic() < self._until.get(_main(keys), 0.0)


class PynputHotkeys(Hotkeys):
    def __init__(self, own: OwnKeys | None = None) -> None:
        self._own = own or OwnKeys()
        self._tells = sys.platform == "darwin"  # who sent a key. X11 gives keys sent through XTEST as real ones
        self._listener: Any = None

    def _is_own(self, keys: str, injected: bool) -> bool:
        return self._own.sends(keys) and (injected or not self._tells)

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

        def pressed(key: Any, injected: bool = False) -> None:
            nonlocal talking
            plain = self._listener.canonical(key)
            for hotkey in hotkeys:
                hotkey.press(plain)
            if key == keyboard.Key.esc and handlers.busy() and not self._is_own("esc", injected):
                handlers.stop()
            if talk is not None and plain == talk and not talking and not self._is_own(bindings.talk, injected):
                talking = True
                handlers.talk(True)

        def released(key: Any) -> None:
            nonlocal talking
            plain = self._listener.canonical(key)
            for hotkey in hotkeys:
                hotkey.release(plain)
            if talking and plain == talk:  # whoever let go: a microphone that stays open is worse
                talking = False
                handlers.talk(False)

        self._listener = keyboard.Listener(on_press=pressed, on_release=released)
        self._listener.start()
        if not _listens(self._listener):
            self._listener = None  # stopping one that never got ready would wait for ever
            raise PlatformError(f"the stop key does not work, so I will not start. {_ADVICE.get(sys.platform, _X11)}")
        return []

    def close(self) -> None:
        if self._listener:
            self._listener.stop()
