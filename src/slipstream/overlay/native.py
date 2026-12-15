"""The Windows calls the overlay needs. On other systems these do little or nothing.

Every window made here lets clicks through, never takes the focus, has no taskbar button and is
left out of screenshots, so the model never sees Slipstream's own drawings.
"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from ctypes import wintypes as w
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL.Image import Image

WINDOWS = sys.platform == "win32"
Box = tuple[int, int, int, int]  # left, top, width, height
_LAYERED, _THROUGH, _NO_BUTTON, _NO_FOCUS = 0x80000, 0x20, 0x80, 0x08000000


def handle_of(window: tk.Misc) -> Any:
    window.update_idletasks()
    user32 = ctypes.windll.user32
    user32.GetAncestor.restype = ctypes.c_void_p
    return ctypes.c_void_p(user32.GetAncestor(ctypes.c_void_p(window.winfo_id()), 2))


def click_through(window: tk.Misc) -> None:
    """Windows only. Call before the window is first shown."""
    hwnd, user32 = handle_of(window), ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, -20) | _LAYERED | _THROUGH | _NO_BUTTON | _NO_FOCUS
    user32.SetWindowLongW(hwnd, -20, style)
    user32.SetWindowDisplayAffinity(hwnd, 0x11)


def reveal(window: tk.Misc, on: bool) -> None:
    """Show or hide a window that Tk has mapped once. Tk's own deiconify activates the window whenever
    Windows allows it, which would take the keyboard away from the user's app."""
    flags = 0x1 | 0x2 | 0x10 | (0x40 if on else 0x80)  # same size and place, do not activate
    ctypes.windll.user32.SetWindowPos(handle_of(window), ctypes.c_void_p(-1), 0, 0, 0, 0, flags)


def front() -> Any:
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    return ctypes.c_void_p(user32.GetForegroundWindow())


def give_back(before: Any) -> None:
    """After starting: return the focus if Tk took it while it made its windows."""
    owner, user32 = w.DWORD(), ctypes.windll.user32
    user32.GetWindowThreadProcessId(front(), ctypes.byref(owner))
    if before and owner.value == ctypes.windll.kernel32.GetCurrentProcessId():
        user32.SetForegroundWindow(before)


def round_corners(window: tk.Misc) -> None:
    """Smooth corners drawn by Windows 11. Windows 10 ignores this and keeps them square."""
    value = ctypes.c_int(2)
    ctypes.windll.dwmapi.DwmSetWindowAttribute(handle_of(window), 33, ctypes.byref(value), 4)


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("all", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


def screen_of(root: tk.Misc, rect: list[int] | None) -> Box:
    """The screen that shows most of `rect`, without its taskbar. The main one when there is no `rect`."""
    if not WINDOWS:
        return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()
    x, y, width, height = rect or (0, 0, 1, 1)
    box, user32 = w.RECT(x, y, x + width, y + height), ctypes.windll.user32
    user32.MonitorFromRect.restype = ctypes.c_void_p
    info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
    user32.GetMonitorInfoW(ctypes.c_void_p(user32.MonitorFromRect(ctypes.byref(box), 2)), ctypes.byref(info))
    work = info.work
    return work.left, work.top, work.right - work.left, work.bottom - work.top


class _BitmapInfo(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD), ("width", w.LONG), ("height", w.LONG), ("planes", w.WORD), ("bits", w.WORD),
        ("compression", w.DWORD), ("bytes", w.DWORD), ("x", w.LONG), ("y", w.LONG), ("used", w.DWORD), ("important", w.DWORD),
    ]  # fmt: skip


class _Blend(ctypes.Structure):
    _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_ubyte), ("format", ctypes.c_byte)]


class Sprite:
    """A small window that shows a picture with soft edges. Moving it redraws nothing else.

    The big overlay window cannot do this: there, one colour is transparent, so edges are jagged."""

    def __init__(self, root: tk.Misc, size: int) -> None:
        self.size = size
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        click_through(self.window)
        self.hwnd = handle_of(self.window)
        self._gdi, self._user32 = ctypes.WinDLL("gdi32"), ctypes.WinDLL("user32")
        for call in (self._gdi.CreateCompatibleDC, self._gdi.CreateDIBSection, self._gdi.SelectObject):
            call.restype = ctypes.c_void_p
        self._gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self._dc = ctypes.c_void_p(self._gdi.CreateCompatibleDC(None))
        self._shown = False

    def load(self, image: Image) -> Any:
        """Hand a picture of size x size to Windows. Kept until the process ends."""
        from PIL import Image as Pictures
        from PIL import ImageChops

        red, green, blue, alpha = image.convert("RGBA").split()
        solid = [ImageChops.multiply(band, alpha) for band in (blue, green, red)]
        data = Pictures.merge("RGBA", (*solid, alpha)).tobytes()  # blue first, which is what Windows wants
        info = _BitmapInfo(size=ctypes.sizeof(_BitmapInfo), width=self.size, height=-self.size, planes=1, bits=32)
        bits = ctypes.c_void_p()
        bitmap = self._gdi.CreateDIBSection(self._dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        ctypes.memmove(bits, data, len(data))
        return ctypes.c_void_p(bitmap)

    def show(self, bitmap: Any, x: int, y: int, alpha: float = 1.0) -> None:
        self._gdi.SelectObject(self._dc, bitmap)
        place, size, start = w.POINT(x, y), w.SIZE(self.size, self.size), w.POINT(0, 0)
        blend = _Blend(0, 0, round(255 * alpha), 1)
        self._user32.UpdateLayeredWindow(
            self.hwnd, None, ctypes.byref(place), ctypes.byref(size), self._dc, ctypes.byref(start), 0, ctypes.byref(blend), 2
        )  # fmt: skip
        if not self._shown:
            self._shown = True
            # on top, without activating: keep the size and place that were just set
            self._user32.SetWindowPos(self.hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)

    def hide(self) -> None:
        if self._shown:
            self._shown = False
            self._user32.ShowWindow(self.hwnd, 0)
