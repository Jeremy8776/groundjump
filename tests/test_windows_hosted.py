"""Apps that show what another process draws, such as Settings and web views, and buttons that a page makes anew.
The windows here are never shown, and nothing uses the mouse or the keyboard."""

import subprocess
import sys
import time
from dataclasses import replace
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from test_windows_slider import HiddenSlider

from groundjump.core.cancel import CancelToken
from groundjump.core.elements import Element, Rect
from groundjump.platform.base import PlatformError
from groundjump.platform.windows import aim, keyboard, win32
from groundjump.platform.windows.backend import WindowsPlatform
from groundjump.platform.windows.uia import Uia
from groundjump.platform.windows.watch import ChangeWatch

GO = CancelToken()
# A child window in the window of another process. It takes a new title each time a line comes in.
GUEST = """
import ctypes, sys, threading
from ctypes import wintypes as w
user32 = ctypes.WinDLL("user32")
user32.CreateWindowExW.restype = w.HWND
user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
user32.SetWindowTextW.argtypes = [w.HWND, w.LPCWSTR]
kind = sys.argv[3]
if kind != "Static":
    PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    class Class(ctypes.Structure):
        _fields_ = [("style", w.UINT), ("proc", PROC), ("a", ctypes.c_int), ("b", ctypes.c_int), ("module", w.HINSTANCE), ("icon", w.HANDLE),
                    ("cursor", w.HANDLE), ("brush", w.HANDLE), ("menu", w.LPCWSTR), ("name", w.LPCWSTR)]
    user32.DefWindowProcW.argtypes, user32.DefWindowProcW.restype = [w.HWND, w.UINT, w.WPARAM, w.LPARAM], ctypes.c_ssize_t
    made = Class(proc=PROC(lambda *args: user32.DefWindowProcW(*args)), name=kind)
    user32.RegisterClassW(ctypes.byref(made))
hwnd = user32.CreateWindowExW(0, kind, "guest", int(sys.argv[2]), 0, 0, 90, 20, int(sys.argv[1]), None, None, None)
print(hwnd, flush=True)
def listen():
    for line in sys.stdin:
        user32.SetWindowTextW(hwnd, line.strip())
threading.Thread(target=listen, daemon=True).start()
message = w.MSG()
while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
    user32.DispatchMessageW(ctypes.byref(message))
"""
CHILD, POPUP = 0x40000000, 0x80000000


@pytest.fixture
def host():
    made = HiddenSlider()
    yield made
    made.close()


