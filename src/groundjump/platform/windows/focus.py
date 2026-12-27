"""Bring a window to the front, wait until it is there, and say why when it is not.

Invariants:
- Nothing here waits for another app. A window is shown and raised by messages that are only posted, and the input queue
  of the app in front is borrowed only when that app answers. One app that hangs would otherwise hold up the one
  thread that everything runs on, and the stop key with it.
- A minimised window is never in front, whatever Windows says: right after it was minimised, Windows may still call it that.
- Windows changes the front a moment after it was asked, and for a while there is none. So it is looked at for WAIT seconds.
"""

from __future__ import annotations

import time

from ..base import PlatformError
from .win32 import answers, foreground, is_elevated, kernel32, pid_of, root, user32

WAIT = 0.5
_RESTORE = 9
_RAISE = 0x0001 | 0x0002 | 0x4000  # same size and place, and do not wait for the app


def switch(hwnd: int) -> None:
    """Raises PlatformError when the window does not come to the front."""
    if _in_front(hwnd):
        return
    if user32.IsHungAppWindow(hwnd):
        raise PlatformError("that app is not responding, so I cannot switch to it. Wait for it, or close it")
    if reach(hwnd):
        return
    if is_elevated(pid_of(hwnd)) and not is_elevated():
        raise PlatformError("that app runs as administrator, so Windows does not let me switch to it. Click it yourself")
    raise PlatformError("Windows did not let me bring that window to the front. Click it once, then try again")


def reach(hwnd: int) -> bool:
    """Whether the window, or the dialog that is open over it, is in front within WAIT."""
    if _in_front(hwnd):
        return True
    if user32.IsHungAppWindow(hwnd):
        return False
    deadline = time.monotonic() + WAIT
    if user32.IsIconic(hwnd):
        user32.ShowWindowAsync(hwnd, _RESTORE)
        while user32.IsIconic(hwnd) and time.monotonic() < deadline:
            time.sleep(0.01)
    _raise(_dialog_over(hwnd) or hwnd)
    while not _in_front(hwnd):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def _in_front(hwnd: int) -> bool:
    front = root(foreground())
    return bool(front) and not user32.IsIconic(hwnd) and front in {root(hwnd), _dialog_over(hwnd)}


def _dialog_over(hwnd: int) -> int:
    """The dialog that keeps this window from taking input, or 0."""
    if user32.IsWindowEnabled(hwnd):
        return 0
    popup = user32.GetLastActivePopup(hwnd) or 0
    return popup if popup != hwnd and user32.IsWindowVisible(popup) else 0


def _raise(hwnd: int) -> None:
    """Windows only lets the active app hand over focus, so borrow its input queue briefly."""
    front = foreground()
    ours = kernel32.GetCurrentThreadId()
    theirs = user32.GetWindowThreadProcessId(front, None) if front else 0
    joined = bool(theirs) and theirs != ours and answers(front) and bool(user32.AttachThreadInput(ours, theirs, True))
    try:
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, _RAISE)
        user32.SetForegroundWindow(hwnd)
    finally:
        if joined:
            user32.AttachThreadInput(ours, theirs, False)
