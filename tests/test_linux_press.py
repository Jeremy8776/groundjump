"""Presses on Linux, without Linux: the bus and the X server are made up. A press that may have landed is never
followed by a second one, and the mouse never presses a window that lies over the one in front."""

import threading
from types import SimpleNamespace

import pytest

from groundjump.core.elements import Element
from groundjump.platform.linux_bus import Ref
from groundjump.platform.linux_tree import Tree
from groundjump.platform.linux_x11 import X11


class Trouble(Exception):
    def __init__(self, message: str) -> None:
        self.message = message


class Bus:
    GLib = SimpleNamespace(Error=Trouble)

    def __init__(self, answer) -> None:
        self.answer = answer

    def variant(self, _signature, value):
        return value

    def call(self, *_):
        if isinstance(self.answer, Trouble):
            raise self.answer
        return self.answer


@pytest.mark.parametrize(
    ("answer", "pressed"),
    [
        ((True,), True),
        ((False,), False),
        (Trouble("Timeout was reached"), True),
        (Trouble("GDBus.Error:org.freedesktop.DBus.Error.NoReply: the app went away"), True),
        (Trouble("GDBus.Error:org.freedesktop.DBus.Error.UnknownMethod: no such action"), False),
        (Trouble("GDBus.Error:org.freedesktop.DBus.Error.UnknownObject: gone"), False),
    ],
)
def test_only_a_clear_refusal_allows_a_click_with_the_mouse(answer, pressed):
    send = Element(id=1, role="button", name="Send", actions=frozenset({"click"}), handle=Ref(":1.5", "/send"))
    assert Tree(Bus(answer)).press(send) is pressed


APP, OTHER, MANAGER = 0x400000, 0x600000, 0x200000  # one range of window numbers for each connection


class Screen(X11):
    """`stack`: the windows under the pointer, from the desktop's child down. `pids`: those that name a process."""

    def __init__(self, stack, pids) -> None:
        self.lock, self.pids = threading.RLock(), pids
        self.error = SimpleNamespace(XError=Trouble)
        self.display = SimpleNamespace(display=SimpleNamespace(info=SimpleNamespace(resource_id_mask=0x1FFFFF)))
        below: object = 0
        for wid in (*reversed(stack), 1):
            below = SimpleNamespace(id=wid, translate_coords=lambda *_, child=below: SimpleNamespace(child=child))
        self.root = below

    def pid(self, wid: int) -> int:
        return self.pids.get(wid, 0)


@pytest.mark.parametrize(
    ("stack", "reached"),
    [
        ([MANAGER + 7, APP + 3], True),  # in its frame
        ([APP + 9], True),  # its popup menu, which has no frame and names no process
        ([MANAGER + 7, OTHER + 5], True),  # another window of the same process
        ([MANAGER + 8, OTHER + 3], False),  # another app that stays on top
        ([MANAGER + 8], False),
        ([], False),
    ],
)
def test_a_click_has_to_reach_the_app_in_front(stack, reached):
    screen = Screen(stack, {APP + 3: 70, OTHER + 5: 70, OTHER + 3: 80})
    assert screen.reaches(10, 10, APP + 3) is reached
