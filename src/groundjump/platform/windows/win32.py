"""Thin Win32 layer: windows, processes and focus. No policy lives here."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes as w
from functools import lru_cache

from ...core.elements import Rect, Window

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
shlwapi = ctypes.WinDLL("shlwapi")

_ENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user32.EnumWindows.argtypes = [_ENUM, w.LPARAM]
user32.EnumChildWindows.argtypes = [w.HWND, _ENUM, w.LPARAM]
user32.GetForegroundWindow.restype = w.HWND
user32.GetWindow.restype = w.HWND
user32.GetWindow.argtypes = [w.HWND, w.UINT]
user32.GetAncestor.restype = w.HWND
user32.GetAncestor.argtypes = [w.HWND, w.UINT]
user32.WindowFromPoint.restype = w.HWND
user32.WindowFromPoint.argtypes = [w.POINT]
user32.GetLastActivePopup.restype = w.HWND
user32.GetLastActivePopup.argtypes = [w.HWND]
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
user32.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
for _name in ("IsWindow", "IsWindowVisible", "IsIconic", "IsWindowEnabled", "IsHungAppWindow", "SetForegroundWindow"):
    getattr(user32, _name).argtypes = [w.HWND]
user32.ShowWindowAsync.argtypes = [w.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [w.HWND, w.HWND, *[ctypes.c_int] * 4, w.UINT]
user32.SendMessageTimeoutW.argtypes = [
    w.HWND, w.UINT, w.WPARAM, ctypes.c_void_p, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t),
]  # fmt: skip
user32.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
kernel32.OpenProcess.restype = w.HANDLE
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.CloseHandle.argtypes = [w.HANDLE]
kernel32.GetCurrentProcess.restype = w.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
advapi32.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
advapi32.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
dwmapi.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]
shlwapi.AssocQueryStringW.argtypes = [w.DWORD, ctypes.c_int, w.LPCWSTR, w.LPCWSTR, w.LPWSTR, ctypes.POINTER(w.DWORD)]

GA_ROOT, GA_ROOTOWNER, GW_OWNER = 2, 3, 4
_EXSTYLE, _TOPMOST, _TOOLWINDOW, _NOACTIVATE = -20, 0x8, 0x80, 0x08000000
_FRAME_BOUNDS, _CLOAKED = 9, 14
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
_SHELLS = {"powershell", "pwsh", "cmd"}
MENU_CLASS = "#32768"
_FRAME_APP = "applicationframehost"  # one process for the frames of all Store apps
_GRAPHICS = "Intermediate D3D Window"  # the graphics process of a browser, which never says anything


def make_dpi_aware() -> None:
    """Without this, coordinates from UI Automation and the mouse disagree on scaled screens."""
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def root(hwnd: int) -> int:
    return user32.GetAncestor(hwnd, GA_ROOT) or hwnd


def window_at(x: int, y: int) -> int:
    """The top-level window that a click at this point would reach."""
    return root(user32.WindowFromPoint(w.POINT(x, y)) or 0)


def owner(hwnd: int) -> int:
    return user32.GetWindow(hwnd, GW_OWNER) or 0


def pid_of(hwnd: int) -> int:
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def class_of(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buffer, 256)
    return buffer.value


def title_of(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buffer, 512)
    return buffer.value


def frame_of(hwnd: int) -> Rect:
    """The visible frame. Windows adds invisible borders otherwise."""
    box = w.RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, _FRAME_BOUNDS, ctypes.byref(box), ctypes.sizeof(box)) != 0:
        user32.GetWindowRect(hwnd, ctypes.byref(box))
    return Rect(box.left, box.top, box.right - box.left, box.bottom - box.top)


def desktop_box() -> tuple[int, int, int, int]:
    """Left, top, width and height of all screens together."""
    left, top, width, height = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    return left, top, width, height


def desktop() -> Rect:
    return Rect(*desktop_box())


def rect_of(hwnd: int) -> Rect:
    """The visible frame, cut to the desktop."""
    box = frame_of(hwnd)
    left, top, width, height = desktop_box()
    x, y = max(box.x, left), max(box.y, top)
    return Rect(x, y, max(min(box.x + box.w, left + width) - x, 0), max(min(box.y + box.h, top + height) - y, 0))


@lru_cache(maxsize=256)
def app_of(pid: int) -> str:
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ""
    try:
        size = w.DWORD(1024)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return os.path.splitext(os.path.basename(buffer.value))[0].lower()
    finally:
        kernel32.CloseHandle(handle)


def is_elevated(pid: int | None = None) -> bool:
    """True when a process runs as administrator, or when Windows will not even tell us."""
    process = kernel32.GetCurrentProcess() if pid is None else kernel32.OpenProcess(0x1000, False, pid)
    if not process:
        return True
    token = w.HANDLE()
    try:
        if not advapi32.OpenProcessToken(process, 0x0008, ctypes.byref(token)):
            return True
        elevated, size = w.DWORD(), w.DWORD()
        advapi32.GetTokenInformation(token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(size))
        return bool(elevated.value)
    finally:
        if token:
            kernel32.CloseHandle(token)
        if pid is not None:
            kernel32.CloseHandle(process)


def describe(hwnd: int) -> Window:
    pid = pid_of(hwnd)
    app = app_of(pid)
    if app in _SHELLS and class_of(hwnd) != "ConsoleWindowClass":
        app += "-window"  # a graphical window made by a script, not a place to type commands
    if framed := app == _FRAME_APP:
        app = _in_frame(hwnd, pid) or app
    return Window(hwnd, title_of(hwnd), app, pid, rect_of(hwnd), framed)


def _in_frame(hwnd: int, own: int) -> str:
    """The app that draws in the frame of a Store app, or "" while Windows has put it to sleep."""
    names: list[str] = []

    @_ENUM
    def visit(child: int, _: int) -> bool:
        if class_of(child) == "Windows.UI.Core.CoreWindow" and (pid := pid_of(child)) != own:
            names.append(app_of(pid))
        return not names

    user32.EnumChildWindows(hwnd, visit, 0)
    return names[0] if names else ""


def default_browser() -> str:
    """The program that Windows opens web pages with, such as "chrome", or "" when it does not say."""
    path, size = ctypes.create_unicode_buffer(1024), w.DWORD(1024)
    if shlwapi.AssocQueryStringW(0, 2, "https", "open", path, ctypes.byref(size)) != 0:  # 2: its program
        return ""
    return os.path.splitext(os.path.basename(path.value))[0].lower()


def is_app_window(hwnd: int, *, minimised: bool = False) -> bool:
    """`minimised`: also count windows that are only on the taskbar."""
    if not user32.IsWindowVisible(hwnd) or (user32.IsIconic(hwnd) and not minimised):
        return False
    style = user32.GetWindowLongW(hwnd, _EXSTYLE)
    if style & (_TOOLWINDOW | _NOACTIVATE) or class_of(hwnd) in _SHELL_CLASSES or not title_of(hwnd):
        return False
    cloaked = w.DWORD()
    dwmapi.DwmGetWindowAttribute(hwnd, _CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    return cloaked.value == 0


def top_level() -> list[int]:
    """All top-level windows, front to back."""
    found: list[int] = []

    @_ENUM
    def visit(hwnd: int, _: int) -> bool:
        found.append(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    return found


def shows_web(hwnd: int) -> bool:
    """Whether Chromium draws this window or a part of it: Chrome, Edge, Electron apps, and apps with a web view.
    UI Automation calls the window itself "Win32", so its class has to tell."""
    if class_of(hwnd).startswith("Chrome_"):
        return True
    found = False

    @_ENUM
    def visit(child: int, _: int) -> bool:
        nonlocal found
        found = class_of(child).startswith("Chrome_")
        return not found

    user32.EnumChildWindows(hwnd, visit, 0)
    return found


def is_topmost(hwnd: int) -> bool:
    """Kept above all others, such as a video in a corner. Windows lists these first, whichever was used last."""
    return bool(user32.GetWindowLongW(hwnd, _EXSTYLE) & _TOPMOST)


def drawn_by(hwnd: int) -> frozenset[int]:
    """The processes that draw this window. Mostly one, but Settings and web views are child windows of another."""
    own = pid_of(hwnd)
    found = {own}

    @_ENUM
    def visit(child: int, _: int) -> bool:
        pid = pid_of(child)
        if pid not in found and class_of(child) != _GRAPHICS:
            found.add(pid)
        return True

    user32.EnumChildWindows(hwnd, visit, 0)
    return frozenset(found - {0})


def answers(hwnd: int, ms: int = 150) -> bool:
    """Whether the app behind this window takes messages now."""
    result = ctypes.c_size_t()
    return not user32.IsHungAppWindow(hwnd) and bool(user32.SendMessageTimeoutW(hwnd, 0, 0, None, 0x2, ms, ctypes.byref(result)))
