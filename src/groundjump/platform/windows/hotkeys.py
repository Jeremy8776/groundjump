"""Global keys on Windows, without a keyboard hook.

A hook would put Python in the path of every key the user types anywhere, and Windows drops
hooks that are slow. RegisterHotKey is delivered by the system itself, works while an
administrator window is in front, and swallows the key. Key release (for push to talk) and a
plain Esc (to stop a running task) are polled, and only while they matter.
"""

from __future__ import annotations

import ctypes
import logging
import threading
from collections.abc import Callable
from ctypes import wintypes as w

from ...config import PLACE
from ..base import Hotkeys, KeyBindings, KeyHandlers, PlatformError
from .keyboard import is_down, parse_chord
from .win32 import kernel32, user32

log = logging.getLogger("groundjump")
_MOD = {0x12: 0x1, 0x11: 0x2, 0x10: 0x4, 0x5B: 0x8}
_NOREPEAT, _WM_HOTKEY, _WM_QUIT = 0x4000, 0x0312, 0x0012
_ESC = 0x1B
_STOP, _TALK, _BAR, _APPROVE, _DENY = 1, 2, 3, 4, 5
_NAMES = {_TALK: "talk", _BAR: "command_bar", _APPROVE: "approve", _DENY: "deny"}  # as they are called in the settings
_ANOTHER_STOP = f'Choose another with stop under [keys] in {PLACE}, for example "ctrl+alt+end"'

user32.RegisterHotKey.argtypes = [w.HWND, ctypes.c_int, w.UINT, w.UINT]
user32.PostThreadMessageW.argtypes = [w.DWORD, w.UINT, w.WPARAM, w.LPARAM]
user32.PeekMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]


class WindowsHotkeys(Hotkeys):
    def __init__(self, sending_esc: Callable[[], bool] = lambda: False) -> None:
        self._sending_esc = sending_esc  # true while Groundjump itself presses Esc
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._problems: list[str] = []
        self._stop_failed = False

    def start(self, bindings: KeyBindings, handlers: KeyHandlers) -> list[str]:
        """A key that cannot be used is also blanked in `bindings`, so that nobody is told to press it."""
        self._check(bindings)
        self._thread = threading.Thread(target=self._run, args=(bindings, handlers), name="hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(3)
        if self._stop_failed or not self._ready.is_set():
            self.close()
            raise PlatformError(
                f"the stop key {bindings.stop} is taken by another app, so I will not start. {_ANOTHER_STOP}"
            )
        return self._problems

    def _check(self, bindings: KeyBindings) -> None:
        """A mistake in the settings is found here, by name. On the thread it would look like a stop key that is taken."""
        if not bindings.stop:
            raise PlatformError(f"there is no stop key, so I will not start. {_ANOTHER_STOP}")
        for name, keys in list(vars(bindings).items()):
            try:
                if keys:
                    parse_chord(keys)
            except PlatformError as exc:
                wrong = f'{name} = "{keys}" under [keys] in {PLACE} is not a key: {exc}'
                if name == "stop":
                    raise PlatformError(f"{wrong}. Without a stop key I will not start. {_ANOTHER_STOP}") from exc
                self._problems.append(f"{wrong}. Until you correct it, there is no such key")
                setattr(bindings, name, "")

    def close(self) -> None:
        if self._thread and self._thread.is_alive():
            user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            self._thread.join(2)

    def _run(self, bindings: KeyBindings, handlers: KeyHandlers) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        message = w.MSG()
        user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)  # creates the message queue
        wanted = {
            _STOP: bindings.stop, _TALK: bindings.talk, _BAR: bindings.command_bar,
            _APPROVE: bindings.approve, _DENY: bindings.deny,
        }  # fmt: skip
        for number, keys in wanted.items():
            if keys and not self._register(number, keys):
                self._stop_failed |= number == _STOP
                if number != _STOP:  # start() tells that one, and its name
                    self._problems.append(f"the key {keys} is taken by another app. Choose another {_NAMES[number]} under [keys] in {PLACE}")
                    setattr(bindings, _NAMES[number], "")
        talk_vk = parse_chord(bindings.talk)[1] if bindings.talk else 0
        self._ready.set()

        talking = esc_was_down = False
        while True:
            busy = handlers.busy()
            user32.MsgWaitForMultipleObjects(0, None, False, 10 if talking or busy else 50, 0x04FF)
            while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                if message.message == _WM_QUIT:
                    return
                if message.message != _WM_HOTKEY:
                    continue
                if message.wParam == _STOP:
                    self._call(handlers.stop)
                elif message.wParam == _TALK and not talking:
                    talking = True
                    self._call(handlers.talk, True)
                elif message.wParam == _BAR:
                    self._call(handlers.command_bar)
                elif message.wParam == _APPROVE:
                    self._call(handlers.approve)
                elif message.wParam == _DENY:
                    self._call(handlers.deny)
            if talking and not is_down(talk_vk):
                talking = False
                self._call(handlers.talk, False)
            esc = busy and is_down(_ESC) and not self._sending_esc()
            if esc and not esc_was_down:
                self._call(handlers.stop)
            esc_was_down = esc

    def _register(self, number: int, keys: str) -> bool:
        mods, main = parse_chord(keys)
        flags = _NOREPEAT
        for mod in mods:
            flags |= _MOD[mod]
        return bool(user32.RegisterHotKey(None, number, flags, main))

    @staticmethod
    def _call(handler: Callable[..., None], *args: object) -> None:
        try:
            handler(*args)
        except Exception:  # a broken handler must not kill the stop key
            log.exception("hotkey handler failed")
