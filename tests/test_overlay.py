"""The overlay process. The tests marked `desktop` show it for a moment over a blank window of
their own, and only ever take a picture of that window."""

import ctypes
import sys
import time
from ctypes import wintypes

import pytest

from slipstream.overlay.__main__ import Overlay, place

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_screens_left_of_the_main_one_are_not_read_as_right_aligned():
    """Tk takes "-1080" as "1080 from the right edge", which once put the overlay off screen."""
    assert place(5560, 1920, -1080, 0) == "5560x1920+-1080+0"
    assert place(1920, 2160, 0, -1080) == "1920x2160+0+-1080"


def _rect(hwnd):
    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def _windows_of(pids):
    user32, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found


@windows_only
@pytest.mark.desktop
def test_the_process_starts_covers_every_screen_and_ends():
    from slipstream.overlay.client import OverlayClient
    from slipstream.platform.windows.win32 import make_dpi_aware

    make_dpi_aware()
    user32 = ctypes.windll.user32
    client = OverlayClient(lambda text: None)
    try:
        assert client.wait_ready(20)
        client({"type": "status", "state": "idle", "text": ""})
        time.sleep(0.3)
        (hwnd,) = _windows_of(client.pids)  # the command bar is hidden until it is asked for
        assert _rect(hwnd) == tuple(user32.GetSystemMetrics(n) for n in (76, 77, 78, 79))
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), -20)
        assert style & 0x20 and style & 0x8 and style & 0x08000000  # click-through, on top, never focused
        affinity = wintypes.DWORD()
        user32.GetWindowDisplayAffinity(wintypes.HWND(hwnd), ctypes.byref(affinity))
        assert affinity.value == 0x11  # left out of screenshots
    finally:
        client.close()
    assert client._process.returncode == 0


@windows_only
@pytest.mark.desktop
@pytest.mark.parametrize("extra_left", [0, 1080])
def test_the_pill_highlight_and_label_are_really_drawn(monkeypatch, extra_left):
    """`extra_left` stands in for a second screen left of the main one."""
    import tkinter as tk

    import mss

    from slipstream.platform.windows.win32 import make_dpi_aware

    make_dpi_aware()
    metrics = ctypes.windll.user32.GetSystemMetrics
    width, height = metrics(0), metrics(1)
    monkeypatch.setattr(Overlay, "_desktop", lambda self: (-extra_left, 0, width + extra_left, height))
    monkeypatch.setattr(Overlay, "_read", lambda self: None)  # no stdin here
    overlay = Overlay()
    try:
        s = overlay.scale
        w, h = int(800 * s), int(300 * s)
        x, y = (width - w) // 2, height - h - int(40 * s)
        back = tk.Toplevel(overlay.root, bg="#dfe3ea")
        back.overrideredirect(True)
        back.attributes("-topmost", True)
        back.geometry(place(w, h, x, y))
        overlay.root.update()
        hwnd = wintypes.HWND(int(overlay.window.wm_frame(), 16))
        ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0)  # so this test can see it
        overlay.window.lift()
        overlay.handle({"type": "highlight", "rect": [x + 60, y + 60, 180, 44], "text": ""})
        overlay.handle({"type": "label", "rect": [x + 300, y + 50, 120, 30], "text": "Here", "seconds": 9})
        overlay.handle({"type": "status", "state": "confirm", "text": "OK to press Send?"})
        overlay.draw()
        end = time.monotonic() + 0.5
        while time.monotonic() < end:
            overlay.root.update()
            time.sleep(0.01)
        with mss.MSS() as screen:
            shot = screen.grab({"left": x, "top": y, "width": w, "height": h})
    finally:
        overlay.root.destroy()
    assert shot.pixel(5, 5) == (0xDF, 0xE3, 0xEA)  # see-through where nothing is drawn
    assert shot.pixel(150, 57) == (0xFB, 0x92, 0x3C)  # top edge of the highlight
    assert shot.pixel(360, 47) == (0xFA, 0xCC, 0x15)  # top edge of the label's box
    pill = {shot.pixel(w // 2, row) for row in range(h - int(60 * s), h - int(30 * s))}
    assert (0x16, 0x18, 0x1D) in pill


@windows_only
@pytest.mark.desktop
def test_the_pointer_and_card_let_clicks_through_and_never_take_the_focus():
    """On every screen there is, so also on one left of the main one."""
    from slipstream.overlay.client import OverlayClient
    from slipstream.platform.windows.layout import _monitors, _work_area
    from slipstream.platform.windows.win32 import foreground, make_dpi_aware, pid_of

    make_dpi_aware()
    user32 = ctypes.windll.user32
    user32.WindowFromPoint.restype = wintypes.HWND
    client = OverlayClient(lambda text: None)
    try:
        assert client.wait_ready(20)
        time.sleep(0.3)
        (main,) = _windows_of(client.pids)
        for monitor in _monitors():
            area = _work_area(monitor)
            x, y = area.x + area.w // 2, area.y + area.h // 3
            near = [area.x, area.y, area.w, area.h]
            client({"type": "card", "text": "It is 30 degrees.", "size": 2, "seconds": 9, "near": near})
            client({"type": "pointer", "at": [x, y], "act": "left"})
            time.sleep(0.9)
            others = [hwnd for hwnd in _windows_of(client.pids) if hwnd != main]
            assert len(others) == 2
            pointer, card = sorted((_rect(hwnd) for hwnd in others), key=lambda r: r[2] != r[3])
            assert (pointer[0] + pointer[2] // 2, pointer[1] + pointer[3] // 2) == (x, y)
            assert area.x <= card[0] and card[0] + card[2] <= area.x + area.w
            assert area.y <= card[1] and card[1] + card[3] <= area.y + area.h
            for left, top, width, height in (pointer, card):
                point = wintypes.POINT(left + width // 2, top + height // 2)
                assert user32.WindowFromPoint(point) not in {main, *others}
            for hwnd in others:
                affinity = wintypes.DWORD()
                user32.GetWindowDisplayAffinity(wintypes.HWND(hwnd), ctypes.byref(affinity))
                assert affinity.value == 0x11
            assert pid_of(foreground()) not in client.pids  # the user may switch windows meanwhile
        client({"type": "hide"})
        client({"type": "clear"})
        time.sleep(2.2)
        assert _windows_of(client.pids) == [main]
    finally:
        client.close()
