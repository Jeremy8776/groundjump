"""Windows parts. The tests marked `desktop` open the Groundjump test window, read and press
only that, and check what really happened in the window's own state file."""

import asyncio
import ctypes
import sys
import threading
import time
from ctypes import wintypes as w
from dataclasses import replace

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from groundjump.core.arrange import placed
from groundjump.core.cancel import Cancelled, CancelToken
from groundjump.core.elements import Rect
from groundjump.core.engine import Engine
from groundjump.core.events import Events
from groundjump.core.space import free_place
from groundjump.demo.window import DemoWindow
from groundjump.models.registry import create_model, pick_local_model
from groundjump.platform.base import KeyBindings, KeyHandlers, PlatformError
from groundjump.platform.windows import layout, win32
from groundjump.platform.windows.backend import WindowsPlatform
from groundjump.platform.windows.hotkeys import WindowsHotkeys
from groundjump.platform.windows.keyboard import VK, parse_chord


def test_chords():
    assert parse_chord("Ctrl + Shift + S") == ([VK["ctrl"], VK["shift"]], ord("S"))
    assert parse_chord("f9") == ([], 0x78) and parse_chord("pagedown")[1] == VK["pagedown"]
    assert parse_chord("ctrl++")[0][0] == VK["ctrl"]
    for bad in ("hyper+a", "ctrl+banana"):
        with pytest.raises(PlatformError):
            parse_chord(bad)


def test_a_taken_stop_key_prevents_starting():
    keys = KeyBindings(talk="", stop="ctrl+alt+shift+f11", command_bar="", approve="", deny="")
    handlers = KeyHandlers(stop=lambda: None)
    first, second = WindowsHotkeys(), WindowsHotkeys()
    assert first.start(keys, handlers) == []
    try:
        with pytest.raises(PlatformError, match="taken"):
            second.start(keys, handlers)
    finally:
        first.close()
    third = WindowsHotkeys()  # closing gives the key back
    assert third.start(keys, handlers) == []
    third.close()


@pytest.fixture
def pretend_keys(monkeypatch):
    """No key is registered. `taken` are the numbers of those that another app has."""
    taken = set()

    def register(self, number, keys):
        parse_chord(keys)
        return number not in taken

    monkeypatch.setattr(WindowsHotkeys, "_register", register)
    return taken


def _start(**keys):
    bindings, hotkeys = KeyBindings(**keys), WindowsHotkeys()
    try:
        return bindings, hotkeys.start(bindings, KeyHandlers(stop=lambda: None))
    finally:
        hotkeys.close()


@pytest.mark.parametrize("name", ["talk", "command_bar", "approve", "deny"])
def test_a_typo_in_another_key_does_not_blame_the_stop_key(pretend_keys, name):
    bindings, problems = _start(**{name: "ctrl+alt+yes"})
    (problem,) = problems
    assert f'{name} = "ctrl+alt+yes"' in problem and "config.toml" in problem and "'yes'" in problem
    assert getattr(bindings, name) == "" and bindings.stop  # so nobody is told to press it


def test_a_typo_in_the_stop_key_says_so_and_names_the_right_file(pretend_keys):
    for wrong, says in (("ctrl+alt+banana", "is not a key"), ("", "no stop key")):
        with pytest.raises(PlatformError, match=says) as caught:
            _start(stop=wrong)
        assert "config.toml" in str(caught.value) and "taken" not in str(caught.value)


def test_a_taken_key_is_not_offered_any_more(pretend_keys):
    pretend_keys.add(4)
    bindings, (problem,) = _start()
    assert bindings.approve == "" and bindings.deny and "ctrl+alt+y is taken" in problem and "approve under [keys]" in problem
    pretend_keys.add(1)
    with pytest.raises(PlatformError, match="taken") as caught:
        _start()
    assert "groundjump.toml" not in str(caught.value) and "config.toml" in str(caught.value)


