"""Windows speed and aim: change watching, kept child lists, presses and hit tests. The tests marked
`desktop` use the Groundjump test window, as in test_windows.py."""

import sys
import threading
import time
from dataclasses import replace

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from groundjump.core.cancel import CancelToken
from groundjump.core.elements import Rect
from groundjump.demo.window import DemoWindow
from groundjump.platform.base import PlatformError
from groundjump.platform.windows import win32
from groundjump.platform.windows.backend import WindowsPlatform

GO = CancelToken()


@pytest.fixture(scope="module")
def demo():
    with DemoWindow(background=True) as window:
        yield window


@pytest.fixture
def platform(demo):
    made = WindowsPlatform(pin=demo.hwnd)
    made.start()
    yield made
    made.close()


def named(platform, name, role=""):
    return next(e for e in platform.snapshot().elements if e.name == name and role in ("", e.role))


# ------------------------------------------------- pressing, aiming, watching (no desktop needed)


def _com_error(hresult):
    import comtypes

    return comtypes.COMError(hresult, "test", (None, None, None, 0, None))


def test_only_a_clear_refusal_of_a_press_is_an_error():
    """A press that timed out or failed unclearly may have landed: pressing again could do it twice."""
    from groundjump.platform.windows.press import press_without_hanging

    def fail(hresult):
        def call():
            raise _com_error(hresult)

        return call

    with pytest.raises(PlatformError, match="refused"):
        press_without_hanging(fail(-2147220992))  # not enabled
    press_without_hanging(fail(-2146233083))  # UIA_E_TIMEOUT: delivered
    press_without_hanging(fail(-2147023170))  # RPC_S_CALL_FAILED: delivered
    press_without_hanging(lambda: (_ for _ in ()).throw(RuntimeError("odd")))


def test_a_press_that_hangs_is_waited_for_only_briefly_and_proof_ends_the_wait_early():
    from groundjump.platform.windows import press

    release = threading.Event()
    started = time.perf_counter()
    press.press_without_hanging(lambda: release.wait(2))
    assert time.perf_counter() - started < press.PRESS_WAIT + 0.1

    class Proof:  # the app showed a change at once
        def wait(self, seconds, done):
            return True

        def wake(self):
            pass

    started = time.perf_counter()
    press.press_without_hanging(lambda: release.wait(2), Proof())
    assert time.perf_counter() - started < 0.05
    release.set()


def test_a_click_is_aimed_at_the_visible_part_only():
    from groundjump.platform.windows import aim

    window = Rect(0, 0, 400, 300)
    half_out = Rect(350, 100, 100, 20)  # scrolled half out of the window
    seen = aim.visible(half_out, window)
    assert seen == Rect(350, 100, 50, 20)
    spots = aim.places(seen)
    assert spots[0] == seen.center and all(seen.contains(Rect(x, y, 1, 1)) for x, y in spots)
    assert len(set(spots)) == len(spots) > 1
    assert aim.visible(Rect(500, 500, 10, 10), window) == Rect(500, 500, 10, 10)  # an open menu outside it
    assert aim.visible(Rect(10, 10, 0, 5), window) is None


class _Walker:
    def __init__(self, parents):
        self.parents = parents

    def GetParentElement(self, raw):
        return self.parents.get(raw)


class _Auto:
    def __init__(self, hit, parents):
        self.hit, self.RawViewWalker = hit, _Walker(parents)

    def ElementFromPoint(self, point):
        return self.hit

    def CompareElements(self, one, other):
        return one == other


def test_the_hit_test_climbs_from_the_text_inside_a_button_but_not_too_far():
    from groundjump.platform.windows.uia import Uia

    uia = Uia.__new__(Uia)
    uia.auto = _Auto("text", {"text": "button", "button": "pane", "pane": "window"})
    assert uia.covers("button", 1, 1)  # the text inside the button is on top: a good click
    assert not uia.covers("other button", 1, 1)  # a toast or menu: refused
    uia.auto = _Auto("deep", {f"level{i}": f"level{i + 1}" for i in range(10)} | {"deep": "level0"})
    assert not uia.covers("level9", 1, 1)


