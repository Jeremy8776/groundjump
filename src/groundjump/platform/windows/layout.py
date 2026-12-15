"""Move, size and minimise top-level windows, and check that Windows really did it."""

from __future__ import annotations

import contextlib
import ctypes
import time
from ctypes import wintypes as w

from ...core.arrange import PARTS, carried, placed
from ...core.elements import Rect
from ...core.screens import Screen, after, ordered
from ..base import PlatformError
from . import win32

user32 = win32.user32
_MONITOR_ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)
user32.EnumDisplayMonitors.argtypes = [w.HDC, ctypes.c_void_p, _MONITOR_ENUM, w.LPARAM]
user32.MonitorFromWindow.argtypes = [w.HWND, w.DWORD]
user32.MonitorFromWindow.restype = w.HMONITOR
user32.IsZoomed.argtypes = [w.HWND]
user32.ShowWindowAsync.argtypes = [w.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT]

_MAXIMISE, _MINIMISE, _RESTORE = 3, 6, 9
_FLAGS = 0x0004 | 0x0010 | 0x4000  # keep the order, do not activate, do not wait for a busy app
_NEAREST = 2


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("whole", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


user32.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.POINTER(_MonitorInfo)]
_shcore = ctypes.WinDLL("shcore")
_shcore.GetDpiForMonitor.argtypes = [w.HMONITOR, ctypes.c_int, *[ctypes.POINTER(w.UINT)] * 2]


def _screen(monitor: int) -> Screen | None:
    """None when it was unplugged just now."""
    info, dpi, same = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo)), w.UINT(96), w.UINT()
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return None
    _shcore.GetDpiForMonitor(monitor, 0, ctypes.byref(dpi), ctypes.byref(same))
    whole, work = (Rect(b.left, b.top, b.right - b.left, b.bottom - b.top) for b in (info.whole, info.work))
    return Screen(whole, work, bool(info.flags & 1), dpi.value / 96, monitor)


def screens() -> list[Screen]:
    """As they are now."""
    found: list[int] = []

    @_MONITOR_ENUM
    def visit(monitor: int, *_: object) -> bool:
        found.append(monitor)
        return True

    user32.EnumDisplayMonitors(None, None, visit, 0)
    return ordered([screen for monitor in found if (screen := _screen(monitor))])


def _until(test, what: str) -> None:
    deadline = time.monotonic() + 1
    while not test():
        if time.monotonic() > deadline:
            raise PlatformError(f"that window did not {what}")
        time.sleep(0.01)


def _restore(hwnd: int) -> None:
    if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
        user32.ShowWindowAsync(hwnd, _RESTORE)
        _until(lambda: not user32.IsIconic(hwnd) and not user32.IsZoomed(hwnd), "go back to its normal size")


def _maximise(hwnd: int) -> None:
    user32.ShowWindowAsync(hwnd, _MAXIMISE)
    _until(lambda: user32.IsZoomed(hwnd), "maximise")


def _move(hwnd: int, to: Rect) -> None:
    """`to` is the visible frame. Windows adds invisible borders around it, so allow for them."""
    outer = w.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(outer))
    seen = win32.frame_of(hwnd)
    left, top = seen.x - outer.left, seen.y - outer.top
    right, bottom = outer.right - (seen.x + seen.w), outer.bottom - (seen.y + seen.h)
    before = (outer.left, outer.top, outer.right, outer.bottom)
    goal = (to.x - left, to.y - top, to.w + left + right, to.h + top + bottom)
    if before == (goal[0], goal[1], goal[0] + goal[2], goal[1] + goal[3]):
        return
    if not user32.SetWindowPos(hwnd, None, *goal, _FLAGS):
        raise PlatformError("Windows did not let me move that window")

    def moved() -> bool:
        user32.GetWindowRect(hwnd, ctypes.byref(outer))
        return (outer.left, outer.top, outer.right, outer.bottom) != before

    _until(moved, "move")


def _put(hwnd: int, to: Rect, there: Screen, here: Screen) -> None:
    _move(hwnd, to)
    if there.scale != here.scale:  # the app resizes itself when it meets another scaling, so once more
        time.sleep(0.15)
        with contextlib.suppress(PlatformError):  # its own smallest size may not allow it
            _move(hwnd, to)


def arrange(hwnd: int, place: str, screen: Screen | None = None) -> None:
    if win32.is_elevated(win32.pid_of(hwnd)) and not win32.is_elevated():
        raise PlatformError("that app runs as administrator, so Windows does not let me move it")
    if place == "minimise":
        user32.ShowWindowAsync(hwnd, _MINIMISE)
        return _until(lambda: user32.IsIconic(hwnd), "minimise")
    if place == "restore":
        return _restore(hwnd)
    now = screens()
    monitor = user32.MonitorFromWindow(hwnd, _NEAREST)
    here = next((s for s in now if s.id == monitor), None)
    if here is None:
        raise PlatformError("the screens are changing just now")
    there = after(here, now) if place == "next_screen" else screen or here
    if there is None:
        raise PlatformError("there is only one screen")
    if there not in now:
        raise PlatformError("that screen has changed or is not connected any more")
    if place in PARTS:
        _restore(hwnd)
        return _put(hwnd, placed(there.work, place), there, here)
    full = bool(user32.IsZoomed(hwnd))
    if there != here:
        _restore(hwnd)
        _put(hwnd, carried(win32.frame_of(hwnd), here.work, there.work), there, here)
    if full or place == "maximise":
        _maximise(hwnd)
