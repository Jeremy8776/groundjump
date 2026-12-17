"""Read a window's elements without first listing its child windows, while they stay the same.

Measured on 15/12/2026 in the test window: one full read took about 90 ms, nearly all of it the app and
UI Automation answering, not this program. Fewer properties, another order of conditions or several
threads saved nothing worth having. Of the 90 ms, listing the direct children of the window took
about 40: UI Automation asks the app about each child window before it can go on.

Classic Win32 and WinForms windows are made of child windows, and Windows itself (not the app)
announces every child window that comes, goes or moves in the order. So the list of children is
kept, and each child is read again in full every time, four at once. Only the listing is saved. Values and states
are never kept: a test showed that a drop-down list can change its value without any event.
The result is the same list, element for element, as one full read (tests/test_windows.py).

Invariants:
- The children are listed again after any coming or going on the window itself or among its
  children, a gap in the hooks, a failed flush, too many events, or a list older than _MAX_AGE.
- Other kinds of app (WPF, browsers, anything with a web view) are read by Uia.window_elements.
- Events are taken over, all at once, before any reading. Events during a read count for the next.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import comtypes

from ...core.elements import Element
from .uia import COM_ERRORS, Uia, finish
from .uia_events import WINEVENT_FRAMEWORKS
from .watch import ChangeWatch
from .win32 import shows_web, user32

_MAX_AGE = 2.0  # seconds; a belt on top of the events, in case some app moves child windows unannounced
_MAX_EVENTS = 64  # more comings and goings than this between two reads: list the children again
_DESTROY = 0x8001
_STRUCTURE = {0x8000, _DESTROY, 0x8002, 0x8003, 0x8004}  # create, destroy, show, hide, reorder
_WINDOW = 0  # OBJID_WINDOW: the event is about the child window itself
_GA_PARENT = 1
_THREADS = 4  # children read at once: about a quarter faster on the test window, 58 to 45 ms


@dataclass
class _Part:
    hwnd: int  # 0 for parts that are not child windows, such as the title bar
    raw: Any


@dataclass
class _Read:
    hwnd: int
    epoch: int
    when: float
    parts: list[_Part] = field(default_factory=list)


class TreeCache:
    def __init__(self, uia: Uia, watcher: ChangeWatch) -> None:
        self.uia, self.watcher = uia, watcher
        self._lock = threading.Lock()
        self._events: set[tuple[int, int, int]] = set()  # (event, window, object): only comings and goings
        self._overflow = True  # too many events to keep, or none kept yet: read the children again
        self._last: _Read | None = None
        self._frameworks: dict[int, str] = {}
        self.listed = 0  # for tests and measuring: how often the children were listed again
        self._pool = ThreadPoolExecutor(_THREADS, "tree", initializer=_com)
        watcher.on_event = self._on_event

    def close(self) -> None:
        self.watcher.on_event = None
        self._pool.shutdown(wait=True)

    def elements(self, hwnd: int, first_id: int, limit: int) -> tuple[list[Element], bool]:
        """Like Uia.window_elements."""
        items = self._items(hwnd) if self._reusable(hwnd) else None
        if items is None:
            self._last = None
            return self.uia.window_elements(hwnd, first_id, limit)
        return finish(items, len(items), first_id, limit)

    def _reusable(self, hwnd: int) -> bool:
        if shows_web(hwnd):  # asked each time, because a web view may come later
            return False
        if hwnd not in self._frameworks:
            if len(self._frameworks) > 64:
                self._frameworks.clear()
            self._frameworks[hwnd] = self.uia.framework(hwnd)
        return self._frameworks[hwnd] in WINEVENT_FRAMEWORKS

    def _items(self, hwnd: int) -> list[Element | None] | None:
        flushed = self.watcher.flush()
        with self._lock:
            events, overflow = self._events, self._overflow
            self._events, self._overflow = set(), False
        last = self._last
        same = (
            flushed
            and not overflow
            and last is not None
            and last.hwnd == hwnd
            and last.epoch == self.watcher.epoch
            and time.monotonic() - last.when < _MAX_AGE
            and not _children_changed(hwnd, {part.hwnd for part in last.parts if part.hwnd}, events)
        )
        try:
            if not same or last is None:
                epoch, when = self.watcher.epoch, time.monotonic()
                last = _Read(hwnd, epoch, when, [_Part(raw.CachedNativeWindowHandle or 0, raw) for raw in self.uia.children(hwnd)])
                self._last = last
                self.listed += 1
            found = self._pool.map(self.uia.subtree, [part.raw for part in last.parts])
            return [item for items in found for item in items]
        except COM_ERRORS:  # the app or an element went away: the caller reads in full, as before
            return None

    def _on_event(self, event: int, hwnd: int, obj: int) -> None:
        """On the hook thread. Only comings and goings matter: everything else is read again anyway."""
        if event not in _STRUCTURE:
            return
        with self._lock:
            if len(self._events) >= _MAX_EVENTS:
                self._overflow = True
            else:
                self._events.add((event, hwnd, obj))


def _children_changed(root: int, children: set[int], events: set[tuple[int, int, int]]) -> bool:
    """Whether the list of direct children of `root` may differ from `children`."""
    for event, hwnd, obj in events:
        if hwnd == root or hwnd in children and obj == _WINDOW:
            return True  # a part of the window itself, or one of its children, came, went or moved
        if obj == _WINDOW and event != _DESTROY and user32.GetAncestor(hwnd, _GA_PARENT) == root:
            return True  # a new child. One that is gone again cannot be found, and was never listed
    return False



def _com() -> None:
    comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
