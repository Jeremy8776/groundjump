"""Noticing changes through AT-SPI events, for `watch()` and `changed()`.

A thread of its own runs a GLib main loop that only receives signals, so the worker thread never waits for
it. Apps only send events that somebody registered for, so this registers a short list with the registry,
and takes it back at the end. An event counts when it comes from the app of the target window, or when any
window comes to the front.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from ..core.cancel import CancelToken
from .linux_bus import REGISTRY, Bus, Ref

EVENTS = (
    "object:state-changed", "object:children-changed", "object:property-change:accessible-name",
    "object:text-changed", "object:selection-changed", "window:activate", "window:create", "document:load-complete",
)  # fmt: skip
_REGISTRY = Ref(REGISTRY, "/org/a11y/atspi/registry")


class Watcher:
    def __init__(self, bus: Bus) -> None:
        self.bus = bus
        self.app = ""  # bus name of the target window's app. "": any app counts
        self.typing = ""  # bus name of the app that is being typed into
        self.inserted = 0  # characters it took in, told by its text-changed events
        self._seen = threading.Event()
        self._ready = threading.Event()
        self._loop: Any = None
        self._thread = threading.Thread(target=self._run, name="groundjump-atspi-events", daemon=True)

    def start(self) -> None:
        for event in EVENTS:
            try:
                self.bus.call(_REGISTRY, REGISTRY, "RegisterEvent", self.bus.variant("(sass)", (event, [], "")))
            except self.bus.GLib.Error:  # registries before 2.52 take the name alone
                self.bus.call(_REGISTRY, REGISTRY, "RegisterEvent", self.bus.variant("(s)", (event,)))
        self._thread.start()
        self._ready.wait(2)

    def _run(self) -> None:
        GLib = self.bus.GLib
        context = GLib.MainContext.new()
        context.push_thread_default()
        self._loop = GLib.MainLoop.new(context, False)
        subscriptions = [
            self.bus.connection.signal_subscribe(None, f"org.a11y.atspi.Event.{kind}", None, None, None, 0, self._event)
            for kind in ("Object", "Window", "Document")
        ]
        self._ready.set()
        try:
            self._loop.run()
        finally:
            for subscription in subscriptions:
                self.bus.connection.signal_unsubscribe(subscription)
            context.pop_thread_default()

    def _event(self, _connection: Any, sender: str, _path: str, interface: str, member: str, args: Any, *_: Any) -> None:
        if not self.app or sender == self.app or (interface.endswith("Window") and member == "Activate"):
            self._seen.set()
        if member == "TextChanged" and sender == self.typing and args.get_child_value(0).get_string().startswith("insert"):
            self.inserted += args.get_child_value(2).get_int32()  # how many characters the app has taken in

    def count_typing(self, app: str) -> int:
        """From now on, count the characters that `app` takes in. Returns the count so far."""
        self.typing = app
        return self.inserted

    def keep_pace(self, app_has: int, cancel: CancelToken, seconds: float) -> bool:
        """Wait until the count reaches `app_has`. False when it did not within `seconds`."""
        deadline = time.monotonic() + seconds
        while self.inserted < app_has:
            if time.monotonic() > deadline:
                return False
            cancel.sleep(0.002)
        return True

    def watch(self, app: str) -> None:
        self.app = app
        self._seen.clear()

    def changed(self, seconds: float, cancel: CancelToken) -> bool:
        """Raises Cancelled at once when stopped."""
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            cancel.check()
            if self._seen.wait(min(0.01, left)):
                return True
        cancel.check()
        return self._seen.is_set()

    def close(self) -> None:
        if self._loop is not None:
            self._loop.get_context().invoke_full(0, lambda: self._loop.quit() or False)
            self._thread.join(1)
        for event in EVENTS:
            try:
                self.bus.call(_REGISTRY, REGISTRY, "DeregisterEvent", self.bus.variant("(s)", (event,)))
            except self.bus.GLib.Error:
                break
