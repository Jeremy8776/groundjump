"""The macOS backend against a fake of its frameworks (mac_fake.py). Runs on every system.

These check the backend's own logic and that it calls the frameworks in their documented shapes. They do not
show that macOS behaves as documented: test_macos_real.py and `python -m groundjump.platform.macos_check` do.
"""

from __future__ import annotations

import threading
import time

import pytest
from mac_fake import NULL, Desktop, Node, callback_for, node

from groundjump.core.cancel import Cancelled, CancelToken
from groundjump.core.elements import Rect, Window
from groundjump.platform.base import PlatformError
from groundjump.platform.macos import MacPlatform
from groundjump.platform.macos_ax import Frameworks
from groundjump.platform.macos_input import bursts, split_keys

PID, OTHER = 501, 777


def rig() -> tuple[Desktop, MacPlatform, dict[str, Node]]:
    """Notes, with two windows, in front of a second app. The first window has a scrolled list."""
    d = Desktop()
    send = node(PID, "AXButton", (110, 110, 80, 30), AXTitle="Send", AXEnabled=True)
    send.actions = ("AXPress", "AXShowMenu")
    subject = node(PID, "AXTextField", (110, 150, 300, 24), AXDescription="Subject", AXValue="Hi")
    subject.settable = frozenset({"AXValue"})
    group = node(PID, "AXGroup", (100, 100, 600, 400))
    label = node(PID, "AXStaticText", (110, 200, 100, 20), AXValue="Hello there", AXTitle=NULL)  # CFNull, not None
    shown = node(PID, "AXRow", (110, 320, 300, 40), AXTitle="Shown row")
    half = node(PID, "AXRow", (110, 380, 300, 40), AXTitle="Half row")  # the list ends at 400
    gone = node(PID, "AXRow", (110, 460, 300, 40), AXTitle="Scrolled away")
    for row in (shown, half, gone):
        row.actions = ("AXPress",)
    rows = node(PID, "AXList", (110, 300, 300, 600)).add(shown, half, gone)
    rows.attrs["AXVisibleChildren"] = [shown, half]
    scroll = node(PID, "AXScrollArea", (110, 300, 300, 100)).add(rows)
    group.add(send, subject, label, scroll)
    first = node(PID, "AXWindow", (100, 100, 600, 400), AXTitle="Shopping").add(group)
    second = node(PID, "AXWindow", (800, 100, 400, 300), AXTitle="Ideas")
    for window in (first, second):
        window.actions = ("AXRaise",)
        window.settable = frozenset({"AXPosition", "AXSize", "AXMinimized", "AXMain"})
    d.app(PID, "Notes", first, second)
    d.app(OTHER, "Mail", node(OTHER, "AXWindow", (0, 0, 500, 500), AXTitle="Inbox"))
    d.window_entry(41, PID, "Notes", (100, 100, 600, 400))
    d.window_entry(42, PID, "Notes", (800, 100, 400, 300))
    d.window_entry(50, OTHER, "Mail", (0, 0, 500, 500))
    d.front = d.stale_front = PID
    d.display(1, (0, 0, 1440, 900), (0, 0, 1440, 875), 2880)
    platform = MacPlatform(Frameworks(d.ax, d.quartz, d.appkit, d.cf, callback_for))
    platform.start()
    return d, platform, {"send": send, "subject": subject, "first": first, "second": second, "shown": shown,
                         "half": half, "group": group}  # fmt: skip


def test_snapshot_reads_the_front_window_with_its_window_server_id() -> None:
    d, platform, _ = rig()
    snap = platform.snapshot()
    assert snap.window == Window(41, "Shopping", "notes", PID, Rect(100, 100, 600, 400))
    assert [w.id for w in snap.windows] == [41, 42, 50]  # two windows of one app are told apart
    names = [(e.role, e.name) for e in snap.elements]
    assert names == [("button", "Send"), ("edit", "Subject"), ("text", "Hello there"),
                     ("listitem", "Shown row"), ("listitem", "Half row")]  # fmt: skip
    assert snap.by_id(2).actions == {"set"} and snap.by_id(2).value == "Hi"
    assert d.calls["timeout AXSystemWide"] == 1  # one timeout for every element, not only the app's


def test_partly_scrolled_elements_keep_only_their_visible_part() -> None:
    _, platform, _ = rig()
    half = next(e for e in platform.snapshot().elements if e.name == "Half row")
    assert half.rect == Rect(110, 380, 300, 20)


def test_tables_are_read_by_their_visible_rows_only() -> None:
    d, platform, parts = rig()
    rows = [node(PID, "AXRow", (110, 300 + 20 * n, 300, 20), AXTitle=f"Row {n}") for n in range(50)]
    for row in rows:
        row.actions = ("AXPress",)
    table = node(PID, "AXTable", (110, 300, 300, 1000)).add(*rows)
    table.attrs["AXVisibleRows"] = rows[:3]
    parts["group"].add(table)
    shown = [e.name for e in platform.snapshot().elements if e.name.startswith("Row")]
    assert shown == ["Row 0", "Row 1", "Row 2"]


