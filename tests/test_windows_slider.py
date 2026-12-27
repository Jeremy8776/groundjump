"""A real Windows slider, read and moved through UI Automation. Its window is never shown and nothing uses the mouse."""

import ctypes
import sys
import threading
from ctypes import wintypes as w

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from groundjump.core.elements import Element
from groundjump.platform.base import PlatformError
from groundjump.platform.windows import slider
from groundjump.platform.windows.uia import Uia

TBM_GETPOS, TBM_SETRANGEMIN, TBM_SETRANGEMAX, TBM_SETPOS = 0x400, 0x407, 0x408, 0x405
WM_HSCROLL, WM_VSCROLL, WM_QUIT, TBS_VERT, WS_CHILD = 0x114, 0x115, 0x12, 0x2, 0x40000000
PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
user32 = ctypes.WinDLL("user32", use_last_error=True)  # an own copy, so that its types change nothing for the app
user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.CreateWindowExW.argtypes = [
    w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID,
]  # fmt: skip
user32.CreateWindowExW.restype = w.HWND
user32.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.SetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int, PROC]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p


class HiddenSlider:
    """A slider from -10 to 50 in a window of its own thread, which writes down what the app would hear."""

    def __init__(self, style: int = 0) -> None:
        self.heard: list[tuple[int, int, int]] = []  # message, what happened, where the slider stood
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(style,), daemon=True)
        self._thread.start()
        assert self._ready.wait(5) and self.hwnd

    def _run(self, style: int) -> None:
        ctypes.WinDLL("comctl32").InitCommonControls()

        def app(hwnd, message, wparam, lparam):
            if message in (WM_HSCROLL, WM_VSCROLL):
                self.heard.append((message, wparam & 0xFFFF, user32.SendMessageW(lparam, TBM_GETPOS, 0, 0)))
            return user32.DefWindowProcW(hwnd, message, wparam, lparam)

        self._app = PROC(app)
        top = self.top = user32.CreateWindowExW(0, "Static", "hidden", 0, 0, 0, 300, 100, None, None, None, None)
        user32.SetWindowLongPtrW(top, -4, self._app)
        self.hwnd = user32.CreateWindowExW(0, "msctls_trackbar32", "Volume", WS_CHILD | style, 0, 0, 200, 40, top, None, None, None)
        for message, value in ((TBM_SETRANGEMIN, -10), (TBM_SETRANGEMAX, 50), (TBM_SETPOS, 5)):
            user32.SendMessageW(self.hwnd, message, 1, value)
        self._id = threading.get_native_id()
        self._ready.set()
        message = w.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(message))
        user32.DestroyWindow(top)

    def close(self) -> None:
        user32.PostThreadMessageW(self._id, WM_QUIT, 0, 0)
        self._thread.join(5)


@pytest.fixture(scope="module")
def uia():
    return Uia()


@pytest.fixture(params=[0, TBS_VERT], ids=["across", "upright"])
def bar(request):
    made = HiddenSlider(request.param)
    made.message = WM_VSCROLL if request.param else WM_HSCROLL
    yield made
    made.close()


def read(uia, bar):
    return uia._convert(uia.auto.ElementFromHandleBuildCache(bar.hwnd, uia.cache), 1)


def test_a_slider_is_listed_with_its_range_and_its_app_hears_it_move(uia, bar):
    element = read(uia, bar)
    assert (element.role, element.value, "set" in element.actions) == ("slider", "5 (-10 to 50)", True)
    assert uia.text(element) == "5 (-10 to 50)"
    assert uia.slide(element, "40")
    assert read(uia, bar).value == "40 (-10 to 50)"
    assert bar.heard == [(bar.message, 4, 40), (bar.message, 8, 40)]  # put there, and let go
    assert uia.slide(element, "-7") and read(uia, bar).value == "-7 (-10 to 50)"


def test_a_place_that_is_not_on_it_moves_nothing(uia, bar):
    element = read(uia, bar)
    for text in ("51", "40%", "loud"):
        with pytest.raises(PlatformError, match="-10 to 50"):
            uia.slide(element, text)
    assert uia.slide(element, "5") and bar.heard == []  # there already


class Pattern:
    """A slider of an app that has its own idea of where it may stand."""

    CurrentMinimum, CurrentMaximum = 0.0, 100.0

    def __init__(self, step: float, goes) -> None:
        self.CurrentValue, self.CurrentSmallChange, self._goes = 40.0, step, goes

    def SetValue(self, value: float) -> None:
        self.CurrentValue = self._goes(value)

    def QueryInterface(self, _: object) -> "Pattern":
        return self


class Raw:
    CachedClassName, CachedNativeWindowHandle = "Slider", 0

    def __init__(self, pattern: Pattern) -> None:
        self.GetCurrentPattern = lambda _: pattern


def test_a_slider_that_does_not_move_is_no_success(monkeypatch):
    monkeypatch.setattr(slider, "_SHOWS_S", 0.05)
    slider.move(Raw(fives := Pattern(5, lambda v: 5 * round(v / 5))), "", "71")
    assert fives.CurrentValue == 70
    slider.move(Raw(Pattern(5, lambda v: 5 * round(v / 5))), "", "41")  # 40 is as near as it gets
    with pytest.raises(PlatformError, match="stayed at 40"):
        slider.move(Raw(Pattern(1, lambda v: 40.0)), "", "80")


def test_one_that_only_listens_to_the_keyboard_gets_it(uia, monkeypatch):
    monkeypatch.setattr(slider, "_SHOWS_S", 0.05)
    raw, focused = Raw(Pattern(1, lambda v: 40.0)), []
    monkeypatch.setattr(uia, "_pattern", lambda raw, _, interface: None if interface is slider.U.IUIAutomationValuePattern else raw)
    raw.SetFocus = lambda: focused.append(True)
    with pytest.raises(PlatformError, match="stayed at 40.*arrow keys"):
        uia.slide(Element(1, "slider", "Warmth", handle=raw), "80")
    assert focused


def test_a_part_without_a_window_of_its_own_is_known_by_the_window_around_it(uia, bar):
    parts = uia.children(bar.hwnd)
    assert parts and not any(part.CachedNativeWindowHandle for part in parts)
    assert {uia.window_of(raw) for raw in (*parts, read(uia, bar).handle)} == {bar.top}