# ------------------------------------------------------------------ desktop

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


@pytest.mark.desktop
def test_reading_the_window(platform):
    snap = platform.snapshot()
    names = [e.name for e in snap.elements]
    assert {"To", "Subject", "Message body", "Urgent", "Send", "Centre", "Password"} <= set(names)
    assert "Line up" not in names and not snap.truncated
    assert named(platform, "Password").password and "password-field" in snap.render()


@pytest.mark.desktop
def test_acting_without_the_keyboard_or_focus(platform, demo):
    platform.set_text(named(platform, "To", "edit"), "andrew@example.test", GO)
    platform.set_text(named(platform, "Message body"), "One\nTwo £ é 😀", GO)
    platform.click(named(platform, "Urgent"), "left", GO)
    platform.set_text(named(platform, "Folder", "combobox"), "travel", GO)
    platform.click(named(platform, "Centre"), "left", GO)
    state = demo.wait_for(lambda s: s["moves"] and s["folder"])
    assert (state["to"], state["urgent"], state["folder"]) == ("andrew@example.test", True, "Travel")
    assert state["body"].replace("\r\n", "\n") == "One\nTwo £ é 😀"
    assert platform.read_text(named(platform, "Message body")).replace("\r", "\n").count("Two") == 1


@pytest.mark.desktop
def test_an_option_that_does_not_exist_is_an_error(platform):
    with pytest.raises(PlatformError, match="Work, Home, Travel"):
        platform.set_text(named(platform, "Folder", "combobox"), "Moon", GO)


@pytest.mark.desktop
def test_a_button_that_opens_a_dialog_does_not_hang(platform):
    started = time.perf_counter()
    platform.click(named(platform, "Show dialog"), "left", GO)
    assert time.perf_counter() - started < 0.5
    time.sleep(0.3)
    snap = platform.snapshot()
    assert snap.window.title == "Test dialog"
    platform.click(next(e for e in snap.elements if e.name in {"Cancel", "OK"}), "left", GO)
    time.sleep(0.2)
    assert platform.snapshot().window.title == "Groundjump Test Window"


@pytest.mark.desktop
def test_real_keystrokes_and_stopping_them(platform, demo):
    """Brings the test window to the front for about two seconds."""
    subject = named(platform, "Subject", "edit")
    platform.set_text(subject, "", GO)
    platform.click(subject, "left", GO)
    platform.type_text("Héllo 😀", GO)
    demo.wait_for(lambda s: s["subject"] == "Héllo 😀")
    token = CancelToken()
    threading.Timer(0.1, token.cancel).start()
    with pytest.raises(Cancelled):
        platform.type_text("x" * 5000, token)
    time.sleep(0.3)
    assert demo.wait_for(lambda s: 0 < s["subject"].count("x") < 2000)


def test_typing_never_spills_into_another_window(monkeypatch):
    """If something else comes to the front, typing stops instead of going there."""
    from groundjump.platform.windows import keyboard

    sent = []
    monkeypatch.setattr(keyboard, "_send", sent.append)

    def lost():
        raise PlatformError("another window is in front")

    with pytest.raises(PlatformError):
        keyboard.type_text("secret", GO, lost)
    assert sent == []


@pytest.mark.desktop
@pytest.mark.localmodel
async def test_a_typed_instruction_completes_a_task_with_a_local_model():
    with DemoWindow(background=True) as demo:
        await _email_task(demo)


async def _email_task(demo):
    spec = await pick_local_model()
    if not spec:
        pytest.skip("no local model")
    asked = []

    def sink(event):
        if event["type"] == "confirm":
            asked.append(event["text"])
            engine.decide(True)

    loop = asyncio.get_running_loop()
    engine = Engine(
        WindowsPlatform(pin=demo.hwnd), create_model(spec), Events(lambda e: loop.call_soon(sink, e))
    )
    await engine.start()
    await engine.warm_up()
    engine.submit("email andrew@example.test about lunch on Friday, mark it urgent and send it")
    await engine.wait()
    await engine.close()
    sent = demo.wait_for(lambda s: s["sent"])["sent"]
    assert len(sent) == 1 and len(asked) == 1
    assert sent[0]["to"] == "andrew@example.test" and "lunch" in sent[0]["body"].casefold()


