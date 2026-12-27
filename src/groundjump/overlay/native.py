"""The Windows calls the overlay needs. On other systems these do little or nothing.

Every window made here lets clicks through, never takes the focus and has no taskbar button. They
show in screenshots and recordings, except while `left_out` is on for a picture of Groundjump's own.
"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
from ctypes import wintypes as w
from typing import TYPE_CHECKING, Any, NamedTuple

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


def own_windows() -> list[int]:
    """Every top-level window of this process, hidden ones too. Works from any thread."""
    user32, me, found = ctypes.WinDLL("user32"), ctypes.windll.kernel32.GetCurrentProcessId(), []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def each(hwnd: int, _: int) -> bool:
        owner = w.DWORD()
        user32.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(owner))
        if owner.value == me:
            found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found


_helpers: set[int] = set()


def cloak_helpers(root: tk.Misc) -> None:
    """Tk keeps two blank windows for itself, "tk" and "TtkMonitorWindow". They are hidden, but have been
    seen on a desktop all the same. Windows never draws a cloaked window, whoever shows it.
    Call right after `root` is made, while these are the only ones."""
    root.update_idletasks()
    user32, on = ctypes.WinDLL("user32"), w.BOOL(True)
    for hwnd in own_windows():
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(w.HWND(hwnd), name, 64)
        if name.value in {"TkTopLevel", "TtkMonitorClass"}:
            _helpers.add(hwnd)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(w.HWND(hwnd), 13, ctypes.byref(on), 4)


def left_out(on: bool) -> None:
    """Leave every window of this process out of captures, or put them back. They stay on the screen
    itself all the time. Works from any thread. Returns when Windows has drawn the change."""
    user32 = ctypes.WinDLL("user32")
    for hwnd in own_windows():
        if hwnd not in _helpers:
            user32.SetWindowDisplayAffinity(w.HWND(hwnd), 0x11 if on else 0)
    if on:
        ctypes.windll.dwmapi.DwmFlush()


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
    """Return the focus if one of our own windows has it: Tk takes it while it makes its windows, and so does the command box."""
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


class Cursor(NamedTuple):
    x: int
    y: int
    shown: bool  # games, videos and typing hide it
    held: bool  # a button is down, so the user is dragging or selecting


class _CursorInfo(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("flags", w.DWORD), ("cursor", w.HANDLE), ("at", w.POINT)]


def cursor() -> Cursor | None:
    """The user's mouse, or None while Windows keeps it to itself, as on the lock screen."""
    info, user32 = _CursorInfo(size=ctypes.sizeof(_CursorInfo)), ctypes.windll.user32
    if not user32.GetCursorInfo(ctypes.byref(info)):
        return None
    held = any(user32.GetAsyncKeyState(button) & 0x8000 for button in (1, 2, 4))
    return Cursor(info.at.x, info.at.y, info.flags == 1, held)


def animations_on() -> bool:
    """Whether the user wants animations: "Animation effects" in the accessibility settings of Windows."""
    on = w.BOOL(True)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


class Sprite:
    """A small window that shows a picture with soft edges. Moving it redraws nothing else.

    The big overlay window cannot do this: there, one colour is transparent, so edges are jagged."""

    def __init__(self, root: tk.Misc, under: Sprite | None = None) -> None:
        """`under`: the sprite it stays behind. Otherwise the newest one on show is in front."""
        self._above = under.hwnd if under else ctypes.c_void_p(-1)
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
        self._gdi.DeleteObject.argtypes = [ctypes.c_void_p]
        self._dc = ctypes.c_void_p(self._gdi.CreateCompatibleDC(None))
        self._own: tuple[Any, Any, tuple[int, int]] | None = None  # bitmap, its memory and its size
        self._shown = False

    def load(self, image: Image) -> tuple[Any, tuple[int, int]]:
        """Hand a picture to Windows, to show again and again. Kept until the process ends."""
        bitmap, bits = self._bitmap(image.size)
        self._fill(bits, image)
        return bitmap, image.size

    def draw(self, image: Image, x: int, y: int, alpha: float = 1.0) -> None:
        """Show a picture that is used once. Its memory is used again for the next one."""
        if not self._own or self._own[2] != image.size:
            before = self._own
            self._own = (*self._bitmap(image.size), image.size)
            if before:
                self._gdi.SelectObject(self._dc, self._own[0])  # one in use cannot be deleted
                self._gdi.DeleteObject(before[0])
        self._fill(self._own[1], image)
        self.show((self._own[0], image.size), x, y, alpha)

    def patch(self, image: Image, left: int, top: int) -> None:
        """Change a part of the last drawn picture. Shows at the next `move`."""
        if self._own:
            self._fill(self._own[1], image, (left, top), self._own[2][0])

    def move(self, x: int, y: int, alpha: float = 1.0) -> None:
        """Show the last drawn picture somewhere else."""
        if self._own:
            self.show((self._own[0], self._own[2]), x, y, alpha)

    def _bitmap(self, size: tuple[int, int]) -> tuple[Any, Any]:
        info = _BitmapInfo(size=ctypes.sizeof(_BitmapInfo), width=size[0], height=-size[1], planes=1, bits=32)
        bits = ctypes.c_void_p()
        bitmap = self._gdi.CreateDIBSection(self._dc, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not bitmap:
            raise MemoryError("Windows gave no room for a picture")
        return ctypes.c_void_p(bitmap), bits

    def _fill(self, bits: Any, image: Image, at: tuple[int, int] = (0, 0), wide: int = 0) -> None:
        """`at` and `wide`: where the image goes in a larger picture, and how wide that is."""
        from PIL import Image as Pictures
        from PIL import ImageChops

        red, green, blue, alpha = image.convert("RGBA").split()
        solid = [ImageChops.multiply(band, alpha) for band in (blue, green, red)]
        data = Pictures.merge("RGBA", (*solid, alpha)).tobytes()  # blue first, which is what Windows wants
        if not wide or wide == image.width:
            ctypes.memmove(bits.value + at[1] * image.width * 4, data, len(data))
            return
        row = image.width * 4
        for n in range(image.height):
            ctypes.memmove(bits.value + ((at[1] + n) * wide + at[0]) * 4, data[n * row : (n + 1) * row], row)

    def show(self, picture: tuple[Any, tuple[int, int]], x: int, y: int, alpha: float = 1.0) -> None:
        bitmap, (wide, high) = picture
        self._gdi.SelectObject(self._dc, bitmap)
        place, size, start = w.POINT(x, y), w.SIZE(wide, high), w.POINT(0, 0)
        blend = _Blend(0, 0, round(255 * alpha), 1)
        self._user32.UpdateLayeredWindow(
            self.hwnd, None, ctypes.byref(place), ctypes.byref(size), self._dc, ctypes.byref(start), 0, ctypes.byref(blend), 2
        )  # fmt: skip
        if not self._shown:
            self._shown = True
            # on top, without activating: keep the size and place that were just set
            self._user32.SetWindowPos(self.hwnd, self._above, 0, 0, 0, 0, 0x1 | 0x2 | 0x10 | 0x40)

    def hide(self) -> None:
        if self._shown:
            self._shown = False
            self._user32.ShowWindow(self.hwnd, 0)
