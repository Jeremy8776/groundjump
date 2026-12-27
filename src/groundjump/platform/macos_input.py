"""Keyboard and mouse input on macOS through Quartz events, and where the pointer is.

Every event goes through `post`, which first checks that the app in front is still the one meant (the
guard), so input never lands in a window that came forward meanwhile. Every event also says which modifiers it has,
because a new one takes on those the user is holding: with Ctrl still down from the yes key, a click would be a right
click. Event places are points from the top
left of the main screen, the same as AX positions (CGEventCreateMouseEvent, "global display coordinates").

Key codes are positions on the keyboard (kVK_ANSI_* in Events.h), named after the US layout. On another
layout a punctuation key gives that layout's character; letters and text typed with `type_text` do not depend
on it, because text goes as Unicode strings.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from ..core.cancel import CancelToken
from .base import PlatformError

KEYCODES = {
    "enter": 36, "return": 36, "tab": 48, "space": 49, "backspace": 51, "delete": 117, "forwarddelete": 117,
    "esc": 53, "escape": 53, "left": 123, "right": 124, "down": 125, "up": 126, "home": 115, "end": 119,
    "pageup": 116, "pagedown": 121, "help": 114,
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13,
    "e": 14, "r": 15, "y": 16, "t": 17, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "9": 25, "7": 26, "8": 28, "0": 29,
    "=": 24, "equal": 24, "-": 27, "minus": 27, "]": 30, "rightbracket": 30, "[": 33, "leftbracket": 33,
    "'": 39, "quote": 39, ";": 41, "semicolon": 41, "\\": 42, "backslash": 42, ",": 43, "comma": 43,
    "/": 44, "slash": 44, ".": 47, "period": 47, "`": 50, "grave": 50,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111, "f13": 105, "f14": 107, "f15": 113, "f16": 106, "f17": 64, "f18": 79, "f19": 80,
}  # fmt: skip
MODIFIERS = {
    "cmd": "kCGEventFlagMaskCommand", "command": "kCGEventFlagMaskCommand", "meta": "kCGEventFlagMaskCommand",
    "ctrl": "kCGEventFlagMaskControl", "control": "kCGEventFlagMaskControl",
    "alt": "kCGEventFlagMaskAlternate", "option": "kCGEventFlagMaskAlternate", "opt": "kCGEventFlagMaskAlternate",
    "shift": "kCGEventFlagMaskShift",
}  # fmt: skip
BURST = 12  # UTF-16 units per key event. The event system cuts a string at 20


def split_keys(keys: str) -> tuple[list[str], str]:
    """ "cmd+shift+z" -> (["cmd", "shift"], "z"). A plus is Shift and the key with the equals sign, as on a US keyboard."""
    text = keys.casefold().replace(" ", "")
    *mods, key = ("plus" if text == "+" else text.replace("++", "+plus")).split("+")
    return ([*mods, "shift"], "=") if key == "plus" else (mods, key)


def bursts(line: str) -> list[str]:
    """Pieces of at most BURST UTF-16 units that never split a character in two."""
    pieces, piece, units = [], "", 0
    for char in line:
        size = 2 if ord(char) > 0xFFFF else 1
        if units + size > BURST:
            pieces.append(piece)
            piece, units = "", 0
        piece, units = piece + char, units + size
    return [*pieces, piece] if piece else pieces


class Input:
    def __init__(self, quartz: Any) -> None:
        self.q = quartz
        self._moves = 0  # changes whenever we move the mouse, read by `pointer` on any thread
        self._lock = threading.Lock()

    # ----------------------------------------------------------- the mouse

    def pointer(self) -> tuple[int, int, int] | None:
        """CGEventCreate(NULL) carries the current place of the mouse. Any thread may ask."""
        while True:
            before = self._moves
            event = self.q.CGEventCreate(None)
            if event is None:
                return None
            at = self.q.CGEventGetLocation(event)
            if before == self._moves:
                return round(at.x), round(at.y), before

    def post(self, event: Any, guard: Callable[[], None]) -> None:
        guard()
        self.q.CGEventPost(self.q.kCGHIDEventTap, event)

    def mouse(self, kind: int, x: int, y: int, button: int, guard: Callable[[], None], clicks: int = 1) -> None:
        event = self.q.CGEventCreateMouseEvent(None, kind, (float(x), float(y)), button)
        self.q.CGEventSetIntegerValueField(event, self.q.kCGMouseEventClickState, clicks)
        self.q.CGEventSetFlags(event, 0)
        with self._lock:
            self._moves += 1  # before and after, so the new place is never seen with the old count
            try:
                self.post(event, guard)
            finally:
                self._moves += 1

    def move(self, x: int, y: int, guard: Callable[[], None]) -> None:
        """A real mouse-moved event, so the app sees the pointer arrive. CGWarpMouseCursorPosition sends none."""
        self.mouse(self.q.kCGEventMouseMoved, x, y, self.q.kCGMouseButtonLeft, guard)

    def click(self, x: int, y: int, how: str, cancel: CancelToken, guard: Callable[[], None]) -> None:
        q = self.q
        cancel.check()
        right = how == "right"
        button = q.kCGMouseButtonRight if right else q.kCGMouseButtonLeft
        down = q.kCGEventRightMouseDown if right else q.kCGEventLeftMouseDown
        up = q.kCGEventRightMouseUp if right else q.kCGEventLeftMouseUp
        self.move(x, y, guard)
        for count in range(1, 3 if how == "double" else 2):
            self.mouse(down, x, y, button, guard, count)
            self.mouse(up, x, y, button, guard, count)

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken, guard: Callable[[], None]) -> None:
        q = self.q
        cancel.check()
        self.move(x, y, guard)
        self.mouse(q.kCGEventLeftMouseDown, x, y, q.kCGMouseButtonLeft, guard)
        try:
            for step in range(1, 21):
                cancel.sleep(0.01)
                at = (round(x + (to_x - x) * step / 20), round(y + (to_y - y) * step / 20))
                self.mouse(q.kCGEventLeftMouseDragged, *at, q.kCGMouseButtonLeft, guard)
        finally:  # always let go, even when stopped or when another window came forward
            self.mouse(q.kCGEventLeftMouseUp, to_x, to_y, q.kCGMouseButtonLeft, lambda: None)

    def wheel(self, x: int, y: int, direction: str, amount: int, cancel: CancelToken, guard: Callable[[], None]) -> None:
        """Lines, positive is up and left (CGEventCreateScrollWheelEvent). Sent where the pointer is, so move first."""
        q = self.q
        lines = 200 if direction in {"top", "bottom"} else amount * 3
        down = {"down": -lines, "bottom": -lines, "up": lines, "top": lines}.get(direction, 0)
        across = {"right": -lines, "left": lines}.get(direction, 0)
        cancel.check()
        self.move(x, y, guard)
        event = q.CGEventCreateScrollWheelEvent(None, q.kCGScrollEventUnitLine, 2, down, across)
        q.CGEventSetFlags(event, 0)
        self.post(event, guard)

    # -------------------------------------------------------- the keyboard

    def type_text(self, text: str, cancel: CancelToken, guard: Callable[[], None]) -> None:
        for index, line in enumerate(text.split("\n")):
            if index:
                self.press("shift+enter", 1, cancel, guard)
            for burst in bursts(line):
                cancel.check()
                for down in (True, False):
                    event = self.q.CGEventCreateKeyboardEvent(None, 0, down)
                    self.q.CGEventSetFlags(event, 0)  # a held modifier must not turn the text into shortcuts
                    self.q.CGEventKeyboardSetUnicodeString(event, len(burst.encode("utf-16-le")) // 2, burst)
                    self.post(event, guard)
                cancel.sleep(0.006)

    def press(self, keys: str, times: int, cancel: CancelToken, guard: Callable[[], None]) -> None:
        mods, key = split_keys(keys)
        if key not in KEYCODES or any(m not in MODIFIERS for m in mods):
            raise PlatformError(f"I do not know the key {keys!r}")
        flags = 0
        for name in {MODIFIERS[m] for m in mods}:
            flags |= getattr(self.q, name)
        for _ in range(times):
            cancel.check()
            for down in (True, False):
                event = self.q.CGEventCreateKeyboardEvent(None, KEYCODES[key], down)
                self.q.CGEventSetFlags(event, flags)
                self.post(event, guard)
            cancel.sleep(0.012)
