"""The Linux backend on a real X11 desktop with AT-SPI. Marked `linuxdesktop`; they skip themselves anywhere
else. They open the GTK test window from tests/linux_testapp.py, which takes the focus, read and work only
that, and check what really happened in the window's own state file. CI runs them under Xvfb.

Tests that change the screens set up by the X server only run with GROUNDJUMP_XVFB=1, so never on a real desktop.
"""

import json
import os
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

if not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"):
    pytest.skip("needs Linux with an X11 display", allow_module_level=True)
try:
    from groundjump.platform.linux_bus import Bus

    Bus().close()
except Exception as exc:  # noqa: BLE001  (any reason the accessibility bus cannot be used)
    pytest.skip(f"needs the AT-SPI bus: {exc}", allow_module_level=True)

from groundjump.core.arrange import placed
from groundjump.core.cancel import Cancelled, CancelToken
from groundjump.core.elements import Rect
from groundjump.platform.base import PlatformError
from groundjump.platform.linux import LinuxPlatform

pytestmark = pytest.mark.linuxdesktop
GO = CancelToken()
APP = Path(__file__).with_name("linux_testapp.py")
XVFB = os.environ.get("GROUNDJUMP_XVFB") == "1"
START_SECONDS = 30.0  # to load GTK on a cold CI machine. What the window does after that gets 5 s


def _logs() -> str:
    """What the test windows said, and whether they still run, for failures."""
    return "\n".join(f"{w.path.name} {'runs' if w.process.poll() is None else f'ended with {w.process.poll()}'}: {w.log.read_text(errors='replace')[-800:]}" for w in GtkWindow.made)


class GtkWindow:
    made: list["GtkWindow"] = []

    def __init__(self, folder: Path, *extra: str) -> None:
        self.path = folder / f"state{len(extra)}{time.monotonic_ns()}.json"
        self.log = self.path.with_suffix(".log")
        with self.log.open("wb") as log:
            self.process = subprocess.Popen([sys.executable, str(APP), str(self.path), *extra], stdout=log, stderr=log)
        GtkWindow.made.append(self)
        self.wait_for(lambda s: s["ready"], START_SECONDS)
        time.sleep(0.3)  # the window manager still has to show it

    def state(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"ready": False}

    def wait_for(self, test, seconds: float = 5.0) -> dict:
        deadline = time.monotonic() + seconds
        while True:
            state = self.state()
            if state.get("ready") and test(state):
                return state
            if time.monotonic() > deadline or self.process.poll() is not None:
                said = self.log.read_text(encoding="utf-8", errors="replace")[-2000:]
                raise AssertionError(f"the test window never got there: { {k: str(v)[:80] for k, v in state.items()} }\n{said}")
            time.sleep(0.02)

    def close(self) -> None:
        self.process.terminate()
        self.process.wait(5)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    made = GtkWindow(tmp_path_factory.mktemp("linux"))
    yield made
    made.close()


@pytest.fixture
def platform(app):
    made = LinuxPlatform()
    made.start()
    made.focus_window(made.current_window())
    yield made
    made.close()


def named(platform, name, role=""):
    snap = platform.snapshot()
    found = next((e for e in snap.elements if e.name == name and role in ("", e.role)), None)
    assert found, f"no {role or 'element'} {name!r} in:\n{snap.render()}\n{_logs()}"
    return found


def test_reading_the_window(platform):
    snap = platform.snapshot()
    names = [e.name for e in snap.elements]
    assert snap.window.title == "Groundjump Linux Test Window" and snap.window.pid
    assert {"To", "Subject", "Password", "Urgent", "Send", "A1", "D4", "Click area"} <= set(names)
    assert names.index("To") < names.index("Subject") < names.index("Send") < names.index("A1") < names.index("D4")
    assert named(platform, "Urgent").checked is False and named(platform, "To", "edit").actions >= {"set"}
    assert any(n.startswith("Press ") for n in names)
    assert named(platform, "Password", "edit").password and "password-field" in snap.render()


def test_pressing_and_setting_without_the_keyboard(platform, app):
    platform.set_text(named(platform, "To", "edit"), "andrew@example.test £ é 😀", GO)
    platform.click(named(platform, "Urgent"), "left", GO)
    platform.click(named(platform, "Send"), "left", GO)
    state = app.wait_for(lambda s: s["sent"])
    assert state["to"] == "andrew@example.test £ é 😀" and state["urgent"] is True
    assert state["sent"][-1]["to"] == state["to"]
    assert named(platform, "Urgent").checked is True
    assert platform.read_text(named(platform, "To", "edit")) == state["to"]


def test_a_password_is_never_read(platform, app):
    secret = "hunter2-do-not-show"
    platform.set_text(named(platform, "Password", "edit"), secret, GO)
    app.wait_for(lambda s: s["password"] == secret)
    field = named(platform, "Password", "edit")
    assert field.value == "" and secret not in platform.snapshot().render()
    assert secret not in platform.read_text(field) and platform.refresh(field).value == ""


