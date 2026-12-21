"""Keyboard and mouse input with SendInput.

Every loop checks the cancel token and a `guard` before each small burst. The guard raises
when the target window is no longer in front, so text can never spill into another app.
Keys that were pressed are always released, also when cancelled.

The user may be using the mouse at the same time. So it is borrowed for as short as possible, put
on its target again right before each button press, and then put back.
"""

from __future__ import annotations

import ctypes
import math
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from ctypes import wintypes as w

from ...core.cancel import CancelToken
from ..base import PlatformError
from .win32 import desktop_box, kernel32, user32

_ULONG_PTR = ctypes.c_size_t


class _Mouse(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", _ULONG_PTR)]


class _Key(ctypes.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD), ("time", w.DWORD), ("extra", _ULONG_PTR)]


class _Either(ctypes.Union):
    _fields_ = [("mouse", _Mouse), ("key", _Key)]


class _Input(ctypes.Structure):
    _anonymous_ = ("either",)
    _fields_ = [("type", w.DWORD), ("either", _Either)]


user32.SendInput.argtypes = [w.UINT, ctypes.POINTER(_Input), ctypes.c_int]
user32.SendInput.restype = w.UINT
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.VkKeyScanW.argtypes = [w.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short

_UP, _UNICODE, _EXTENDED = 0x2, 0x4, 0x1
VK = {
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "cmd": 0x5B, "meta": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20, "backspace": 0x08,
    "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "pause": 0x13, "capslock": 0x14, "menu": 0x5D,
    "volumemute": 0xAD, "volumedown": 0xAE, "volumeup": 0xAF, "nexttrack": 0xB0, "previoustrack": 0xB1, "playpause": 0xB3,
    **{f"f{n}": 0x6F + n for n in range(1, 25)},
}  # fmt: skip
MODIFIERS = {"ctrl", "control", "alt", "shift", "win", "cmd", "meta"}
_EXTENDED_KEYS = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x26, 0x28, 0x25, 0x27, 0x5B, 0x5D, *range(0xAD, 0xB4)}
_BURST = 12  # characters per SendInput call

Guard = Callable[[], None]


def parse_chord(keys: str) -> tuple[list[int], int]:
    """"ctrl+shift+s" -> ([ctrl, shift], s). Raises on anything unknown."""
    text = keys.casefold().replace(" ", "")
    parts = ["+"] if text == "+" else [p or "+" for p in text.replace("++", "+plus").split("+")]
    parts = ["+" if p == "plus" else p for p in parts]
    *mods, last = parts
    codes = []
    for mod in mods:
        if mod not in MODIFIERS:
            raise PlatformError(f"I do not know the key {mod!r}")
        codes.append(VK[mod])
    if last in VK:
        return codes, VK[last]
    if len(last) == 1:
        scan = user32.VkKeyScanW(last)
        if scan != -1:
            if scan >> 8 & 1 and VK["shift"] not in codes:
                codes.append(VK["shift"])
            return codes, scan & 0xFF
    raise PlatformError(f"I do not know the key {last!r}")