@pytest.fixture
def guest(host):
    """Starts another process with a hidden window: inside the host's, or only owned by it, as an overlay is."""
    started = []

    def start(style, kind="Static"):
        process = subprocess.Popen(
            [sys.executable, "-c", GUEST, str(host.top), str(style), kind],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip
        started.append(process)
        return SimpleNamespace(process=process, hwnd=int(process.stdout.readline()))

    yield start
    for process in started:
        process.kill()
        process.wait(5)


def test_a_child_window_of_another_process_belongs_to_the_window_it_is_in(host, guest):
    inside, over = guest(CHILD), guest(POPUP)
    pids = win32.drawn_by(host.top)
    assert win32.pid_of(host.top) in pids and win32.pid_of(inside.hwnd) in pids and win32.pid_of(over.hwnd) not in pids
    uia = Uia()
    platform = WindowsPlatform()
    platform.uia = uia
    for window, belongs in ((inside, True), (over, False)):
        raw = uia.auto.ElementFromHandleBuildCache(window.hwnd, uia.cache)
        assert raw.CachedProcessId != win32.pid_of(host.top)
        element = Element(1, "edit", "Password", password=True, handle=raw)
        assert platform._if_in(host.top, (element, raw.CachedProcessId)) is (element if belongs else None)


def test_a_store_app_has_its_own_name_and_not_that_of_the_frame_around_it(host, guest, monkeypatch):
    guest_app = win32.app_of
    own = win32.pid_of(host.top)
    monkeypatch.setattr(win32, "app_of", lambda pid: "applicationframehost" if pid == own else guest_app(pid))
    guest(CHILD)  # some other part of the frame
    asleep = win32.describe(host.top)
    assert (asleep.app, asleep.framed) == ("applicationframehost", True)
    inside = guest(CHILD, "Windows.UI.Core.CoreWindow")
    awake = win32.describe(host.top)
    assert (awake.app, awake.framed, awake.pid) == (guest_app(win32.pid_of(inside.hwnd)), True, own) and awake.app.startswith("python")
    monkeypatch.undo()
    assert not win32.describe(host.top).framed


def test_a_change_in_that_child_window_is_heard_and_one_beside_it_is_not(host, guest):
    inside, over = guest(CHILD), guest(POPUP)
    watch = ChangeWatch(lambda pid: False, uia=False)
    try:
        watch.follow(host.top, pinned=True)
        for window, heard in ((over, False), (inside, True)):
            time.sleep(0.05)
            before = watch.mark()
            window.process.stdin.write("changed\n")
            window.process.stdin.flush()
            assert watch.wait(before, 2 if heard else 0.3) is heard
        epoch = watch.epoch
        watch.follow(host.top, pinned=True)
        assert watch.epoch == epoch  # nothing new to listen to
    finally:
        watch.close()


def test_a_web_view_that_comes_later_is_listened_to_as_well(host, guest):
    watch = ChangeWatch(lambda pid: False, uia=False)
    try:
        watch.follow(host.top, pinned=True)
        late = guest(CHILD)
        watch.follow(host.top, pinned=True)
        before = watch.mark()
        late.process.stdin.write("changed\n")
        late.process.stdin.flush()
        assert watch.wait(before, 2)
    finally:
        watch.close()


# --------------------------------------------------------- made anew by a page

SAVE = Element(1, "button", "Save", actions=frozenset({"click"}), rect=Rect(100, 100, 80, 24), handle="old")


def test_only_the_same_control_in_the_same_place_counts_as_redrawn():
    assert aim.redrawn(SAVE, replace(SAVE, id=-1, handle="new", focused=True, rect=Rect(98, 99, 84, 26)))
    others = [
        {"name": "Save as"}, {"role": "link"}, {"enabled": False}, {"hint": "delete"}, {"actions": frozenset()},
        {"rect": Rect(100, 130, 80, 24)}, {"rect": Rect(100, 100, 300, 24)}, {"rect": None}, {"password": True},
    ]  # fmt: skip
    for other in others:
        assert not aim.redrawn(SAVE, replace(SAVE, **other)), other
    nameless = replace(SAVE, name="")
    assert not aim.redrawn(nameless, nameless) and not aim.redrawn(SAVE, None)


@pytest.mark.parametrize(
    ("now", "pid", "lands"),
    [(SAVE, 50, True), (replace(SAVE, name="Buy now"), 50, False), (SAVE, 60, False)],
    ids=["redrawn", "another button", "another app"],
)
def test_a_click_by_sight_goes_on_when_the_page_only_redrew_the_button(monkeypatch, now, pid, lands):
    platform, sent = WindowsPlatform(), []
    monkeypatch.setattr(platform, "_bring_to_front", lambda: 5)
    monkeypatch.setattr(win32, "pid_of", lambda hwnd: 50)
    monkeypatch.setattr(win32, "window_at", lambda x, y: 5)
    monkeypatch.setattr(win32, "root", lambda hwnd: hwnd)
    platform.uia = SimpleNamespace(at_point=lambda x, y: (SAVE, 50), covers=lambda *_: False, window_of=lambda raw: 0)
    assert platform.element_at(140, 112) is SAVE
    platform.uia.at_point = lambda x, y: (replace(now, handle="new"), pid)

    def click(x, y, how, cancel, guard, still_there):
        still_there()
        sent.append((x, y))

    monkeypatch.setattr(keyboard, "click", click)
    if lands:
        platform.click_at(140, 112, "left", GO)
    else:
        with pytest.raises(PlatformError, match="came up"):
            platform.click_at(140, 112, "left", GO)
    assert sent == [(140, 112)] * lands
