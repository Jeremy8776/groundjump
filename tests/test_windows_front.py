"""Which window comes to the front: switching, starting apps, and the target while the terminal is in front.
A made-up desktop only: no real window is touched."""

import sys
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from groundjump.core.elements import Rect, Window
from groundjump.platform.base import PlatformError
from groundjump.platform.windows import focus, launch, win32
from groundjump.platform.windows.backend import WindowsPlatform
from groundjump.platform.windows.watch import ChangeWatch

OURS = 99


class Desktop:
    """Windows front to back, as handle -> [title, app]. `later` are changes at a time in seconds."""

    def __init__(self, monkeypatch, windows, front):
        self.windows, self.front, self.now, self.later = windows, front, 0.0, []
        self.hung, self.iconic, self.disabled, self.topmost, self.elevated = set(), set(), {}, set(), set()
        self.refuses, self.delay, self.calls = False, 0.0, []
        self.pids = {}  # of windows that share a process
        clock = SimpleNamespace(monotonic=lambda: self.now, sleep=self.sleep)
        monkeypatch.setattr(launch, "time", clock)
        monkeypatch.setattr(focus, "time", clock)
        monkeypatch.setattr(focus, "user32", self)
        monkeypatch.setattr(focus, "kernel32", SimpleNamespace(GetCurrentThreadId=lambda: 1))
        for module in (win32, focus):
            monkeypatch.setattr(module, "foreground", lambda: self.front)
            monkeypatch.setattr(module, "root", lambda hwnd: hwnd)
            monkeypatch.setattr(module, "pid_of", lambda hwnd: self.pids.get(hwnd, hwnd * 10))
            monkeypatch.setattr(module, "is_elevated", lambda pid=None: pid in self.elevated)
        monkeypatch.setattr(focus, "answers", lambda hwnd: hwnd not in self.hung)
        monkeypatch.setattr(win32, "top_level", lambda: [*sorted(self.windows, key=lambda h: h not in self.topmost)])
        monkeypatch.setattr(win32, "title_of", lambda hwnd: self.windows[hwnd][0])
        monkeypatch.setattr(win32, "default_browser", lambda: "comet")
        monkeypatch.setattr(win32, "is_topmost", lambda hwnd: hwnd in self.topmost)
        monkeypatch.setattr(win32, "is_app_window", lambda h, minimised=False: h in self.windows and (minimised or h not in self.iconic))
        monkeypatch.setattr(win32, "describe", lambda h: Window(h, *self.windows[h], h * 10, Rect(0, 0, 9, 9)))

    def sleep(self, seconds):
        self.now += seconds
        for at, change in [entry for entry in self.later if entry[0] <= self.now]:
            self.later.remove((at, change))
            change()

    def at(self, seconds, change):
        self.later.append((self.now + seconds, change))

    # user32
    def IsHungAppWindow(self, hwnd):
        return hwnd in self.hung

    def IsIconic(self, hwnd):
        return hwnd in self.iconic

    def IsWindowEnabled(self, hwnd):
        return hwnd not in self.disabled

    def IsWindowVisible(self, hwnd):
        return True

    def GetLastActivePopup(self, hwnd):
        return self.disabled.get(hwnd, hwnd)

    def GetWindowThreadProcessId(self, hwnd, _):
        return hwnd

    def ShowWindowAsync(self, hwnd, how):
        self.at(0.05, lambda: self.iconic.discard(hwnd))

    def AttachThreadInput(self, ours, theirs, on):
        self.calls.append(("attach", theirs, on))
        return True

    def SetWindowPos(self, hwnd, _after, _x, _y, _w, _h, flags):
        assert flags & 0x4000, "this waits for the other app"

    def SetForegroundWindow(self, hwnd):
        self.calls.append(("front", hwnd))
        if not self.refuses:
            self.front = 0 if self.delay else hwnd
            self.at(self.delay, lambda: setattr(self, "front", hwnd))


WORD, MAIL = {5: ["Report - Word", "winword"]}, {6: ["Inbox - Mail", "olk"]}


# ------------------------------------------------------------------- switching


def test_a_window_that_comes_a_moment_later_is_no_failure(monkeypatch):
    desk = Desktop(monkeypatch, {**WORD, **MAIL}, 5)
    desk.delay = 0.2
    focus.switch(6)
    assert desk.front == 6 and desk.now < 0.3


def test_a_minimised_window_is_shown_before_it_is_brought_forward(monkeypatch):
    desk = Desktop(monkeypatch, {**WORD, **MAIL}, 5)
    desk.iconic = {6}
    focus.switch(6)
    assert desk.front == 6 and not desk.iconic


def test_a_window_that_was_just_minimised_is_shown_again_though_windows_still_calls_it_the_front(monkeypatch):
    desk = Desktop(monkeypatch, {**WORD, **MAIL}, 5)
    desk.iconic = {5}
    focus.switch(5)
    assert desk.front == 5 and not desk.iconic


