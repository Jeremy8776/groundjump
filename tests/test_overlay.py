"""The overlay process. The tests marked `desktop` show it for a moment over a blank window of
their own, and only ever take a picture of that window."""

import ctypes
import io
import subprocess
import sys
import time
from ctypes import wintypes

import pytest

from groundjump.overlay import __main__ as overlay_process
from groundjump.overlay import client as overlay_client
from groundjump.overlay import native
from groundjump.overlay.__main__ import CommandBar, Overlay, place
from groundjump.overlay.character import Speech, speech
from groundjump.overlay.client import OverlayClient
from groundjump.overlay.speech import Page

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


def test_screens_left_of_the_main_one_are_not_read_as_right_aligned():
    """Tk takes "-1080" as "1080 from the right edge", which once put the overlay off screen."""
    assert place(5560, 1920, -1080, 0) == "5560x1920+-1080+0"
    assert place(1920, 2160, 0, -1080) == "1920x2160+0+-1080"


class _Process:
    """Stands in for the overlay process: no window, and only the answers a test gives."""

    pid = 0

    def __init__(self, *_, **__):
        self.stdin = io.StringIO()
        self.stdout = iter(())

    def poll(self):
        return None


def test_one_bad_picture_does_not_stop_the_overlay(monkeypatch, tmp_path):
    monkeypatch.setattr(overlay_process, "HOME", tmp_path)
    monkeypatch.setattr(overlay_process, "_problems", set())
    overlay, again = Overlay.__new__(Overlay), []
    overlay.root = type("Root", (), {"after": lambda self, ms, call: again.append(call)})()

    def frame():
        raise ValueError("what was on the screen")

    overlay._frame = frame
    overlay._tick()
    overlay._tick()
    text = (tmp_path / "overlay-problems.txt").read_text()
    assert len(again) == 2 and text.count("ValueError") == 1 and "screen" not in text


def test_the_users_words_make_room_as_soon_as_there_is_something_to_show():
    overlay = Overlay.__new__(Overlay)
    overlay.message, overlay.message_yours, overlay.state = "", False, "idle"
    hidden = []
    overlay.card = type("Card", (), {"text": "", "hide": lambda self: hidden.append(1), "show": lambda self, *_: None})()
    overlay.scale, overlay.note_boxes = 1, []
    for answer in (
        {"type": "status", "state": "acting", "text": "Press New Game"},
        {"type": "status", "state": "asking", "text": "Which Andrew?"},
        {"type": "card", "text": "Paris", "size": 2, "seconds": 5, "near": None},
    ):
        overlay.handle({"type": "heard", "text": "new game"})
        overlay.handle({"type": "status", "state": "thinking", "text": "new game", "yours": True})
        assert (overlay.message, overlay.message_yours, overlay.text_yours) == ("new game", True, True)
        overlay.handle(answer)
        assert not overlay.message and not overlay.message_yours
    assert len(hidden) == 3  # an older answer goes when a new order comes
    overlay.handle({"type": "say", "text": "Yes?"})
    overlay.handle({"type": "status", "state": "acting", "text": "Press New Game"})
    assert overlay.message == "Yes?" and not overlay.message_yours


@pytest.fixture
def overlay():
    """The part that decides what is said, without any window."""
    made = Overlay.__new__(Overlay)
    made.state, made.text, made.message, made.message_until = "idle", "", "", 0.0
    made.message_yours = made.text_yours = False
    made.listening, made.name, made.keys, made.labels, made.highlight = "", "", {}, [], None
    made.card = type("Card", (), {"text": "", "hide": lambda self: None})()
    return made


def _reads(overlay):
    mood, title, detail = overlay._words()
    yours = overlay.message_yours if overlay.message else overlay.text_yours
    shown = speech(mood, title, detail, message=bool(overlay.message), hint=False, card=None, yours=yours)
    return shown.title if shown else ""