def test_a_table_gives_its_column_titles_before_its_rows() -> None:
    _, platform, parts = rig()
    rows = [node(PID, "AXRow", (110, 320 + 20 * n, 300, 20), AXTitle=f"Row {n}") for n in range(3)]
    for row in rows:
        row.actions = ("AXPress",)
    title = node(PID, "AXButton", (110, 300, 150, 20), AXTitle="Date")
    header = node(PID, "AXGroup", (110, 300, 300, 20)).add(title)
    table = node(PID, "AXTable", (110, 300, 300, 80)).add(*rows)
    table.attrs.update(AXVisibleRows=rows, AXHeader=header)
    header.parent = table
    parts["group"].add(table)
    shown = [(e.name, e.actions) for e in platform.snapshot().elements if e.name == "Date" or e.name.startswith("Row")]
    assert shown[0] == ("Date", {"click"}) and [name for name, _ in shown[1:]] == ["Row 0", "Row 1", "Row 2"]


def test_an_open_menu_outside_its_window_is_still_read() -> None:
    _, platform, parts = rig()
    item = node(PID, "AXMenuItem", (120, 560, 150, 22), AXTitle="Copy")
    parts["group"].add(node(PID, "AXMenu", (110, 550, 170, 100)).add(item))
    copy = next(e for e in platform.snapshot().elements if e.name == "Copy")
    assert copy.rect == Rect(120, 560, 150, 22) and copy.actions == {"click"}


def test_round_trips_per_element_follow_the_role() -> None:
    d, platform, _ = rig()
    platform.snapshot()
    # window, group, button, field, text, scroll area, list, two visible rows: one read each
    assert d.calls["AXUIElementCopyMultipleAttributeValues"] == 1 + 9  # the target window's title too
    assert d.calls["AXUIElementCopyActionNames"] == 2  # only the rows; a group outside web content is not asked
    assert d.calls["AXUIElementIsAttributeSettable"] == 1  # only the text field


def test_the_front_app_comes_from_ax_not_a_stale_nsworkspace() -> None:
    d, platform, parts = rig()
    d.stale_front = OTHER  # what NSWorkspace says when no run loop turns
    platform.click(platform.snapshot().by_id(1), "left", CancelToken())
    assert parts["send"].pressed == 1 and parts["first"].pressed == 0  # no needless raise


def test_a_click_by_position_is_hit_tested_and_lands_on_the_visible_part() -> None:
    d, platform, parts = rig()
    half = next(e for e in platform.snapshot().elements if e.name == "Half row")
    parts["half"].actions = ()  # press fails, so the mouse is used
    d.on_top[(260, 390)] = parts["half"]
    platform.click(half, "left", CancelToken())
    clicks = [e for e in d.posted if e.kind in (1, 2)]
    assert [c.at for c in clicks] == [(260.0, 390.0)] * 2


def test_a_click_by_position_is_refused_when_something_else_lies_there() -> None:
    d, platform, parts = rig()
    half = next(e for e in platform.snapshot().elements if e.name == "Half row")
    parts["half"].actions = ()
    d.on_top[(260, 390)] = parts["shown"]  # the list scrolled meanwhile
    with pytest.raises(PlatformError, match="something else"):
        platform.click(half, "left", CancelToken())
    assert d.posted == []


def test_click_at_checks_the_element_seen_by_element_at() -> None:
    d, platform, parts = rig()
    platform.snapshot()
    d.on_top[(150, 125)] = parts["send"]
    assert platform.element_at(150, 125).name == "Send"
    platform.click_at(150, 125, "left", CancelToken())
    assert len(d.posted) == 3  # moved, down, up
    d.on_top[(150, 125)] = Node(OTHER, {"AXRole": "AXWindow"})  # another app's window came over it
    with pytest.raises(PlatformError):
        platform.click_at(150, 125, "left", CancelToken())
    assert len(d.posted) == 3


@pytest.mark.parametrize("there", [Node(OTHER, {"AXRole": "AXWindow"}), None])
@pytest.mark.parametrize("asked", [True, False])
def test_the_mouse_never_presses_where_our_app_is_not_on_top(there, asked) -> None:
    d, platform, _ = rig()
    platform.snapshot()
    d.on_top[(150, 125)] = there
    if asked:
        assert platform.element_at(150, 125) is None
    with pytest.raises(PlatformError, match="another app"):
        platform.click_at(150, 125, "left", CancelToken())
    with pytest.raises(PlatformError, match="another app"):
        platform.drag(150, 125, 200, 125, CancelToken())
    assert d.posted == []


def test_element_at_ignores_other_apps() -> None:
    d, platform, _ = rig()
    d.on_top[(10, 10)] = Node(OTHER, {"AXRole": "AXButton"})
    assert platform.element_at(10, 10) is None