@pytest.mark.desktop
def test_moving_the_window(platform, demo):
    window = platform.current_window()
    before = win32.frame_of(demo.hwnd)
    try:
        for place in ("left", "bottom_right"):
            platform.arrange_window(window, place)
            time.sleep(0.2)
            goal = placed(platform.snapshot().screen.work, place)
            now = win32.frame_of(demo.hwnd)
            assert abs(now.x - goal.x) <= 2 and abs(now.y - goal.y) <= 2 and abs(now.w - goal.w) <= 2
        platform.arrange_window(window, "minimise")
        assert layout.user32.IsIconic(demo.hwnd)
        assert window.title in [w.title for w in platform._windows()]
        platform.arrange_window(window, "restore")
        assert not layout.user32.IsIconic(demo.hwnd)
    finally:
        layout._restore(demo.hwnd)
        layout._move(demo.hwnd, before)


@pytest.mark.desktop
def test_a_minimised_window_and_one_with_a_dialog_come_to_the_front(platform):
    """Brings the test window to the front for about a second."""
    window = platform.snapshot().window
    platform.arrange_window(window, "minimise")
    platform.focus_window(window)
    assert win32.root(win32.foreground()) == window.id and not layout.user32.IsIconic(window.id)
    platform.click(named(platform, "Show dialog"), "left", GO)
    time.sleep(0.3)
    platform.focus_window(window)  # Windows takes no input there while the dialog is open
    assert platform.snapshot().window.title == "Test dialog"
    platform.press("escape", 1, GO)
    time.sleep(0.2)
    assert platform.snapshot().window.id == window.id


@pytest.mark.desktop
def test_the_window_goes_to_every_screen_by_number_and_back(platform, demo):
    screens, before = platform.screens(), win32.frame_of(demo.hwnd)
    if len(screens) < 2:
        pytest.skip("only one screen")
    window = platform.current_window()
    try:
        for screen in screens[1:]:
            for place in ("", "top_left", "maximise"):
                platform.arrange_window(window, place, screen)
                time.sleep(0.3)
                snap = platform.snapshot()
                assert snap.screen == screen and screen.rect.contains(win32.rect_of(demo.hwnd))
                assert f"(screen {screens.index(screen) + 1})" in snap.render()
        platform.arrange_window(window, "next_screen")
        assert layout.user32.IsZoomed(demo.hwnd) and platform.snapshot().screen != screens[-1]  # still full size
        gone = replace(screens[1], id=12345)
        with pytest.raises(PlatformError, match="not connected"):
            platform.arrange_window(window, "left", gone)
    finally:
        layout._restore(demo.hwnd)
        layout._move(demo.hwnd, before)


