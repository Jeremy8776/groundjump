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
        whole = tuple(user32.GetSystemMetrics(n) for n in (76, 77, 78, 79))
        (hwnd,) = [hwnd for hwnd in _windows_of(client.pids) if _rect(hwnd) == whole]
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
    overlay = Overlay(companion=False)  # the pill is for systems without the bubble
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


def _film(overlay, seconds, until=lambda: False):
    """Let the overlay run, as its own loop would."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        overlay.root.update()
        time.sleep(0.005)


@windows_only
@pytest.mark.desktop
def test_the_bubble_is_beside_the_cursor_on_every_screen_and_never_in_the_way(monkeypatch):
    """With a pretend cursor, because the real one is the user's."""
    from slipstream.overlay import native
    from slipstream.overlay.layout import inside, overlap
    from slipstream.platform.windows.layout import _monitors, _work_area
    from slipstream.platform.windows.win32 import foreground, make_dpi_aware, pid_of

    make_dpi_aware()
    user32, me = ctypes.windll.user32, {ctypes.windll.kernel32.GetCurrentProcessId()}
    user32.WindowFromPoint.restype = wintypes.HWND
    cursor = [0, 0]
    monkeypatch.setattr(native, "cursor", lambda: native.Cursor(*cursor, True, False))
    monkeypatch.setattr(Overlay, "_read", lambda self: None)
    before = native.front()
    overlay = Overlay()
    try:
        overlay.root.update()
        native.give_back(before)
        bubble = overlay.bubble
        for monitor in _monitors():
            area = _work_area(monitor)
            screen = (area.x, area.y, area.w, area.h)
            for part in ((0.5, 0.3), (0.99, 0.99), (0.01, 0.5)):  # also where there is little room
                cursor[:] = area.x + int(area.w * part[0]), area.y + int(area.h * part[1])
                overlay.handle({"type": "card", "text": "It is 30 degrees.", "size": 2, "seconds": 9, "near": None})
                overlay.handle({"type": "pointer", "at": [area.x + area.w // 2, area.y + 200], "act": "left"})
                _film(overlay, 1.3)
                words, body = _rect(bubble._words.hwnd.value), _rect(bubble._body.hwnd.value)
                assert inside(words, screen) == words and not overlap(words, (*cursor, 1, 1))
                off = body[0] + body[2] / 2 - cursor[0], body[1] + body[3] / 2 - cursor[1]
                assert 30 * overlay.scale <= (off[0] ** 2 + off[1] ** 2) ** 0.5 <= 60 * overlay.scale
                ours = _windows_of(me)
                assert len(ours) == 4  # highlights, words, droplet, pointer
                for left, top, width, height in (words, body):
                    point = wintypes.POINT(left + width // 2, top + height // 2)
                    assert user32.WindowFromPoint(point) not in ours
                for hwnd in ours:
                    affinity = wintypes.DWORD()
                    user32.GetWindowDisplayAffinity(wintypes.HWND(hwnd), ctypes.byref(affinity))
                    assert affinity.value == 0x11
                assert pid_of(foreground()) not in me  # the user may switch windows meanwhile
        overlay.handle({"type": "hide"})
        overlay.handle({"type": "clear"})
        _film(overlay, 2.5, lambda: len(_windows_of(me)) == 2)
        assert len(_windows_of(me)) == 2  # the droplet stays, the rest is gone
    finally:
        overlay.root.destroy()


@windows_only
def test_letters_of_every_language_and_the_shape_are_drawn():
    from slipstream.overlay.character import Look, Speech
    from slipstream.overlay.droplet import HALF, picture
    from slipstream.overlay.speech import Page

    page = Page(Speech("It is 30 degrees. \u6771\u4eac", step=2), (1920, 1040), 1)
    image = page.picture(page.size)
    assert image.getpixel((0, 0))[3] == 0 and image.getpixel((image.width // 2, 4))[3] > 200
    assert page.written(0.5)[0].getbbox()[2] < page.written(1)[0].getbbox()[2]
    page.picture((5, 3))  # while it grows
    sizes = [Page(Speech("It is 30 degrees.", step=step), (1920, 1040), 1).size for step in range(7)]
    assert sizes == sorted(sizes)
    long = Page(Speech("word " * 400, step=6), (1080, 1860), 1)
    assert long.size[0] <= 1080 and long.size[1] <= 1860
    drop = picture(Look(stretch=1.0, shift=(0.3, -0.9)), HALF, 1)
    assert drop.getchannel("A").crop((0, 0, HALF * 2, 1)).getextrema()[1] < 20  # nothing is cut off