def test_a_question_is_never_behind_an_older_message(overlay):
    overlay.handle({"type": "status", "state": "thinking", "text": "make a presentation", "yours": True})
    overlay.handle({"type": "say", "text": "I will make 8 parts."})
    assert _reads(overlay) == "I will make 8 parts."
    overlay.handle({"type": "status", "state": "asking", "text": "What is it about?"})
    assert _reads(overlay) == "What is it about?"
    overlay.handle({"type": "say", "text": "Yes?"})
    assert _reads(overlay) == "What is it about?"
    overlay.handle({"type": "hearing", "text": "about the ..."})  # the answer, while it is being said
    assert "about the" in _reads(overlay)


def test_a_long_error_stays_until_it_can_be_read_but_not_over_the_next_order(overlay):
    long = "I got stuck, so I stopped. " + "Something in the window changed. " * 6
    overlay.handle({"type": "status", "state": "error", "text": long})
    assert overlay.message_until - time.monotonic() > 15
    overlay.handle({"type": "status", "state": "thinking", "text": "scroll down", "yours": True})
    assert "scroll down" in _reads(overlay)
    overlay.handle({"type": "say", "text": "Done."})
    assert 5 < overlay.message_until - time.monotonic() <= 6.1


class _Entry:
    text = ""

    def get(self):
        return self.text

    def delete(self, first, last):
        self.text = ""


def test_the_command_box_keeps_a_half_typed_order_when_a_task_takes_the_front(overlay, monkeypatch):
    sent = []
    monkeypatch.setattr(overlay_process, "send", sent.append)
    bar = CommandBar.__new__(CommandBar)
    bar.overlay, bar.entry, bar.shown = overlay, _Entry(), True
    bar.window = type("Window", (), {"withdraw": lambda self: bar.lost()})()  # closing it takes the focus away as well
    overlay.keys = {"command_bar": "ctrl+alt+enter"}
    bar.entry.text = "no, the other"
    bar.lost()
    assert not bar.shown and bar.entry.text == "no, the other" and "Press ctrl+alt+enter" in overlay.message
    bar.shown, overlay.message = True, ""
    bar.toggle()  # closed with the key: kept as well, and there is nothing to explain
    assert bar.entry.text == "no, the other" and not overlay.message
    bar.shown = True
    bar._submit(None)
    assert sent == [{"type": "text", "text": "no, the other"}] and not bar.entry.text and not overlay.message


@windows_only
@pytest.mark.parametrize("size", range(7))
@pytest.mark.parametrize(("screen", "scale"), [((1366, 728), 1.0), ((1920, 1040), 1.5), ((3840, 2080), 1.5)])
def test_a_long_question_always_keeps_its_last_line_and_the_yes_or_no(size, screen, scale):
    question = "Run mail.send with " + ", ".join(f'field{n} = "{"word " * 20}"' for n in range(9)) + "?"
    page = Page(Speech(question, "Say yes, or ctrl+alt+y.  No: ctrl+alt+n", calm=True, size=size), screen, scale)
    assert page.size[1] <= screen[1]
    assert page._title.height + page._detail.height + 2 * page.pad[1] <= page.size[1]  # nothing is cut off
    last = page._title.crop((0, page._title.height - page._line, *page._title.size))
    assert last.getbbox()  # it ends in words, not in half a line


@windows_only
def test_words_that_do_not_fit_at_any_size_say_that_they_go_on():
    short = Page(Speech("Paris", step=2, calm=True), (1920, 1040), 1.0)
    assert short._detail is None
    for long in ("\n".join(f"{n}. item" for n in range(90)), "word " * 600):
        page = Page(Speech(long, step=2, calm=True), (1920, 1040), 1.0)
        assert page._detail is not None and page._title.height + page._detail.height + 2 * page.pad[1] <= page.size[1] <= 1040
    tiny = Page(Speech("\n".join("abcdefghi"), "Say yes.", calm=True, size=2), (300, 120), 1.0)
    assert tiny._detail.height > 1.5 * tiny._line and tiny._title.height % tiny._line == 0  # both lines, and whole lines above them