def test_a_hung_app_is_told_at_once_and_one_in_front_is_not_waited_for(monkeypatch):
    desk = Desktop(monkeypatch, {**WORD, **MAIL}, 5)
    desk.hung = {6}
    with pytest.raises(PlatformError, match="not responding"):
        focus.switch(6)
    assert desk.calls == [] and desk.now == 0
    desk.hung = {5}  # the one we leave
    focus.switch(6)
    assert desk.calls == [("front", 6)]  # its input queue was not joined


def test_the_dialog_over_a_window_is_what_comes_forward(monkeypatch):
    desk = Desktop(monkeypatch, {**WORD, **MAIL, 7: ["Save changes?", "olk"]}, 5)
    desk.disabled = {6: 7}
    focus.switch(6)
    assert desk.front == 7
    focus.switch(6)  # there already
    assert [call for call in desk.calls if call[0] == "front"] == [("front", 7)]


def test_a_refusal_says_why_and_what_to_do(monkeypatch):
    desk = Desktop(monkeypatch, {**WORD, **MAIL}, 5)
    desk.refuses = True
    with pytest.raises(PlatformError, match="Click it once"):
        focus.switch(6)
    desk.elevated = {60}
    with pytest.raises(PlatformError, match="administrator"):
        focus.switch(6)


def test_switching_to_a_window_goes_through_the_same_wait(monkeypatch):
    desk = Desktop(monkeypatch, {**WORD, **MAIL}, 5)
    desk.delay = 0.1
    monkeypatch.setattr(win32, "user32", SimpleNamespace(IsWindow=lambda hwnd: hwnd in desk.windows))
    platform = WindowsPlatform()
    platform.focus_window(Window(6, "Inbox"))
    assert desk.front == 6
    with pytest.raises(PlatformError, match="gone"):
        platform.focus_window(Window(8, "Closed"))


# -------------------------------------------------------------------- starting


def start(desk, name, app_id="", then=lambda: None):
    launch.launch(then, name, launch.windows_of(name, app_id), lambda hwnd: hwnd == OURS)


DISCORD = {8: ["#general - Discord", "discord"]}


def rename(desk, hwnd, title):
    desk.windows[hwnd] = [title, desk.windows[hwnd][1]]


def test_another_app_that_changes_its_title_is_not_the_one_being_opened(monkeypatch):
    desk = Desktop(monkeypatch, {**MAIL, **DISCORD}, 6)
    desk.at(0.2, lambda: rename(desk, 8, "(1) #general - Discord"))
    desk.at(0.3, lambda: rename(desk, 6, "Inbox (1) - Mail"))  # the one in front
    desk.at(3.0, lambda: (desk.windows.update(WORD), setattr(desk, "front", 5)))
    start(desk, "Word")
    assert desk.front == 5 and 3 <= desk.now < 3.2 and desk.calls == []


@pytest.mark.parametrize("front", [4, 6], ids=["in front", "behind"])
def test_an_app_that_is_open_already_and_does_not_stir_is_found(monkeypatch, front):
    desk = Desktop(monkeypatch, {4: ["Artist - Song", "spotify"], **MAIL}, front)
    start(desk, "Spotify")
    assert desk.front == 4 and desk.now < launch.GRACE + 0.1


def test_the_window_of_the_app_comes_forward_by_its_title_and_a_new_one_opens_behind(monkeypatch):
    desk = Desktop(monkeypatch, {**MAIL, 9: ["Start - Google Chrome", "chrome"]}, 6)
    desk.at(0.2, lambda: rename(desk, 9, "New Tab - Google Chrome"))
    start(desk, "Google Chrome")
    assert desk.front == 9 and desk.now < 0.4
    desk = Desktop(monkeypatch, dict(MAIL), 6)
    desk.at(0.2, lambda: desk.windows.update({12: ["Untitled", "tool"]}))  # nothing says which app this is
    start(desk, "Some Tool Deluxe")
    assert desk.front == 12


def test_an_old_window_only_counts_when_the_start_put_it_in_front(monkeypatch):
    desk = Desktop(monkeypatch, {**MAIL, **DISCORD}, OURS)  # the command box closes: the app before it is back
    desk.at(0.1, lambda: setattr(desk, "front", 6))
    with pytest.raises(PlatformError, match="did not open a window"):
        start(desk, "Word")
    desk = Desktop(monkeypatch, {**MAIL, 13: ["A name of its own", "odd"]}, 6)
    desk.at(0.1, lambda: setattr(desk, "front", 13))
    start(desk, "Word")
    assert desk.front == 13


