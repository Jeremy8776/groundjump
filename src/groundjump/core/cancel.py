"""Cancellation that works across threads. The stop key sets it without waiting for anything."""

from __future__ import annotations

import threading


class Cancelled(Exception):
    """Raised inside platform code when the user stopped or redirected the action."""


class CancelToken:
    def __init__(self, parent: CancelToken | None = None) -> None:
        self._event = threading.Event()
        self._parent = parent

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set() or (self._parent is not None and self._parent.cancelled)

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled

    def sleep(self, seconds: float) -> None:
        """Sleep that ends early, by raising, when cancelled."""
        step = 0.01
        while seconds > 0:
            self.check()
            self._event.wait(min(step, seconds))
            seconds -= step
        self.check()