def test_an_app_that_only_names_the_container_at_a_point_can_still_be_clicked():
    from groundjump.platform.windows.uia import Uia

    uia = Uia.__new__(Uia)
    uia.auto = _Auto("window", {"button": "row", "row": "window", "other": "popup"})
    assert uia.covers("button", 1, 1)
    assert not uia.covers("other", 1, 1)


def test_only_the_users_own_keys_and_buttons_count_as_input(monkeypatch):
    from groundjump.platform.windows import idle, keyboard

    clock = {"now": 100_000, "input": 99_900, "at": [(5, 5, 0)] * 9}

    class User32:
        def GetLastInputInfo(self, info):
            info._obj.tick = clock["input"]
            return True

    class Kernel32:
        def GetTickCount(self):
            return clock["now"]

    monkeypatch.setattr(idle, "user32", User32())
    monkeypatch.setattr(idle, "kernel32", Kernel32())
    monkeypatch.setattr(keyboard, "pointer", lambda: clock["at"].pop())
    watch = idle.Idle()
    monkeypatch.setattr(keyboard, "sent_at", 99_890)  # that input was ours, a clock tick apart
    assert watch.last_input() == 0.0
    monkeypatch.setattr(keyboard, "sent_at", 90_000)
    clock["at"] = [(5, 5, 0), (9, 5, 0)]  # the mouse is moving
    assert watch.last_input() == 0.0
    clock["at"] = [(5, 5, 0), (5, 5, 0)]
    assert time.monotonic() - watch.last_input() == pytest.approx(0.1, abs=0.05)
    seen = watch.last_input
    clock["input"] = 95_000  # long ago: nothing new
    assert time.monotonic() - seen() < 1


def test_a_click_that_lost_its_target_sends_no_button_and_gives_the_mouse_back(monkeypatch):
    from groundjump.platform.windows import keyboard

    sent, moves = [], []
    monkeypatch.setattr(keyboard, "_send", sent.append)
    monkeypatch.setattr(keyboard, "_move", lambda x, y: moves.append((x, y)))
    monkeypatch.setattr(keyboard, "pointer", lambda: (5, 6, 0))
    monkeypatch.setattr(keyboard, "HOVER", 0)

    def covered():
        raise PlatformError("something came up over that element, so I did not click")

    with pytest.raises(PlatformError, match="came up"):
        keyboard.click(100, 100, "left", GO, lambda: None, covered)
    assert sent == [] and moves == [(100, 100), (5, 6)]


def test_waiting_for_a_change_ends_on_stop_and_on_a_change():
    from groundjump.core.cancel import Cancelled
    from groundjump.platform.windows.watch import ChangeWatch

    watch = ChangeWatch(lambda pid: False, uia=False)
    watch.follow(0, pinned=True)  # or every window that comes to the front of the real desktop meanwhile counts too
    try:
        before = watch.mark()
        assert watch.wait(before, 0.05) is False
        threading.Timer(0.05, watch._tick).start()
        started = time.perf_counter()
        assert watch.wait(before, 2) is True and time.perf_counter() - started < 0.5
        token, before = CancelToken(), watch.mark()
        threading.Timer(0.05, token.cancel).start()
        started = time.perf_counter()
        with pytest.raises(Cancelled):
            watch.wait(before, 5, token)
        assert time.perf_counter() - started < 0.2
        assert watch.flush(2)  # the usual 0.05 s are too short on a busy computer
    finally:
        watch.close()
    assert not watch._thread.is_alive()


def test_only_comings_and_goings_at_the_top_make_the_children_be_listed_again():
    from groundjump.platform.windows.tree import _children_changed

    root, child = 1000, 2000
    assert not _children_changed(root, {child}, set())
    assert _children_changed(root, {child}, {(0x8004, root, -4)})  # reorder on the window itself
    assert _children_changed(root, {child}, {(0x8003, child, 0)})  # a child window hidden
    assert not _children_changed(root, {child}, {(0x8002, child, -4)})  # something inside the child shown
    assert not _children_changed(root, {child}, {(0x8001, 3000, 0)})  # an unknown window destroyed