@windows_only
@pytest.mark.desktop
def test_the_blank_windows_of_tk_are_never_drawn_even_when_something_shows_them():
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    user32, cloaked = ctypes.windll.user32, wintypes.DWORD()
    try:
        native.cloak_helpers(root)
        helpers = set(native._helpers) & set(native.own_windows())
        assert len(helpers) == 2
        for hwnd in helpers:
            user32.ShowWindow(wintypes.HWND(hwnd), 4)  # without the focus
            ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), 4)
            assert user32.IsWindowVisible(wintypes.HWND(hwnd)) and cloaked.value
        native.left_out(True)
        assert not any(_left_out(hwnd) for hwnd in helpers)
    finally:
        native.left_out(False)
        root.destroy()


def test_quitting_does_not_wait_for_an_overlay_that_reads_nothing(client):
    while client._order({"type": "clear"}):
        pass
    ended = []
    client._process.kill = lambda: ended.append(1)
    client._process.wait = lambda seconds: None
    client.close()
    assert ended


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(overlay_client.subprocess, "Popen", _Process)
    monkeypatch.setattr(OverlayClient, "_write", lambda self: None)  # what is sent stays in the outbox
    return OverlayClient(lambda text: None)


def _sent(client):
    return [client._outbox.get_nowait() for _ in range(client._outbox.qsize())]


def test_a_picture_waits_for_the_overlay_to_step_out_and_puts_it_back_even_after_an_error(client):
    client._process.stdout = iter(['{"type": "left_out", "number": 1}\n'])
    client._read()
    started = time.monotonic()
    with pytest.raises(OSError), client.left_out():
        assert [(event["type"], event["on"]) for event in _sent(client)] == [("leave_out", True)]
        raise OSError("no picture")
    assert time.monotonic() - started < overlay_client.LEAVE_OUT_SECONDS
    assert [event["on"] for event in _sent(client)] == [False]


def test_a_silent_overlay_holds_up_a_picture_only_briefly_and_an_old_answer_does_not_count(client):
    for _ in range(2):
        started = time.monotonic()
        with client.left_out():
            waited = time.monotonic() - started
        assert overlay_client.LEAVE_OUT_SECONDS * 0.9 <= waited < 0.5
        client._process.stdout = iter(['{"type": "left_out", "number": 1}\n'])  # late, for the first picture
        client._read()


def test_a_full_queue_or_a_dead_overlay_does_not_hold_up_a_picture(client):
    client._process.poll = lambda: 1
    started = time.monotonic()
    with client.left_out():
        pass
    while client._order({"type": "clear"}):
        pass
    client._process.poll = lambda: None
    with client.left_out():
        pass
    assert time.monotonic() - started < overlay_client.LEAVE_OUT_SECONDS


def _rect(hwnd):
    rect = wintypes.RECT()
    ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def _left_out(hwnd):
    affinity = wintypes.DWORD()
    assert ctypes.windll.user32.GetWindowDisplayAffinity(wintypes.HWND(hwnd), ctypes.byref(affinity))
    return affinity.value == 0x11


def _named(hwnd):
    name, kind = ctypes.create_unicode_buffer(100), ctypes.create_unicode_buffer(100)
    ctypes.windll.user32.GetWindowTextW(wintypes.HWND(hwnd), name, 100)
    ctypes.windll.user32.GetClassNameW(wintypes.HWND(hwnd), kind, 100)
    return kind.value, name.value, _rect(hwnd)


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
    from groundjump.platform.windows.win32 import make_dpi_aware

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
        assert not any(_left_out(hwnd) for hwnd in _windows_of(client.pids))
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

    from groundjump.platform.windows.win32 import make_dpi_aware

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


def _with_a_pretend_cursor(monkeypatch, x, y):
    """Start the real overlay process with its bubble beside this place, not beside the user's mouse."""
    code = (
        "from groundjump.overlay import __main__ as m, native\n"
        f"native.cursor = lambda: native.Cursor({x}, {y}, True, False)\n"
        "m.main()"
    )
    start = subprocess.Popen
    monkeypatch.setattr(overlay_client.subprocess, "Popen", lambda _, **more: start([sys.executable, "-c", code], **more))