@pytest.mark.desktop
def test_a_drawing_finds_the_blank_part_of_a_window(platform):
    """The picture is of the screen, so the test window has to be in front, as a user's window is."""
    platform._bring_to_front()
    time.sleep(0.3)
    snap = platform.snapshot()
    sight = platform.sight(snap.screen)
    assert sight.rect == snap.window.rect and sight.image.size == (sight.rect.w, sight.rect.h)
    place = free_place(sight, sight.rect.center, 400)
    at = ctypes.WinDLL("user32").WindowFromPoint  # a copy of its own, so the types stay in this test
    at.argtypes, at.restype = [w.POINT], w.HWND
    area = sight.rect
    points = [(area.x + area.w * i // 6, area.y + area.h * j // 6) for i in range(1, 6) for j in range(1, 6)]
    shown = sum(win32.root(at(w.POINT(*p)) or 0) == platform.pin for p in points)
    assert shown == len(points), f"another window covers the test window: {shown} of {len(points)} points show it"

    def words(e) -> Rect:
        """A label's box can be far wider than its words (Status: 600 px for "Ready"), and the rest of it is free."""
        wide = min(e.rect.w, 14 * len(e.name)) if e.role == "text" else e.rect.w
        return Rect(e.rect.x, e.rect.y, wide, e.rect.h)

    under = [
        (e.role, e.name, e.rect)
        for e in snap.elements
        if place and e.rect and words(e).shared(place) and e.role in {"button", "edit", "text", "checkbox"}
    ]
    assert not under, f"{place} covers {under}"


@pytest.mark.desktop
def test_the_mouse_draws_in_an_app_and_stays_on_the_canvas():
    """On a canvas of this test, which comes to the front for about a second."""
    import tkinter as tk

    from groundjump.core.drawing import within
    from groundjump.platform.windows import keyboard

    win32.make_dpi_aware()
    root, seen = tk.Tk(), []
    try:
        root.geometry("420x320+300+300")
        root.attributes("-topmost", True)
        canvas = tk.Canvas(root, width=400, height=300, bg="white")
        canvas.pack()
        for event, kind in (("<Button-1>", "down"), ("<B1-Motion>", "move"), ("<ButtonRelease-1>", "up")):
            canvas.bind(event, lambda e, kind=kind: seen.append((kind, e.x_root, e.y_root)))
        root.update()
        area = Rect(canvas.winfo_rootx() + 5, canvas.winfo_rooty() + 5, 390, 290)
        strokes = within("M100 100 L900 100 M100 300 L5000 300", area)
        ends, done = [], threading.Event()

        def paint():  # the mouse is read right before and after, so that a nudge of the desk does not count
            ends.append(keyboard.pointer()[:2])
            try:
                keyboard.paint(strokes, GO, lambda: None)
                ends.append(keyboard.pointer()[:2])
            finally:
                done.set()

        thread = threading.Thread(target=paint, daemon=True)
        thread.start()
        while not done.is_set():
            root.update()
            time.sleep(0.001)
        root.update()
        assert [kind for kind, *_ in seen if kind != "move"] == ["down", "up"] * 2
        assert sum(kind == "move" for kind, *_ in seen) > 20
        assert all(area.contains(Rect(x, y, 1, 1)) for _, x, y in seen)
        assert len(ends) == 2 and ends[0] == ends[1]
    finally:
        root.destroy()


@pytest.mark.desktop
def test_only_moves_made_elsewhere_count_as_the_users(platform):
    """Puts the mouse back where it was. The counter tells Groundjump's own moves from others."""
    from groundjump.platform.windows import keyboard

    x, y, count = platform.pointer()
    try:
        keyboard._move(x + 3, y)
        moved = platform.pointer()
        assert moved[2] != count
        win32.user32.SetCursorPos(x, y)  # stands in for a hand
        assert platform.pointer()[2] == moved[2]
    finally:
        win32.user32.SetCursorPos(x, y)


@pytest.mark.desktop
def test_a_real_click_gives_the_mouse_back(platform, demo, monkeypatch):
    """Looks at Groundjump's own moves, because the user may be moving the mouse during the test."""
    from groundjump.platform.windows import keyboard

    seen, moves = [], []
    look, move = keyboard.pointer, keyboard._move
    monkeypatch.setattr(keyboard, "pointer", lambda: seen.append(look()) or seen[-1])
    monkeypatch.setattr(keyboard, "_move", lambda x, y: moves.append((x, y)) or move(x, y))
    games, target = demo.state()["games"], named(platform, "New game").rect.center
    platform.click_at(*target, "left", GO)
    assert moves == [target, target, seen[0][:2]]
    assert demo.wait_for(lambda s: s["games"] == games + 1)