def test_right_click_opens_the_context_menu_through_ax() -> None:
    d, platform, parts = rig()
    platform.click(platform.snapshot().by_id(1), "right", CancelToken())
    assert parts["send"].pressed == 1 and d.posted == []


def test_focus_window_raises_the_right_window_of_two() -> None:
    d, platform, parts = rig()
    windows = platform.snapshot().windows
    d.front = OTHER
    platform.focus_window(windows[1])
    assert parts["second"].pressed == 1 and parts["first"].pressed == 0 and d.front == PID


def test_screens_turn_appkit_rectangles_to_the_top_left() -> None:
    d, platform, _ = rig()
    d.display(2, (1440, -180, 1920, 1080), (1440, 0, 1920, 1080), 1920)  # taller, its top 180 above the main one
    main, side = platform.screens()
    assert main.main and main.rect == Rect(0, 0, 1440, 900) and main.work == Rect(0, 25, 1440, 875)
    assert main.scale == 2.0 and side.scale == 1.0
    assert side.work == Rect(1440, -180, 1920, 1080)


def test_arrange_sets_position_and_size_in_points() -> None:
    _, platform, parts = rig()
    platform.arrange_window(platform.snapshot().window, "left")
    first = parts["first"].attrs
    assert (first["AXPosition"].value.x, first["AXPosition"].value.y) == (0, 25)
    assert (first["AXSize"].value.width, first["AXSize"].value.height) == (720, 875)
    platform.arrange_window(platform.snapshot().window, "minimise")
    assert first["AXMinimized"] is True


def test_keys_digits_punctuation_and_function_keys() -> None:
    d, platform, _ = rig()
    platform.press("cmd+shift+5", 1, CancelToken())
    platform.press("f5", 1, CancelToken())
    platform.press("ctrl+-", 1, CancelToken())
    codes = [(e.code, e.flags) for e in d.posted if e.down]
    assert codes == [(23, (1 << 20) | (1 << 17)), (96, 0), (27, 1 << 18)]
    with pytest.raises(PlatformError):
        platform.press("hyper+x", 1, CancelToken())
    assert split_keys("Cmd + Z") == (["cmd"], "z")


def test_typed_text_never_splits_a_character() -> None:
    assert bursts("a" * 11 + "\U0001f600" + "b") == ["a" * 11, "\U0001f600b"]
    d, platform, _ = rig()
    platform.type_text("hello\nworld", CancelToken())
    texts = [e.text for e in d.posted if getattr(e, "text", None) and e.down]
    assert texts == ["hello", "world"] and all(e.flags == 0 for e in d.posted if getattr(e, "text", None))


def test_pointer_counts_our_own_moves() -> None:
    d, platform, parts = rig()
    d.on_top[(300, 300)] = parts["send"]
    x, y, before = platform.pointer()
    platform.click_at(300, 300, "left", CancelToken())
    assert platform.pointer() == (300, 300, before + 6)


def test_host_terminal_is_the_front_window_at_start() -> None:
    d = Desktop()
    d.window_entry(9, 321, "Terminal", (0, 0, 800, 600))
    platform = MacPlatform(Frameworks(d.ax, d.quartz, d.appkit, d.cf, callback_for))
    platform.use_terminal_as_host()
    assert platform.host_pid == 321


def test_watch_notices_a_change_and_stops_quickly() -> None:
    d, platform, _ = rig()
    platform.snapshot()
    platform.watch()
    assert platform.changed(0.05, CancelToken()) is False
    platform.watch()
    threading.Timer(0.02, d.notify).start()
    assert platform.changed(2, CancelToken()) is True
    platform.watch()  # forgets the change above
    token = CancelToken()
    threading.Timer(0.02, token.cancel).start()
    started = time.monotonic()
    with pytest.raises(Cancelled):
        platform.changed(5, token)
    assert time.monotonic() - started < 0.5
    platform.close()


def test_changed_is_none_when_no_observer_can_be_made() -> None:
    d, platform, _ = rig()
    d.ax.AXObserverCreate = lambda pid, callback, out: (-25204, None)
    platform.snapshot()
    platform.watch()
    assert platform.changed(1, CancelToken()) is None
    platform.close()


def test_a_failing_observer_does_not_end_the_watch_thread() -> None:
    d, platform, _ = rig()

    def refuse(pid, callback, out):
        raise TypeError("Callable argument is not a PyObjC closure")

    d.ax.AXObserverCreate = refuse
    platform.snapshot()
    platform.watch()
    started = time.monotonic()
    assert platform.changed(2, CancelToken()) is None and platform.changed(2, CancelToken()) is None
    assert platform.watcher._thread.is_alive() and time.monotonic() - started < 0.5
    platform.close()


def test_a_press_that_opens_a_dialog_is_not_made_twice() -> None:
    d, platform, parts = rig()
    parts["send"].opens_dialog = True
    d.on_top[(150, 125)] = parts["send"]  # a click by position would reach it
    platform.click(platform.snapshot().by_id(1), "left", CancelToken())
    assert parts["send"].pressed == 1 and d.posted == []
