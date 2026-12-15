"""When the user last pressed a key or a mouse button, without a hook in the path of their typing.

Windows keeps the time of the last input of any kind. Left out: what Groundjump sent itself, and moving
the mouse, because the user may do that while it works. A move shows in the place of the pointer, so after
recent input the pointer is looked at twice. Worker thread only.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes as w

from . import keyboard
from .win32 import kernel32, user32

RECENT_MS = 500  # older input is of no interest to core/quiet.py
_OURS_MS = 32  # the two clocks tick every 16 ms
_LOOK_S = 0.012  # a moving mouse reports at least every 8 ms


class _LastInput(ctypes.Structure):
    _fields_ = [("size", w.UINT), ("tick", w.DWORD)]


user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LastInput)]


class Idle:
    def __init__(self) -> None:
        self._pressed: float | None = None  # time.monotonic() of the last key or button known to be the user's

    def last_input(self) -> float | None:
        found = _LastInput(ctypes.sizeof(_LastInput), 0)
        if not user32.GetLastInputInfo(ctypes.byref(found)):
            return None
        age = (kernel32.GetTickCount() - found.tick) & 0xFFFFFFFF
        ours = (keyboard.sent_at + _OURS_MS - found.tick) & 0xFFFFFFFF < 0x80000000 and keyboard.sent_at
        if age < RECENT_MS and not ours and not self._moving():
            self._pressed = time.monotonic() - age / 1000
        return self._pressed if self._pressed is not None else 0.0

    @staticmethod
    def _moving() -> bool:
        before = keyboard.pointer()
        time.sleep(_LOOK_S)
        return keyboard.pointer() != before