@pytest.mark.parametrize("front", [OURS, 7], ids=["terminal in front", "browser in front"])
def test_a_page_opens_in_the_browser_of_this_computer_whatever_it_is_called(monkeypatch, front):
    desk = Desktop(monkeypatch, {7: ["BBC - Comet", "comet"], OURS: ["pwsh", "wt"], **MAIL}, front)
    desk.at(0.3, lambda: (rename(desk, 7, "YouTube - Comet"), setattr(desk, "front", 7)))
    launch.launch(lambda: None, "the browser", launch.browsers(), lambda hwnd: hwnd == OURS)
    assert desk.front == 7 and desk.now < 0.5


def test_an_app_with_another_name_that_comes_to_the_front_of_our_terminal_is_taken(monkeypatch):
    desk = Desktop(monkeypatch, {13: ["Sol1", "devenv"], OURS: ["pwsh", "wt"], **MAIL}, OURS)
    desk.at(0.3, lambda: setattr(desk, "front", 13))
    start(desk, "Odd app", "Some.Aumid")
    assert desk.front == 13 and desk.now < launch.GRACE + 0.1


def test_windows_tells_its_browser():
    name = launch.win32.default_browser()
    assert name == name.casefold() and not name.endswith(".exe")


def test_an_app_that_windows_keeps_behind_is_said_to_be_open(monkeypatch):
    desk = Desktop(monkeypatch, {**MAIL, **WORD}, 6)
    desk.refuses = True
    with pytest.raises(PlatformError, match="Word is open, but"):
        start(desk, "Word")


def test_which_windows_are_of_an_app():
    def one(name, title, app, app_id=""):
        return launch.windows_of(name, app_id)(Window(1, title, app))

    assert one("Word", "Report - Word", "winword") and one("Google Chrome", "BBC - Google Chrome", "chrome")
    assert one("Microsoft Edge", "BBC - Personal - Microsoft\u200b Edge", "msedge") and one("Calculator", "Calculator", "applicationframehost")
    assert one("Outlook (new)", "Inbox - Outlook", "olk") and one("Fray", "A picture", "fray", r"{6D809377}\Fray\fray.exe")
    assert not one("Word", "Word of the day - Google Chrome", "chrome") and not one("Spotify", "Spotify | Artist - Google Chrome", "chrome")
    assert not one("Word", "", "")


# ------------------------------------------------------------------ the target


def test_the_last_app_used_is_the_target_behind_the_terminal_not_a_video_on_top(monkeypatch):
    desk = Desktop(monkeypatch, {**WORD, **MAIL, 20: ["Picture in picture", "chrome"], OURS: ["PowerShell", "wt"]}, OURS)
    desk.topmost = {20}
    platform = WindowsPlatform()
    platform.host = OURS
    assert platform.current_window().id == 5  # without a memory: the first that is not kept on top
    platform.watcher = SimpleNamespace(fronts=(20, 6))
    assert platform.current_window().id == 20  # it really was the last one used
    platform.watcher.fronts = (6, 20)  # the order says that Word was used after it, so an event was missed
    assert platform.current_window().id == 5
    del desk.windows[5], desk.windows[6]
    assert platform.current_window().id == 20  # nothing else is open


def test_another_window_of_our_terminal_is_a_target_like_any_other(monkeypatch):
    from groundjump.platform.windows import watch

    desk = Desktop(monkeypatch, {101: ["build log", "windowsterminal"], **WORD, 20: ["Video", "chrome"], OURS: ["gj", "windowsterminal"]}, OURS)
    desk.pids, desk.topmost = {OURS: 77, 101: 77}, {20}
    monkeypatch.setattr(watch, "_pid_of", win32.pid_of)
    platform = WindowsPlatform()
    platform.host = OURS
    platform.watcher = made = ChangeWatch(lambda pid: pid == 77, platform._is_ours, uia=False)
    try:
        for used in (20, 5, 101, OURS):
            made._on_event(0, 0x0003, used, 0, 0, 0, 0)
        assert made.fronts[0] == 101 and platform.current_window().title == "build log"
        for used in (20, OURS):  # the video itself was used last
            made._on_event(0, 0x0003, used, 0, 0, 0, 0)
        assert platform.current_window().title == "Video"
        made._on_event(0, 0x0003, 30, 0, 0, 0, 0)  # the Start menu, or a window that has no title yet
        assert platform.current_window().title == "Video"
        desk.windows = {30: ["Notes", "notepad"], **desk.windows}  # now it has one
        assert platform.current_window().title == "Notes"
    finally:
        made.close()


def test_a_window_that_closed_before_its_event_came_is_no_change(monkeypatch):
    from groundjump.platform.windows import watch

    monkeypatch.setattr(watch, "_pid_of", lambda hwnd: 0)
    made = ChangeWatch(lambda pid: False, uia=False)
    made.follow(0, pinned=True)
    try:
        before = made.count
        for event, hwnd in ((0x0003, 5), (0x0003, 0), (0x8003, 5)):
            made._on_event(0, event, hwnd, 0, 0, 0, made._since)
        assert made.count == before
    finally:
        made.close()
