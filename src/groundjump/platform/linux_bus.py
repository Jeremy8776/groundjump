"""The accessibility bus on Linux: plain D-Bus calls to AT-SPI, through Gio from PyGObject.

Speed comes from pipelining: `many` sends every request at once and then waits for all the replies, so
reading 40 elements costs one round trip instead of 200. libatspi is not used, because it makes one blocking
round trip per attribute and is not safe to share with the event thread.

An accessible is a `Ref`: the bus name of its app and its object path. Numbers for roles and states are the
AT-SPI ones, which are a stable part of the protocol.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, NamedTuple

from .base import PlatformError

ACCESSIBLE, COMPONENT, ACTION = "org.a11y.atspi.Accessible", "org.a11y.atspi.Component", "org.a11y.atspi.Action"
TEXT, EDITABLE, COLLECTION = "org.a11y.atspi.Text", "org.a11y.atspi.EditableText", "org.a11y.atspi.Collection"
REGISTRY, ROOT = "org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root"
PROPERTIES = "org.freedesktop.DBus.Properties"
SCREEN = 0  # coordinates on the whole desktop

# role number -> Groundjump role
ROLES = {
    43: "button", 62: "button", 7: "checkbox", 44: "radiobutton", 79: "edit", 40: "edit", 61: "edit",
    94: "document", 11: "combobox", 88: "link", 35: "menuitem", 33: "menuitem", 8: "menuitem", 45: "menuitem",
    32: "listitem", 91: "treeitem", 37: "tab", 56: "dataitem", 29: "text", 116: "text", 83: "text", 73: "text",
    27: "image", 26: "image", 51: "slider", 52: "spinner", 49: "scrollarea",
}  # fmt: skip
PASSWORD_ROLE = 40
WINDOW_ROLES = frozenset({23, 16, 69})  # frame, dialog, window

ACTIVE, CHECKED, DEFUNCT, EDITABLE_STATE, EXPANDABLE, EXPANDED = 1, 4, 6, 7, 9, 10
FOCUSED, ICONIFIED, SELECTED, SENSITIVE, SHOWING, CHECKABLE = 12, 15, 23, 24, 25, 41


# D-Bus answers that mean the app never took the call. Anything else, such as no answer in time, is unclear.
_REFUSALS = frozenset({"UnknownMethod", "UnknownObject", "UnknownInterface", "NotSupported", "InvalidArgs",
                       "AccessDenied", "ServiceUnknown", "NameHasNoOwner"})  # fmt: skip
_ERROR = "GDBus.Error:org.freedesktop.DBus.Error."


def refused(message: str) -> bool:
    """True only when the text of a GLib.Error says that the app clearly did not do what it was asked."""
    return message.startswith(_ERROR) and message.removeprefix(_ERROR).split(":")[0] in _REFUSALS


class Ref(NamedTuple):
    bus: str
    path: str


def has(states: Sequence[int], state: int) -> bool:
    """`states` is the two 32-bit words that GetState returns."""
    return bool(states[state // 32] & (1 << (state % 32))) if len(states) > state // 32 else False


def bits(numbers: Sequence[int], words: int) -> list[int]:
    """A bit set as D-Bus int32 words, for Collection rules."""
    out = [0] * words
    for number in numbers:
        out[number // 32] |= 1 << (number % 32)
    return [word - (1 << 32) if word >= 1 << 31 else word for word in out]


class Bus:
    """One connection to the accessibility bus. Safe to use from several threads."""

    TIMEOUT_MS = 2000

    def __init__(self) -> None:
        try:
            import gi

            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
        except (ImportError, ValueError) as exc:
            raise PlatformError("install python3-gi, and use a virtual environment that sees system packages") from exc
        self.Gio, self.GLib = Gio, GLib
        try:
            session = Gio.bus_get_sync(Gio.BusType.SESSION)
            address = session.call_sync(
                "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None, None, 0, 3000
            ).unpack()[0]
            flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
            self.connection = Gio.DBusConnection.new_for_address_sync(address, flags)
        except GLib.Error as exc:
            raise PlatformError(f"the accessibility bus is not running (install at-spi2-core): {exc.message}") from exc
        self.context = GLib.MainContext.new()  # replies to `many` arrive here, on the calling thread
        self._pids: dict[str, int] = {}

    def variant(self, signature: str, value: Any) -> Any:
        return self.GLib.Variant(signature, value)

    def call(self, ref: Ref, interface: str, method: str, args: Any = None, timeout_ms: int = TIMEOUT_MS) -> Any:
        """One call and its reply, unpacked. Raises GLib.Error."""
        reply = self.connection.call_sync(ref.bus, ref.path, interface, method, args, None, 0, timeout_ms, None)
        return reply.unpack() if reply is not None else ()

    def many(self, requests: Sequence[tuple[Ref, str, str, Any]]) -> list[Any]:
        """All replies, in order. A failed request gives its GLib.Error in its place instead of raising."""
        if not requests:
            return []
        results: list[Any] = [None] * len(requests)
        left = len(requests)

        def done(connection: Any, result: Any, index: int) -> None:
            nonlocal left
            try:
                results[index] = connection.call_finish(result).unpack()
            except self.GLib.Error as exc:
                results[index] = exc
            left -= 1

        self.context.push_thread_default()
        try:
            for index, (ref, interface, method, args) in enumerate(requests):
                self.connection.call(ref.bus, ref.path, interface, method, args, None, 0, self.TIMEOUT_MS, None, done, index)
            while left:
                self.context.iteration(True)
        finally:
            self.context.pop_thread_default()
        return results

    # ----------------------------------------------------------------- apps

    def apps(self) -> list[Ref]:
        return [Ref(*child) for child in self.call(Ref(REGISTRY, ROOT), ACCESSIBLE, "GetChildren")[0]]

    def pids(self, apps: Sequence[Ref]) -> dict[str, int]:
        """Bus name -> process id. Cached, because a bus name is never reused."""
        missing = [app for app in apps if app.bus not in self._pids]
        asked = [(Ref("org.freedesktop.DBus", "/org/freedesktop/DBus"), "org.freedesktop.DBus",
                  "GetConnectionUnixProcessID", self.variant("(s)", (app.bus,))) for app in missing]  # fmt: skip
        for app, reply in zip(missing, self.many(asked), strict=True):
            self._pids[app.bus] = reply[0] if isinstance(reply, tuple) else 0
        return {app.bus: self._pids[app.bus] for app in apps}

    def children(self, ref: Ref) -> list[Ref]:
        return [Ref(*child) for child in self.call(ref, ACCESSIBLE, "GetChildren")[0]]

    def matches(self, root: Ref, roles: Sequence[int], states: Sequence[int] = (SHOWING,), count: int = 0) -> list[Ref]:
        """Every descendant of `root` with one of `roles` and all of `states`, in tree order, in one call."""
        rule = (bits(states, 2), 1, {}, 1, bits(roles, 4), 2 if roles else 1, [], 1, False)
        args = self.variant("((aiia{ss}iaiiasib)uib)", (rule, 1, count, True))
        return [Ref(*found) for found in self.call(root, COLLECTION, "GetMatches", args)[0]]

    def close(self) -> None:
        self.connection.close_sync(None)