def is_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def wait_for_free_modifiers(cancel: CancelToken, seconds: float = 1.5) -> None:
    """If the user still holds Ctrl (from the approve key, say), typed text becomes shortcuts."""
    deadline = time.monotonic() + seconds
    while any(is_down(vk) for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
        if time.monotonic() > deadline:
            raise PlatformError("a Ctrl, Alt, Shift or Windows key is being held down")
        cancel.sleep(0.01)


def type_text(text: str, cancel: CancelToken, guard: Guard) -> None:
    wait_for_free_modifiers(cancel)
    plain = ""
    for char in text.replace("\r\n", "\n"):
        if char in "\n\t":
            _unicode(plain, cancel, guard)
            plain = ""
            press("shift+enter" if char == "\n" else "tab", 1, cancel, guard)
        elif char >= " ":
            plain += char
    _unicode(plain, cancel, guard)


def _unicode(text: str, cancel: CancelToken, guard: Guard) -> None:
    for start in range(0, len(text), _BURST):
        cancel.check()
        guard()
        units = text[start : start + _BURST].encode("utf-16-le")
        events = []
        for i in range(0, len(units), 2):
            unit = int.from_bytes(units[i : i + 2], "little")
            events += [_key(0, unit, _UNICODE), _key(0, unit, _UNICODE | _UP)]
        _send(events)
        cancel.sleep(0.004)  # some apps drop characters that arrive faster than they read


def press(keys: str, times: int, cancel: CancelToken, guard: Guard) -> None:
    mods, main = parse_chord(keys)
    wait_for_free_modifiers(cancel)
    for turn in range(times):
        cancel.check()
        guard()
        try:
            _send([_vk(code) for code in mods] + [_vk(main)])
        finally:
            _send([_vk(main, up=True)] + [_vk(code, up=True) for code in reversed(mods)])
        if turn + 1 < times:
            cancel.sleep(0.012)


_BUTTONS = {"left": (0x2, 0x4), "right": (0x8, 0x10)}


@contextmanager
def _borrowed_mouse() -> Iterator[None]:
    before = pointer()
    try:
        yield
    finally:
        if before:
            time.sleep(0.03)  # Windows still has to hand out the last click or wheel turn
            with suppress(PlatformError):
                _move(*before[:2])


HOVER = 0.02  # seconds on the target before the button goes down, so hover effects happen as for a person


def click(x: int, y: int, how: str, cancel: CancelToken, guard: Guard, aim: Guard = lambda: None) -> None:
    """`aim` runs right before the button goes down, with the pointer on the spot, and raises when
    the spot no longer shows what was checked."""
    global _own_moves
    wait_for_free_modifiers(cancel)  # with Ctrl still down from the yes key, a click means something else
    cancel.check()
    guard()
    down, up = _BUTTONS["right" if how == "right" else "left"]
    before = pointer()
    try:
        _move(x, y)
        time.sleep(HOVER)  # exact. `cancel.sleep` takes 30 ms for 20, measured
        cancel.check()
        guard()
        aim()
        _move(x, y)
        presses = [_mouse(down), _mouse(up)] * (2 if how == "double" else 1)
        if before is None or abs(before[0] - x) + abs(before[1] - y) <= 2:
            _send(presses)  # nothing to give back, or too close to tell apart: wait as before
            time.sleep(0.03)
            return
        _own_moves += 1  # the queued move is ours too
        _send([*presses, _absolute(*before[:2])])
        _until_moved_from(x, y)
    finally:
        if before:
            with suppress(PlatformError):
                _move(*before[:2])  # exact: the move sent with the click may be a pixel off


def _absolute(x: int, y: int) -> _Input:
    """A move in the input queue itself, so it can only happen after the presses before it."""
    left, top, width, height = desktop_box()
    nx = ((x - left) * 65535) // max(width - 1, 1)
    ny = ((y - top) * 65535) // max(height - 1, 1)
    return _Input(type=0, mouse=_Mouse(nx, ny, 0, 0x8000 | 0x4000 | 0x1, 0, 0))  # absolute, whole desktop, move


def _until_moved_from(x: int, y: int, seconds: float = 0.03) -> None:
    """Windows hands out queued input on a thread of its own. Once the pointer has left the target, the
    presses queued before the move away have been handed out, so the pointer may be put back."""
    deadline = time.perf_counter() + seconds
    at = w.POINT()
    while time.perf_counter() < deadline:
        if user32.GetCursorPos(ctypes.byref(at)) and (at.x, at.y) != (x, y):
            return
        time.sleep(0)


def drag(x: int, y: int, to_x: int, to_y: int, cancel: CancelToken, guard: Guard) -> None:
    wait_for_free_modifiers(cancel)
    cancel.check()
    guard()
    with _borrowed_mouse():
        _move(x, y)
        cancel.sleep(0.03)
        _move(x, y)
        _send([_mouse(0x2)])
        try:
            for step in range(1, 21):
                cancel.sleep(0.01)
                _move(round(x + (to_x - x) * step / 20), round(y + (to_y - y) * step / 20))
            cancel.sleep(0.03)
            _move(to_x, to_y)
        finally:
            _send([_mouse(0x4)])


STRIDE = 6  # pixels between two places of the mouse, close enough for an app to draw a smooth line
STEP_SECONDS = 0.004


def paint(strokes: list[list[tuple[int, int]]], cancel: CancelToken, guard: Guard) -> None:
    wait_for_free_modifiers(cancel)
    with _borrowed_mouse():
        for stroke in strokes:
            cancel.check()
            guard()
            _move(*stroke[0])
            cancel.sleep(0.02)
            _send([_mouse(0x2)])
            try:
                for (x, y), (to_x, to_y) in zip(stroke, stroke[1:], strict=False):
                    steps = max(round(math.dist((x, y), (to_x, to_y)) / STRIDE), 1)
                    for step in range(1, steps + 1):
                        _move(round(x + (to_x - x) * step / steps), round(y + (to_y - y) * step / steps))
                        cancel.check()
                        time.sleep(STEP_SECONDS)  # exact. `cancel.sleep` takes 16 ms at least, and a long line 10 s
                    guard()
                cancel.sleep(0.02)
            finally:
                _send([_mouse(0x4)])
            cancel.sleep(0.02)  # two strokes too close together count as a double click


def wheel(x: int, y: int, direction: str, amount: int, cancel: CancelToken, guard: Guard) -> None:
    sideways = direction in {"left", "right"}
    notches = 60 if direction in {"top", "bottom"} else amount
    delta = 120 if direction in {"up", "top", "right"} else -120
    wait_for_free_modifiers(cancel)  # Ctrl and the wheel zoom
    guard()
    with _borrowed_mouse():
        for _ in range(notches):
            cancel.check()
            guard()
            _move(x, y)
            _send([_mouse(0x1000 if sideways else 0x800, delta)])
            cancel.sleep(0.008)


_own_moves = 0


def pointer() -> tuple[int, int, int] | None:
    """Where the mouse is, and how often it was moved from here. Any thread may ask."""
    at = w.POINT()
    while True:
        before = _own_moves
        if not user32.GetCursorPos(ctypes.byref(at)):
            return None  # the lock screen, or a security prompt
        if before == _own_moves:
            return at.x, at.y, before


def _move(x: int, y: int) -> None:
    global _own_moves
    _own_moves += 1  # before and after, so that the new place is never seen with the old count
    try:
        if not user32.SetCursorPos(x, y):
            raise PlatformError("Windows did not let me move the pointer")
    finally:
        _own_moves += 1


def _key(vk: int, scan: int, flags: int) -> _Input:
    return _Input(type=1, key=_Key(vk, scan, flags, 0, 0))


def _vk(code: int, up: bool = False) -> _Input:
    flags = (_UP if up else 0) | (_EXTENDED if code in _EXTENDED_KEYS else 0)
    return _key(code, user32.MapVirtualKeyW(code, 0), flags)


def _mouse(flags: int, data: int = 0) -> _Input:
    return _Input(type=0, mouse=_Mouse(0, 0, data & 0xFFFFFFFF, flags, 0, 0))


sent_at = 0  # system tick count right after our own last input, see idle.py


def _send(events: list[_Input]) -> None:
    global sent_at
    if not events:
        return
    array = (_Input * len(events))(*events)
    if user32.SendInput(len(events), array, ctypes.sizeof(_Input)) != len(events):
        raise PlatformError("Windows blocked the input. Is a security prompt or the lock screen showing?")
    sent_at = kernel32.GetTickCount()
