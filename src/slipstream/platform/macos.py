"""macOS backend: the AX accessibility API, Quartz events and NSWorkspace.

UNTESTED: written from Apple's API without a Mac to run it on. It needs the Accessibility and
Screen Recording permissions for the terminal it is started from. A window is identified by
its app, because AX has no public window number.
"""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path
from typing import Any

from ..core.cancel import CancelToken
from ..core.elements import Element, Rect, Snapshot, Window
from ..core.matching import normalise, score
from .base import Hotkeys, Platform, PlatformCaps, PlatformError, Shot

ROLES = {
    "AXButton": "button", "AXCheckBox": "checkbox", "AXRadioButton": "radiobutton", "AXTextField": "edit",
    "AXTextArea": "document", "AXComboBox": "combobox", "AXPopUpButton": "combobox", "AXLink": "link",
    "AXMenuItem": "menuitem", "AXMenuBarItem": "menuitem", "AXMenuButton": "button", "AXRow": "listitem",
    "AXCell": "dataitem", "AXStaticText": "text", "AXImage": "image", "AXSlider": "slider", "AXTabGroup": "tablist",
    "AXDisclosureTriangle": "button", "AXHeading": "text", "AXIncrementor": "spinner",
}  # fmt: skip
ATTRIBUTES = [
    "AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXEnabled", "AXFocused", "AXPosition", "AXSize",
    "AXHelp", "AXChildren", "AXSelected",
]  # fmt: skip
KEYCODES = {
    "enter": 36, "return": 36, "tab": 48, "space": 49, "backspace": 51, "delete": 117, "esc": 53, "escape": 53,
    "left": 123, "right": 124, "down": 125, "up": 126, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13,
    "e": 14, "r": 15, "y": 16, "t": 17, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
}  # fmt: skip
SHORTCUTS = {
    "undo": "cmd+z", "redo": "cmd+shift+z", "copy": "cmd+c", "paste": "cmd+v", "select_all": "cmd+a", "save": "cmd+s",
    "back": "cmd+left", "new_tab": "cmd+t", "next_tab": "ctrl+tab",
}  # fmt: skip
MAX_ELEMENTS, MAX_VISITS = 250, 3000