def test_focus_and_the_element_at_a_point(platform):
    subject = named(platform, "Subject", "edit")
    platform.click(subject, "left", GO)
    assert platform.focused().name == "Subject"
    send = named(platform, "Send")
    assert platform.element_at(*send.rect.center).name == "Send"


def test_real_keys_and_typing_and_stopping_them(platform, app):
    subject = named(platform, "Subject", "edit")
    platform.set_text(subject, "", GO)
    platform.click(subject, "left", GO)
    platform.type_text("Héllo 😀 ok, ÀÉ €", GO)
    app.wait_for(lambda s: s["subject"] == "Héllo 😀 ok, ÀÉ €")
    platform.press("ctrl+a", 1, GO)
    platform.press("F5", 1, GO)
    keys = app.wait_for(lambda s: "F5" in s["keys"])["keys"]
    assert "<Primary>a" in keys
    platform.set_text(subject, "", GO)
    token = CancelToken()
    threading.Timer(0.1, token.cancel).start()
    started = time.perf_counter()
    with pytest.raises(Cancelled):
        platform.type_text("x" * 5000, token)
    assert time.perf_counter() - started < 0.3
    time.sleep(0.2)
    assert 0 < app.state()["subject"].count("x") < 5000


@pytest.mark.skipif(not XVFB, reason="turns Caps Lock on")
def test_caps_lock_does_not_turn_typed_letters_round(platform, app):
    subject, x = named(platform, "Subject", "edit"), platform.x
    platform.set_text(subject, "", GO)
    platform.click(subject, "left", GO)
    x.chord("capslock", 1, GO, lambda: None)
    try:
        assert x._caps_lock()
        platform.type_text("Hello é, ÀB", GO)
        app.wait_for(lambda s: s["subject"] == "Hello é, ÀB")
        assert x._caps_lock()
    finally:
        x.chord("capslock", 1, GO, lambda: None)


def test_typing_never_spills_into_another_window(platform, app, tmp_path):
    subject = named(platform, "Subject", "edit")
    platform.set_text(subject, "", GO)
    platform.click(subject, "left", GO)
    intruder = GtkWindow(tmp_path, "--intruder")  # takes the focus half a second after it opens
    try:
        platform.focus_window(next(w for w in platform._windows() if w.title == "Groundjump Linux Test Window"))
        with pytest.raises(PlatformError, match="came to the front"):
            platform.type_text("y" * 20000, GO)
        intruder.wait_for(lambda s: s["front"])
        time.sleep(0.2)
        assert len(intruder.state()["typed"]) <= 1  # the focus can move between the check and the key
        assert 0 < app.state()["subject"].count("y") < 20000
    finally:
        intruder.close()


def test_scrolling_a_list(platform, app):
    inbox = named(platform, "Inbox")
    platform.scroll("down", 5, inbox, GO)
    app.wait_for(lambda s: s["scroll"] > 0)
    platform.scroll("top", 1, inbox, GO)
    app.wait_for(lambda s: s["scroll"] == 0)


def test_clicks_by_position_and_the_mouse_goes_back(platform, app):
    area = named(platform, "Click area").rect.center
    before = platform.pointer()
    count = len(app.state()["clicks"])
    for how in ("left", "double", "right"):
        platform.click_at(*area, how, GO)
        time.sleep(1.1)  # longer than any double-click time, so that two of these are never joined into one
    clicks = app.wait_for(lambda s: len(s["clicks"]) >= count + 4)["clicks"][count:]
    assert clicks == ["left", "left", "left", "double", "right"][-len(clicks) :] and clicks[-1] == "right"
    after = platform.pointer()
    assert after[:2] == before[:2] and after[2] != before[2]


def test_the_mouse_never_presses_a_window_that_lies_over_the_one_in_front(platform, app, tmp_path):
    x, y = named(platform, "Click area").rect.center
    before = len(app.state()["clicks"])
    cover = GtkWindow(tmp_path, "--cover")
    try:
        assert platform.current_window().title == "Groundjump Linux Test Window"  # it still has the focus
        for act in (lambda: platform.click_at(x, y, "left", GO), lambda: platform.drag(x, y, x + 20, y, GO)):
            with pytest.raises(PlatformError, match="lies over that place"):
                act()
        time.sleep(0.2)
        assert cover.state()["clicks"] == 0 and len(app.state()["clicks"]) == before
    finally:
        cover.close()
    time.sleep(0.2)
    platform.click_at(x, y, "left", GO)
    app.wait_for(lambda s: len(s["clicks"]) == before + 1)