def _film(overlay, seconds, until=lambda: False):
    """Let the overlay run, as its own loop would."""
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        overlay.root.update()
        time.sleep(0.005)


@windows_only
@pytest.mark.desktop
def test_it_covers_the_new_desktop_when_a_screen_is_plugged_in_or_removed(monkeypatch):
    """The desktop is pretended to be smaller first."""
    from groundjump.platform.windows.win32 import make_dpi_aware

    make_dpi_aware()
    monkeypatch.setattr(Overlay, "_read", lambda self: None)
    real = Overlay._desktop
    monkeypatch.setattr(Overlay, "_desktop", lambda self: (0, 0, 800, 600))
    before = native.front()
    overlay = Overlay()
    try:
        overlay.root.update()
        native.give_back(before)
        overlay.handle({"type": "label", "rect": [10, 10, 50, 20], "text": "Here", "seconds": 60})
        _film(overlay, 0.3)
        assert overlay.window.winfo_width() == 800 and overlay.labels
        monkeypatch.setattr(Overlay, "_desktop", real)
        _film(overlay, 1.5)
        assert (overlay.left, overlay.top, overlay.window.winfo_width(), overlay.window.winfo_height()) == real(overlay)
        assert overlay.window.winfo_rootx() == overlay.left and not overlay.labels
    finally:
        overlay.root.destroy()


