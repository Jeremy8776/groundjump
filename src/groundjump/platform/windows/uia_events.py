"""UI Automation event handlers on the target window, for apps that only announce changes that way.

Classic Win32 controls announce every change as a WinEvent by themselves. Apps built on UI
Automation (WPF, for example) raise events only while a UI Automation client listens, so
without this the change watcher would not hear them at all. Measured on a WPF test window:
toggles were heard once in eight tries with WinEvents alone.

Invariants:
- Used on the change watcher's thread only, which is a multithreaded COM apartment. Windows calls
  the handlers on threads of its own: they only call `tick`, never UI Automation.
- At most one window is listened to. `listen(0)` and `close()` remove every handler.
"""

from __future__ import annotations

import ctypes
from collections.abc import Callable
from typing import Any

import comtypes
import comtypes.client
from comtypes import COMObject

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

_PROPERTIES = (
    U.UIA_NamePropertyId, U.UIA_IsEnabledPropertyId, U.UIA_ValueValuePropertyId, U.UIA_ToggleToggleStatePropertyId,
    U.UIA_SelectionItemIsSelectedPropertyId, U.UIA_ExpandCollapseExpandCollapseStatePropertyId,
    U.UIA_IsOffscreenPropertyId, U.UIA_HelpTextPropertyId,
)  # fmt: skip
_EVENTS = (U.UIA_Invoke_InvokedEventId, U.UIA_MenuOpenedEventId, U.UIA_Text_TextChangedEventId)
_TIMEOUT_MS = 2000
WINEVENT_FRAMEWORKS = {"Win32", "WinForm"}  # classic controls: Windows announces their changes as WinEvents
# Chromium raises WinEvents by itself. A listener on a busy page would call Python for every change on it.
# shortcut: not measured in a browser. Measure `changed()` on a local page, and listen there if it misses much.
_ANNOUNCES_ITSELF = WINEVENT_FRAMEWORKS | {"Chrome"}


class _Handler(COMObject):
    _com_interfaces_ = [
        U.IUIAutomationPropertyChangedEventHandler,
        U.IUIAutomationStructureChangedEventHandler,
        U.IUIAutomationEventHandler,
    ]

    def __init__(self, tick: Callable[[], None]) -> None:
        super().__init__()
        self._tick = tick

    def HandlePropertyChangedEvent(self, sender: Any, property_id: int, value: Any) -> None:
        self._tick()

    def HandleStructureChangedEvent(self, sender: Any, change: int, runtime_id: Any) -> None:
        self._tick()

    def HandleAutomationEvent(self, sender: Any, event_id: int) -> None:
        self._tick()


class UiaListener:
    def __init__(self, tick: Callable[[], None]) -> None:
        self.auto = comtypes.CoCreateInstance(U.CUIAutomation8._reg_clsid_, interface=U.IUIAutomation2)
        self.auto.ConnectionTimeout = _TIMEOUT_MS
        self.auto.TransactionTimeout = _TIMEOUT_MS
        self._handler = _Handler(tick)
        self.hwnd = 0
        self._hosts = False
        self._registered = False

    def listen(self, hwnd: int, hosts: bool = False) -> None:
        """Listen to this window and everything in it, and to nothing else. `hosts`: another process draws a part of it,
        as in Settings. Then its frame looks like a classic window, but what is in it does not announce itself."""
        if (hwnd, hosts) == (self.hwnd, self._hosts):
            return
        self.close()
        if not hwnd:
            return
        self.hwnd, self._hosts = hwnd, hosts
        try:
            root = self.auto.ElementFromHandle(hwnd)
            if not hosts and root.CurrentFrameworkId in _ANNOUNCES_ITSELF:
                return  # listening costs the app time
            scope, ids = U.TreeScope_Subtree, (ctypes.c_int * len(_PROPERTIES))(*_PROPERTIES)
            self._registered = True
            self.auto.AddPropertyChangedEventHandlerNativeArray(root, scope, None, self._handler, ids, len(ids))
            self.auto.AddStructureChangedEventHandler(root, scope, None, self._handler)
            for event in _EVENTS:
                self.auto.AddAutomationEventHandler(event, root, scope, None, self._handler)
        except (comtypes.COMError, OSError, ValueError):
            self.close()  # an app that does not answer: WinEvents still work

    def close(self) -> None:
        if self._registered:
            self._registered = False
            try:
                self.auto.RemoveAllEventHandlers()
            except (comtypes.COMError, OSError):
                pass
        self.hwnd = 0
