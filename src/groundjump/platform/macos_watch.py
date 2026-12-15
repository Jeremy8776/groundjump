"""Noticing that the target app changed, through an AXObserver, for Platform.watch() and changed().

An AXObserver only reports on the run loop its source was added to (AXObserverGetRunLoopSource in
AXUIElement.h), so it gets a thread of its own that runs a CFRunLoop. Notifications are registered on the
application element, which reports them for every element of that app. The thread follows the app in front:
`watch(pid)` names it, and the thread swaps observers between short turns of its run loop.

Invariants: `watch` never blocks and never raises. `changed` returns None at once when there is no working
observer for that app, and ends within about 10 ms of a stop.
"""

from __future__ import annotations

import contextlib
import threading
from typing import Any

from ..core.cancel import CancelToken

NOTIFICATIONS = (
    "AXFocusedUIElementChanged", "AXValueChanged", "AXUIElementDestroyed", "AXCreated", "AXFocusedWindowChanged",
    "AXMainWindowChanged", "AXWindowCreated", "AXTitleChanged", "AXSelectedChildrenChanged", "AXSelectedRowsChanged",
    "AXLayoutChanged", "AXMenuOpened", "AXMenuClosed", "AXRowCountChanged", "AXRowExpanded", "AXRowCollapsed",
)  # fmt: skip
TURN = 0.1  # seconds per turn of the run loop, the longest a change of app waits for the thread
READY = 0.25  # how long `changed` waits for the observer of a new app before it says it cannot tell


class Watcher:
    def __init__(self, ax: Any, cf: Any, callback_for: Any) -> None:
        self.ax, self.cf = ax, cf
        self._want = 0  # the pid to observe
        self._have = -1  # the pid the thread has dealt with, and whether that worked
        self._working = False
        self._seen = threading.Event()  # a change since `watch`
        self._ready = threading.Condition()
        self._wake = threading.Event()
        self._loop: Any = None
        self._closed = False
        self._thread: threading.Thread | None = None

        # PyObjC takes only a wrapped plain function here, because macOS keeps it ("callable_retained" in its
        # metadata for AXObserverCreate). A bound method or a bare function is a TypeError.
        @callback_for(ax.AXObserverCreate)
        def noticed(observer: Any, element: Any, notification: Any, refcon: Any) -> None:
            self._seen.set()

        self._callback = noticed

    def watch(self, pid: int) -> None:
        with contextlib.suppress(Exception):  # must not raise: it only makes looking sooner possible
            self._seen.clear()
            if pid == self._want:
                return
            self._want = pid
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="groundjump-ax-observer", daemon=True)
                self._thread.start()
            self._wake.set()
            if self._loop is not None:
                self.cf.CFRunLoopStop(self._loop)

    def changed(self, seconds: float, cancel: CancelToken) -> bool | None:
        pid = self._want
        if not pid or self._closed:
            return None
        with self._ready:
            self._ready.wait_for(lambda: self._have == pid or self._closed, min(seconds, READY))
        if self._have != pid or not self._working:
            return None
        remaining = seconds
        while remaining > 0:
            if self._seen.wait(min(0.01, remaining)):
                return True
            cancel.check()
            remaining -= 0.01
        return self._seen.is_set()

    def close(self) -> None:
        self._closed = True
        self._wake.set()
        if self._loop is not None:
            with contextlib.suppress(Exception):
                self.cf.CFRunLoopStop(self._loop)
        if self._thread is not None:
            self._thread.join(1)

    # ---------------------------------------------------- the watch thread

    def _observe(self, pid: int) -> tuple[Any, Any]:
        """(observer, run loop source), or (None, None) when this app cannot be observed."""
        ax = self.ax
        error, observer = ax.AXObserverCreate(pid, self._callback, None)
        if error != 0 or observer is None:
            return None, None
        app = ax.AXUIElementCreateApplication(pid)
        added = sum(1 for name in NOTIFICATIONS if ax.AXObserverAddNotification(observer, app, name, None) == 0)
        return (observer, ax.AXObserverGetRunLoopSource(observer)) if added else (None, None)

    def _run(self) -> None:
        cf = self.cf
        mode = cf.kCFRunLoopDefaultMode
        self._loop = cf.CFRunLoopGetCurrent()
        source: Any = None
        observer: Any = None
        while not self._closed:
            want = self._want
            if want != self._have:
                if source is not None:
                    cf.CFRunLoopRemoveSource(self._loop, source, mode)
                observer, source = None, None
                if want:
                    with contextlib.suppress(Exception):  # else the thread ends, and `changed` waits for it each time
                        observer, source = self._observe(want)
                if source is not None:
                    cf.CFRunLoopAddSource(self._loop, source, mode)
                with self._ready:
                    self._have, self._working = want, source is not None
                    self._ready.notify_all()
            if source is not None:
                cf.CFRunLoopRunInMode(mode, TURN, False)  # CFRunLoopStop from `watch` ends a turn early
            else:  # with no source, CFRunLoopRunInMode would return at once and spin
                self._wake.wait(TURN)
                self._wake.clear()
        if source is not None:
            cf.CFRunLoopRemoveSource(self._loop, source, mode)
        del observer
        with self._ready:
            self._ready.notify_all()
