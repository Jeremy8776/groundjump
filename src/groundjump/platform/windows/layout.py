"""Move, size and minimise top-level windows, and check that Windows really did it."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes as w

from ...core.arrange import carried, placed
from ...core.elements import Rect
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


def _work_area(monitor: int) -> Rect:
    """The screen without the taskbar."""
    info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        raise PlatformError("Windows did not say how big that screen is")
    box = info.work
    return Rect(box.left, box.top, box.right - box.left, box.bottom - box.top)


def _monitors() -> list[int]:
    """Left to right."""
    found: list[int] = []

    @_MONITOR_ENUM
    def visit(monitor: int, *_: object) -> bool:
        found.append(monitor)
        return True

    user32.EnumDisplayMonitors(None, None, visit, 0)
    return sorted(found, key=lambda m: (_work_area(m).x, _work_area(m).y))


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


def arrange(hwnd: int, place: str) -> None:
    if win32.is_elevated(win32.pid_of(hwnd)) and not win32.is_elevated():
        raise PlatformError("that app runs as administrator, so Windows does not let me move it")
    if place == "minimise":
        user32.ShowWindowAsync(hwnd, _MINIMISE)
        return _until(lambda: user32.IsIconic(hwnd), "minimise")
    if place == "maximise":
        user32.ShowWindowAsync(hwnd, _MAXIMISE)
        return _until(lambda: user32.IsZoomed(hwnd), "maximise")
    if place == "restore":
        return _restore(hwnd)
    here = user32.MonitorFromWindow(hwnd, _NEAREST)
    if place != "next_screen":
        _restore(hwnd)
        return _move(hwnd, placed(_work_area(here), place))
    monitors = _monitors()
    if len(monitors) < 2:
        raise PlatformError("there is only one screen")
    there = monitors[(monitors.index(here) + 1) % len(monitors)]
    full = bool(user32.IsZoomed(hwnd))
    _restore(hwnd)
    _move(hwnd, carried(win32.frame_of(hwnd), _work_area(here), _work_area(there)))
    if full:
        arrange(hwnd, "maximise")