@windows_only
@pytest.mark.desktop
def test_the_bubble_is_beside_the_cursor_on_every_screen_and_never_in_the_way(monkeypatch):
    """With a pretend cursor, because the real one is the user's."""
    from groundjump.overlay.layout import inside, overlap
    from groundjump.platform.windows.layout import screens
    from groundjump.platform.windows.win32 import foreground, make_dpi_aware, pid_of

    make_dpi_aware()
    user32, me = ctypes.windll.user32, {ctypes.windll.kernel32.GetCurrentProcessId()}
    user32.WindowFromPoint.restype = wintypes.HWND
    cursor = [0, 0]
    monkeypatch.setattr(native, "cursor", lambda: native.Cursor(*cursor, True, False))
    monkeypatch.setattr(Overlay, "_read", lambda self: None)
    before = native.front()
    others = set(_windows_of(me))  # still open from an earlier test in this run
    overlay = Overlay()
    try:
        overlay.root.update()
        native.give_back(before)
        bubble = overlay.bubble
        for monitor in screens():
            area = monitor.work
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
                ours = [hwnd for hwnd in _windows_of(me) if hwnd not in others]
                assert len(ours) == 4, [_named(hwnd) for hwnd in ours]  # highlights, words, droplet, pointer
                for left, top, width, height in (words, body):
                    point = wintypes.POINT(left + width // 2, top + height // 2)
                    assert user32.WindowFromPoint(point) not in ours
                assert not any(_left_out(hwnd) for hwnd in ours)
                assert pid_of(foreground()) not in me  # the user may switch windows meanwhile
        overlay.handle({"type": "hide"})
        overlay.handle({"type": "clear"})
        _film(overlay, 2.5, lambda: len(_windows_of(me)) == 2)
        assert len([hwnd for hwnd in _windows_of(me) if hwnd not in others]) == 2  # the droplet stays, the rest is gone
    finally:
        overlay.root.destroy()


@windows_only
@pytest.mark.desktop
def test_screenshots_show_the_drawings_but_the_pictures_for_the_model_do_not(monkeypatch):
    """With the real overlay process over a window of this test, and the same code that the engine uses."""
    import tkinter as tk

    import mss
    from PIL import Image, ImageChops

    from groundjump.core.elements import Rect
    from groundjump.platform.windows import win32
    from groundjump.platform.windows.backend import WindowsPlatform

    win32.make_dpi_aware()
    before = native.front()
    root = tk.Tk()
    root.withdraw()
    back = tk.Toplevel(root, bg="#dfe3ea")
    back.overrideredirect(True)
    back.attributes("-topmost", True)
    back.geometry(place(600, 300, 200, 200))
    root.update()
    native.give_back(before)
    platform = WindowsPlatform()
    monkeypatch.setattr(platform, "_bring_to_front", lambda: int(back.wm_frame(), 16))
    area = Rect(200, 200, 600, 300)

    def screenshot():
        with mss.MSS() as screen:
            raw = screen.grab({"left": area.x, "top": area.y, "width": area.w, "height": area.h})
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    def drawn(image):
        return ImageChops.difference(image, Image.new("RGB", image.size, "#dfe3ea")).getbbox()

    _with_a_pretend_cursor(monkeypatch, 600, 300)
    client = OverlayClient(lambda text: None)
    try:
        assert client.wait_ready(20)
        platform.without_overlay = client.left_out
        client({"type": "label", "rect": [300, 250, 120, 30], "text": "Here", "seconds": 60})
        client({"type": "pointer", "at": [500, 420], "act": "left"})
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            root.update()
            time.sleep(0.01)
        times = []
        for _ in range(20):
            seen = screenshot()
            assert drawn(seen.crop((90, 40, 230, 90))) and drawn(seen.crop((290, 210, 340, 260)))  # note, pointer
            assert drawn(seen.crop((340, 40, 460, 160)))  # the bubble
            started = time.monotonic()
            shot = platform.capture()
            times.append(time.monotonic() - started)
            assert shot.rect == area and not drawn(shot.image)
            time.sleep(0.05)
        assert sorted(times)[10] < 0.1  # with the picture itself
    finally:
        client.close()
        root.destroy()


@windows_only
@pytest.mark.desktop
def test_the_drawings_return_to_screenshots_when_the_engine_never_says_so(monkeypatch):
    monkeypatch.setattr(Overlay, "_read", lambda self: None)
    monkeypatch.setattr(overlay_process, "LEFT_OUT_SECONDS", 0.1)
    said = []
    monkeypatch.setattr(overlay_process, "send", said.append)
    before = native.front()
    overlay = Overlay()
    try:
        overlay.root.update()
        native.give_back(before)
        hwnd = overlay.bubble._body.hwnd.value
        overlay._leave_out(True, 7)
        assert said == [{"type": "left_out", "number": 7}] and _left_out(hwnd)
        _film(overlay, 2, lambda: not _left_out(hwnd))
        assert not _left_out(hwnd)
    finally:
        overlay.root.destroy()


@windows_only
def test_letters_of_every_language_and_the_shape_are_drawn():
    from groundjump.overlay.character import Look, Speech
    from groundjump.overlay.droplet import HALF, picture
    from groundjump.overlay.speech import Page

    page = Page(Speech("It is 30 degrees. \u6771\u4eac", step=2), (1920, 1040), 1)
    image = page.picture(page.size)
    assert image.getpixel((0, 0))[3] == 0 and image.getpixel((image.width // 2, 4))[3] > 200
    assert page.written(0.5)[0].getbbox()[2] < page.written(1)[0].getbbox()[2]
    page.picture((5, 3))  # while it grows
    heard = Page(Speech("It is 30 degrees.", yours=True), (1920, 1040), 1)
    answer = Page(Speech("It is 30 degrees."), (1920, 1040), 1)
    middle = [one.picture(one.size).getpixel((int(one.size[0]) // 2, 4))[3] for one in (heard, answer)]
    assert middle[0] < middle[1]  # fainter than what Groundjump says
    sizes = [Page(Speech("It is 30 degrees.", step=step), (1920, 1040), 1).size for step in range(7)]
    assert sizes == sorted(sizes)
    long = Page(Speech("word " * 400, step=6), (1080, 1860), 1)
    assert long.size[0] <= 1080 and long.size[1] <= 1860
    drop = picture(Look(stretch=1.0, shift=(0.3, -0.9)), HALF, 1)
    assert drop.getchannel("A").crop((0, 0, HALF * 2, 1)).getextrema()[1] < 20  # nothing is cut off