def test_noticing_a_change_and_stopping_the_wait(platform, app):
    platform.snapshot()
    platform.watch()
    assert platform.changed(0.15, GO) is False
    platform.watch()
    platform.click(named(platform, "A1"), "left", GO)
    started = time.perf_counter()
    assert platform.changed(1.0, GO) is True
    assert time.perf_counter() - started < 0.5
    time.sleep(0.3)  # the last events of that press
    token = CancelToken()
    threading.Timer(0.05, token.cancel).start()
    platform.watch()
    started = time.perf_counter()
    with pytest.raises(Cancelled):
        platform.changed(5.0, token)
    assert time.perf_counter() - started < 0.2


def test_screens_and_moving_the_window(platform):
    screens = platform.screens()
    assert screens and screens[0].main and screens[0].work.area > 0
    window = platform.current_window()
    try:
        for place in ("left", "bottom_right"):
            platform.arrange_window(window, place)
            time.sleep(0.1)
            goal, now = placed(platform.snapshot().screen.work, place), platform.current_window().rect
            assert abs(now.x - goal.x) <= 2 and abs(now.y - goal.y) <= 2 and abs(now.w - goal.w) <= 2, (now, goal)
        platform.arrange_window(window, "maximise")
        assert platform.current_window().rect.w >= screens[0].work.w - 2
        platform.arrange_window(window, "minimise")
        assert window.title in [w.title for w in platform._windows()]
        platform.arrange_window(window, "restore")
    finally:
        platform.arrange_window(window, "restore")
        platform.arrange_window(window, "top_left")


@pytest.mark.skipif(not XVFB, reason="changes the screens of the X server")
def test_two_screens_and_the_next_screen(platform):
    output = subprocess.run(["xrandr", "--listmonitors"], capture_output=True, text=True, check=True).stdout.split()[-1]
    subprocess.run(["xrandr", "--setmonitor", "gj-left", "800/200x1000/250+0+0", output], check=True)
    subprocess.run(["xrandr", "--setmonitor", "gj-right", "800/200x1000/250+800+0", "none"], check=True)
    try:
        screens = platform.screens()
        assert [s.rect for s in screens] == [Rect(0, 0, 800, 1000), Rect(800, 0, 800, 1000)] and screens[0].main
        window = platform.current_window()
        platform.arrange_window(window, "left", screens[1])
        assert platform.snapshot().screen == screens[1]
        platform.arrange_window(window, "next_screen")
        assert platform.snapshot().screen == screens[0]
    finally:
        for name in ("gj-left", "gj-right"):
            subprocess.run(["xrandr", "--delmonitor", name], check=False)


def test_see_then_click_loop(platform, app):
    """The target game without a model: read, find the target the window asks for, read it again as the
    safety check does, and press it. Then wait for a sign of change, and read until the window asks for
    another one. Prints presses per minute."""
    before = app.state()
    start, times, reads, pressed = before["hits"] + before["misses"], [], [], ""
    began = time.perf_counter()
    while len(times) < 40:
        read = time.perf_counter()
        snap = platform.snapshot()
        reads.append(time.perf_counter() - read)
        wanted = next(e.name.removeprefix("Press ") for e in snap.elements if e.name.startswith("Press "))
        if wanted == pressed:  # the window has not shown the change yet
            platform.changed(0.05, GO)
            continue
        target = platform.refresh(next(e for e in snap.elements if e.name == wanted and e.role == "button"))
        platform.watch()
        platform.click(target, "left", GO)
        pressed = wanted
        platform.changed(1.0, GO)
        times.append(time.perf_counter() - began)
        began = time.perf_counter()
    state = app.wait_for(lambda s: s["hits"] + s["misses"] >= start + 40)
    assert state["misses"] == before["misses"] and state["hits"] == before["hits"] + 40
    per_minute = 60 / statistics.median(times)
    print(f"\nsee-then-click: {per_minute:.0f} presses per minute, {len(reads)} reads for 40 presses, "
          f"read median {statistics.median(reads) * 1000:.1f} ms")  # fmt: skip
    assert per_minute > 100


def test_without_x11_only_elements_work(app, monkeypatch):
    """What is left on Wayland: AT-SPI alone. Run on X11 with Wayland pretended, so the app is not a real
    Wayland client and this says nothing about the coordinates such apps report."""
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    made = LinuxPlatform()
    made.start()
    try:
        assert made.x is None and made.caps.notes and made.screens() == [] and made.pointer() is None
        snap = made.snapshot()
        assert snap.window.title == "Groundjump Linux Test Window", snap.render()
        made.set_text(next(e for e in snap.elements if e.name == "To" and e.role == "edit"), "wayland@example.test", GO)
        app.wait_for(lambda s: s["to"] == "wayland@example.test")
        for refused in (lambda: made.type_text("x", GO), lambda: made.press("enter", 1, GO),
                        lambda: made.click_at(1, 1, "left", GO), lambda: made.hotkeys().start(None, None)):  # fmt: skip
            with pytest.raises(PlatformError, match="Wayland"):
                refused()
    finally:
        made.close()