class MacPlatform(Platform):
    def __init__(self) -> None:
        super().__init__(PlatformCaps("macOS", tested=False), SHORTCUTS)
        self.own_pids = {os.getpid()}
        self.host_pid = 0
        self._esc_until = 0.0

    def start(self) -> None:
        import AppKit
        import ApplicationServices as ax
        import Quartz

        self.ax, self.quartz, self.appkit = ax, Quartz, AppKit
        if not ax.AXIsProcessTrustedWithOptions({ax.kAXTrustedCheckOptionPrompt: True}):
            raise PlatformError("allow this terminal in System Settings, Privacy & Security, Accessibility")

    def use_terminal_as_host(self) -> None:
        import AppKit

        self.host_pid = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier()

    def hotkeys(self) -> Hotkeys:
        from .pynput_hotkeys import PynputHotkeys

        return PynputHotkeys(lambda: time.monotonic() < self._esc_until)

    # -------------------------------------------------------------- windows

    def _get(self, element: Any, name: str) -> Any:
        error, value = self.ax.AXUIElementCopyAttributeValue(element, name, None)
        return value if error == 0 else None

    def _apps(self) -> list[Any]:
        """Apps with a window, front to back."""
        options = self.quartz.kCGWindowListOptionOnScreenOnly | self.quartz.kCGWindowListExcludeDesktopElements
        seen: list[int] = []
        for info in self.quartz.CGWindowListCopyWindowInfo(options, 0) or []:
            pid = int(info["kCGWindowOwnerPID"])
            if info.get("kCGWindowLayer") == 0 and pid not in seen and pid not in self.own_pids | {self.host_pid}:
                seen.append(pid)
        found = (self.appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(p) for p in seen)
        return [app for app in found if app]

    def _window(self, app: Any) -> tuple[Window, Any] | None:
        pid = app.processIdentifier()
        root = self.ax.AXUIElementCreateApplication(pid)
        self.ax.AXUIElementSetMessagingTimeout(root, 2.0)
        handle = self._get(root, "AXFocusedWindow") or self._get(root, "AXMainWindow")
        if handle is None:
            return None
        rect = self._rect(self._get(handle, "AXPosition"), self._get(handle, "AXSize"))
        name = str(app.localizedName() or "")
        return Window(pid, str(self._get(handle, "AXTitle") or name), name.casefold(), pid, rect), handle

    def _target(self) -> tuple[Window, Any] | None:
        return next((found for app in self._apps() if (found := self._window(app))), None)

    def current_window(self) -> Window | None:
        found = self._target()
        return found[0] if found else None

    def _bring_to_front(self) -> Window:
        found = self._target()
        if not found:
            raise PlatformError("there is no window to act on")
        self.focus_window(found[0])
        return found[0]

    def focus_window(self, window: Window) -> None:
        app = self.appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(window.pid)
        if app is None:
            raise PlatformError("that app has closed")
        app.activateWithOptions_(self.appkit.NSApplicationActivateIgnoringOtherApps)
        deadline = time.monotonic() + 1
        while self._front_pid() != window.pid:
            if time.monotonic() > deadline:
                raise PlatformError("macOS did not let me bring that app to the front")
            time.sleep(0.02)

    def _front_pid(self) -> int:
        return int(self.appkit.NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier())

    # -------------------------------------------------------------- looking

    def snapshot(self) -> Snapshot:
        found = self._target()
        windows = [w[0] for app in self._apps()[:20] if (w := self._window(app))]
        if not found:
            return Snapshot(None, [], windows)
        window, root = found
        elements: list[Element] = []
        stack, visits = [root], 0
        while stack and len(elements) < MAX_ELEMENTS and visits < MAX_VISITS:
            visits += 1
            element, children = self._read(stack.pop(), len(elements) + 1)
            if element and (element.actions or (element.role == "text" and element.title)):
                if element.rect is None or window.rect is None or _overlaps(element.rect, window.rect):
                    elements.append(element)
            stack.extend(reversed(children))
        return Snapshot(window, elements, windows, truncated=bool(stack))

    def _read(self, handle: Any, element_id: int) -> tuple[Element | None, list[Any]]:
        error, values = self.ax.AXUIElementCopyMultipleAttributeValues(handle, ATTRIBUTES, 0, None)
        if error != 0 or values is None:
            return None, []
        got = {k: (None if self._is_error(v) else v) for k, v in zip(ATTRIBUTES, values, strict=True)}
        role = ROLES.get(str(got["AXRole"]), "custom")
        password = got["AXSubrole"] == "AXSecureTextField"
        error, names = self.ax.AXUIElementCopyActionNames(handle, None)
        actions = {"click"} if error == 0 and "AXPress" in (names or ()) else set()
        if role in {"edit", "document", "combobox"}:
            error, settable = self.ax.AXUIElementIsAttributeSettable(handle, "AXValue", None)
            actions |= {"set"} if error == 0 and settable else set()
        value = got["AXValue"]
        checked = bool(value) if role in {"checkbox", "radiobutton"} else None
        name = str(got["AXTitle"] or got["AXDescription"] or (value if role == "text" else "") or "")
        element = Element(
            id=element_id,
            role=role,
            name=" ".join(name.split()),
            value="" if password or checked is not None or value is None else str(value),
            enabled=got["AXEnabled"] is not False,
            focused=bool(got["AXFocused"]),
            password=password,
            checked=checked,
            selected=bool(got["AXSelected"]),
            rect=self._rect(got["AXPosition"], got["AXSize"]),
            actions=frozenset(actions),
            hint=str(got["AXHelp"] or ""),
            handle=handle,
        )
        return element, list(got["AXChildren"] or [])

    def _is_error(self, value: Any) -> bool:
        ax = self.ax
        is_ax_value = self.quartz.CFGetTypeID(value) == ax.AXValueGetTypeID()
        return is_ax_value and ax.AXValueGetType(value) == ax.kAXValueAXErrorType

    def _rect(self, position: Any, size: Any) -> Rect | None:
        if position is None or size is None:
            return None
        ok_p, point = self.ax.AXValueGetValue(position, self.ax.kAXValueCGPointType, None)
        ok_s, extent = self.ax.AXValueGetValue(size, self.ax.kAXValueCGSizeType, None)
        return Rect(int(point.x), int(point.y), int(extent.width), int(extent.height)) if ok_p and ok_s else None

    def refresh(self, element: Element) -> Element | None:
        return self._read(element.handle, element.id)[0]

    def focused(self) -> Element | None:
        window = self._bring_to_front()
        handle = self._get(self.ax.AXUIElementCreateApplication(window.pid), "AXFocusedUIElement")
        return self._read(handle, -1)[0] if handle is not None else None

    def element_at(self, x: int, y: int) -> Element | None:
        window = self._bring_to_front()
        root = self.ax.AXUIElementCreateApplication(window.pid)
        error, handle = self.ax.AXUIElementCopyElementAtPosition(root, x, y, None)
        return self._read(handle, -1)[0] if error == 0 and handle is not None else None

    def read_text(self, element: Element) -> str:
        return "" if element.password else str(self._get(element.handle, "AXValue") or element.name)

    def capture(self) -> Shot:
        import mss
        from PIL import Image

        rect = self._bring_to_front().rect
        if rect is None or rect.area == 0:
            raise PlatformError("the window is not visible")
        with mss.mss() as screen:
            raw = screen.grab({"left": rect.x, "top": rect.y, "width": rect.w, "height": rect.h})
        return Shot(Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"), rect)

    # --------------------------------------------------------------- acting

    def click(self, element: Element, how: str, cancel: CancelToken) -> None:
        cancel.check()
        if how == "left" and "click" in element.actions:
            if self.ax.AXUIElementPerformAction(element.handle, "AXPress") == 0:
                return
        if how == "left" and "set" in element.actions:
            self.ax.AXUIElementSetAttributeValue(element.handle, "AXFocused", True)
            return
        if element.rect is None:
            raise PlatformError("that element is not visible")
        self.click_at(*element.rect.center, how, cancel)

    def set_text(self, element: Element, text: str, cancel: CancelToken) -> None:
        cancel.check()
        self.ax.AXUIElementSetAttributeValue(element.handle, "AXFocused", True)
        self.ax.AXUIElementSetAttributeValue(element.handle, "AXValue", text)
        if self.read_text(element).strip() != text.strip():
            self.press("cmd+a", 1, cancel)
            self.type_text(text, cancel)

    def _post(self, event: Any, pid: int) -> None:
        if self._front_pid() != pid:
            raise PlatformError("another window came to the front, so I stopped")
        self.quartz.CGEventPost(self.quartz.kCGHIDEventTap, event)

    def type_text(self, text: str, cancel: CancelToken) -> None:
        pid = self._bring_to_front().pid
        for index, line in enumerate(text.split("\n")):
            if index:
                self.press("shift+enter", 1, cancel)
            for start in range(0, len(line), 12):
                cancel.check()
                burst = line[start : start + 12]
                for down in (True, False):
                    event = self.quartz.CGEventCreateKeyboardEvent(None, 0, down)
                    self.quartz.CGEventKeyboardSetUnicodeString(event, len(burst.encode("utf-16-le")) // 2, burst)
                    self._post(event, pid)
                cancel.sleep(0.006)

    def press(self, keys: str, times: int, cancel: CancelToken) -> None:
        q, pid = self.quartz, self._bring_to_front().pid
        *mods, key = keys.casefold().replace(" ", "").split("+")
        masks = {
            "cmd": q.kCGEventFlagMaskCommand,
            "ctrl": q.kCGEventFlagMaskControl,
            "alt": q.kCGEventFlagMaskAlternate,
            "option": q.kCGEventFlagMaskAlternate,
            "shift": q.kCGEventFlagMaskShift,
        }
        if key not in KEYCODES or any(m not in masks for m in mods):
            raise PlatformError(f"I do not know the key {keys!r}")
        if key in {"esc", "escape"}:
            self._esc_until = time.monotonic() + 0.2
        for _ in range(times):
            cancel.check()
            for down in (True, False):
                event = q.CGEventCreateKeyboardEvent(None, KEYCODES[key], down)
                q.CGEventSetFlags(event, sum(masks[m] for m in set(mods)))
                self._post(event, pid)
            cancel.sleep(0.012)

    def scroll(self, direction: str, amount: int, element: Element | None, cancel: CancelToken) -> None:
        q, window = self.quartz, self._bring_to_front()
        rect = (element.rect if element else None) or window.rect
        if rect:
            q.CGWarpMouseCursorPosition(rect.center)
        lines = 200 if direction in {"top", "bottom"} else amount * 3
        down = {"down": -lines, "bottom": -lines, "up": lines, "top": lines}.get(direction, 0)
        across = {"right": -lines, "left": lines}.get(direction, 0)
        cancel.check()
        self._post(q.CGEventCreateScrollWheelEvent(None, q.kCGScrollEventUnitLine, 2, down, across), window.pid)

    def _mouse(self, kind: int, x: int, y: int, button: int, pid: int, clicks: int = 1) -> None:
        event = self.quartz.CGEventCreateMouseEvent(None, kind, (x, y), button)
        self.quartz.CGEventSetIntegerValueField(event, self.quartz.kCGMouseEventClickState, clicks)
        self._post(event, pid)

    def click_at(self, x: int, y: int, how: str, cancel: CancelToken) -> None:
        q, pid = self.quartz, self._bring_to_front().pid
        cancel.check()
        button = int(how == "right")
        down = q.kCGEventRightMouseDown if button else q.kCGEventLeftMouseDown
        up = q.kCGEventRightMouseUp if button else q.kCGEventLeftMouseUp
        for count in range(1, 3 if how == "double" else 2):
            self._mouse(down, x, y, button, pid, count)
            self._mouse(up, x, y, button, pid, count)

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken) -> None:
        q, pid = self.quartz, self._bring_to_front().pid
        cancel.check()
        self._mouse(q.kCGEventLeftMouseDown, x, y, 0, pid)
        try:
            for step in range(1, 21):
                cancel.sleep(0.01)
                at = (round(x + (to_x - x) * step / 20), round(y + (to_y - y) * step / 20))
                self._mouse(q.kCGEventLeftMouseDragged, *at, 0, pid)
        finally:
            q.CGEventPost(q.kCGHIDEventTap, q.CGEventCreateMouseEvent(None, q.kCGEventLeftMouseUp, (to_x, to_y), 0))

    # ----------------------------------------------------------------- apps

    def _installed(self) -> dict[str, Path]:
        folders = [Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"]
        return {normalise(p.stem): p for folder in folders for p in folder.glob("**/*.app") if ".app/" not in str(p)}

    def open_app(self, name: str) -> None:
        apps, wanted = self._installed(), normalise(name)
        best = max(apps, key=lambda known: score(wanted, known), default="")
        if score(wanted, best) < 0.8:
            raise PlatformError(f"there is no installed app called {name}")
        subprocess.run(["open", "-a", str(apps[best])], check=False, timeout=10)


def _overlaps(a: Rect, b: Rect) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h
