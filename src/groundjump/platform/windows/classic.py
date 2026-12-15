"""Messages for classic Win32 and WinForms controls, where UI Automation misbehaves.

Measured on the test window, 15/12/2026:
- Invoke on a button that opens a message box blocks the app's automation server for as long
  as the box is open, so the box itself cannot be read. A posted BM_CLICK does not.
- SetValue on a multi-line edit changes the text without telling the app (no EN_CHANGE), so
  the app would save or send the old text. EM_REPLACESEL behaves like a paste and does tell it.
- SetValue on a drop-down list has the same fault: the new option shows, but the app still
  works with the old one.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes as w

from ..base import PlatformError
from .win32 import user32

_EM_SETSEL, _EM_REPLACESEL, _BM_CLICK = 0x00B1, 0x00C2, 0x00F5
_CB_GETCOUNT, _CB_GETLBTEXT, _CB_GETLBTEXTLEN, _CB_SETCURSEL = 0x0146, 0x0148, 0x0149, 0x014E
_WM_COMMAND, _CBN_SELCHANGE, _CBN_SELENDOK, _GWL_STYLE = 0x0111, 1, 9, -16
_ABORT_IF_HUNG, _TIMEOUT_MS = 0x2, 2000

user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.SendMessageTimeoutW.argtypes = [
    w.HWND, w.UINT, w.WPARAM, ctypes.c_void_p, w.UINT, w.UINT, ctypes.POINTER(ctypes.c_size_t),
]  # fmt: skip


def _kind(class_name: str | None) -> str:
    name = (class_name or "").casefold()
    if name.startswith("windowsforms"):  # for example WindowsForms10.EDIT.app.0.141b42a_r8_ad1
        parts = name.split(".")
        return parts[1] if len(parts) > 1 else ""
    return name


def is_button(class_name: str | None, hwnd: int | None) -> bool:
    return bool(hwnd) and _kind(class_name) == "button"


def is_edit(class_name: str | None, hwnd: int | None) -> bool:
    return bool(hwnd) and (_kind(class_name) == "edit" or _kind(class_name).startswith("richedit"))


def press_button(hwnd: int) -> bool:
    return bool(user32.PostMessageW(hwnd, _BM_CLICK, 0, 0))


def replace_text(hwnd: int, text: str) -> None:
    _send(hwnd, _EM_SETSEL, 0, ctypes.c_void_p(-1))
    buffer = ctypes.create_unicode_buffer(text.replace("\r\n", "\n").replace("\n", "\r\n"))
    _send(hwnd, _EM_REPLACESEL, 1, ctypes.cast(buffer, ctypes.c_void_p))


def is_list_only(class_name: str | None, hwnd: int | None) -> bool:
    """A drop-down list that only takes one of its own options, with no free text."""
    return bool(hwnd) and _kind(class_name) == "combobox" and user32.GetWindowLongW(hwnd, _GWL_STYLE) & 3 == 3


def options(hwnd: int) -> list[str]:
    names = []
    for index in range(min(_send(hwnd, _CB_GETCOUNT, 0, None), 500)):
        length = _send(hwnd, _CB_GETLBTEXTLEN, index, None)
        if not 0 <= length < 10_000:
            raise PlatformError("I cannot read the options in that list")
        buffer = ctypes.create_unicode_buffer(length + 1)
        _send(hwnd, _CB_GETLBTEXT, index, ctypes.cast(buffer, ctypes.c_void_p))
        names.append(buffer.value)
    return names


def select(hwnd: int, index: int) -> bool:
    """Choose an option, then send the notices that a click in the list would have sent."""
    if _send(hwnd, _CB_SETCURSEL, index, None) != index:
        return False
    parent, number = user32.GetParent(hwnd), user32.GetDlgCtrlID(hwnd)
    for notice in (_CBN_SELENDOK, _CBN_SELCHANGE):
        _send(parent, _WM_COMMAND, notice << 16 | number & 0xFFFF, ctypes.c_void_p(hwnd))
    return True


def _send(hwnd: int, message: int, wparam: int, lparam: ctypes.c_void_p | None) -> int:
    result = ctypes.c_size_t()
    if not user32.SendMessageTimeoutW(
        hwnd, message, wparam, lparam, _ABORT_IF_HUNG, _TIMEOUT_MS, ctypes.byref(result)
    ):
        raise PlatformError("the app on screen is not responding")
    return result.value