# ------------------------------------------------- speed and aim on the desktop


def _full_read(platform):
    from groundjump.platform.windows.backend import MAX_ELEMENTS

    found, _ = platform.uia.window_elements(platform.pin, 1, MAX_ELEMENTS)
    return [replace(e, id=i) for i, e in enumerate(found, 1)]


def _same_as_a_full_read(platform):
    """The app may change between the two reads, so a difference must show twice."""
    for _ in range(2):
        if platform.snapshot().elements == _full_read(platform):
            return True
        time.sleep(0.1)
    return False


@pytest.mark.desktop
def test_a_snapshot_is_the_same_as_a_full_read_after_each_change(platform, demo):
    """The list of child windows is kept between snapshots: what it shows must not differ in any way."""
    assert _same_as_a_full_read(platform)
    listed = platform.tree.listed
    steps = [
        lambda: platform.set_text(named(platform, "Subject", "edit"), "Lunch", GO),
        lambda: platform.click(named(platform, "Urgent"), "left", GO),
        lambda: platform.click(named(platform, "New game"), "left", GO),
        lambda: platform.click(named(platform, "Top right"), "left", GO),
        lambda: platform.set_text(
            named(platform, "Folder", "combobox"), "home", GO
        ),  # changes without an event
        lambda: platform.scroll("down", 3, None, GO),
        lambda: platform.click(named(platform, "Delete draft"), "left", GO),
    ]
    for step in steps:
        step()
        time.sleep(0.1)
        assert _same_as_a_full_read(platform)
    assert platform.tree.listed - listed < len(steps)  # the listing was really kept


@pytest.mark.desktop
def test_a_press_is_noticed_within_milliseconds(platform, demo):
    game = named(platform, "New game")
    platform.watch()
    assert platform.changed(0.3, GO) is False  # nothing happens by itself
    platform.watch()
    started = time.perf_counter()
    platform.click(game, "left", GO)
    assert platform.changed(1, GO) is True and time.perf_counter() - started < 0.1


def _cover(rect):
    """A window of this test over a part of the screen, as a toast or menu would come up."""
    import tkinter as tk

    win32.make_dpi_aware()
    cover = tk.Tk()
    cover.overrideredirect(True)
    cover.attributes("-topmost", True)
    cover.geometry(f"{rect.w}x{rect.h}+{rect.x}+{rect.y}")
    cover.update()
    return cover


@pytest.mark.desktop
def test_a_click_never_lands_on_something_that_came_up_over_its_target(platform, demo):
    """Brings the test window to the front for about a second."""
    button = named(platform, "New game")
    games, spot = demo.state()["games"], button.rect.center
    assert platform.element_at(*spot).name == "New game"
    cover = _cover(button.rect)
    try:
        with pytest.raises(PlatformError, match="came up|hidden"):
            platform.click(button, "double", GO)
        with pytest.raises(PlatformError, match="came up|another window"):
            platform.click_at(*spot, "left", GO)
    finally:
        cover.destroy()
    time.sleep(0.2)
    assert demo.state()["games"] == games
    platform.click_at(*spot, "left", GO)
    assert demo.wait_for(lambda s: s["games"] == games + 1)


@pytest.mark.desktop
def test_a_half_covered_button_is_clicked_on_its_visible_part(platform, demo):
    """Brings the test window to the front for about a second."""
    button = named(platform, "New game")
    games, box = demo.state()["games"], button.rect
    cover = _cover(Rect(box.x, box.y, box.w * 2 // 3, box.h))  # the middle is covered
    try:
        platform.click(button, "right", GO)  # the mouse path, as for a right or double click
    finally:
        cover.destroy()
    time.sleep(0.2)
    assert demo.state()["games"] == games  # a right click does not press it, but it did land: no error
