"""A press on Linux that may have landed is never followed by a second one. Needs no Linux: the bus is made up."""

from types import SimpleNamespace

import pytest

from groundjump.core.elements import Element
from groundjump.platform.linux_bus import Ref
from groundjump.platform.linux_tree import Tree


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
