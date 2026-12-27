"""macOS backend: the AX accessibility API, Quartz events and the window server.

UNTESTED ON A MAC: written from Apple's documentation and PyObjC's calling conventions, and tested against a
fake of those frameworks (tests/mac_fake.py). `uv run python -m groundjump.platform.macos_check` checks the
basics on a real Mac. It needs the Accessibility and Screen Recording permissions for the terminal it runs in.

Which app is in front is asked from AX and the window server, never from NSWorkspace: NSWorkspace and
NSRunningApplication only update when the main run loop turns, and nothing runs one on the worker thread.
A window's id is its CGWindowID, so two windows of one app are told apart.
Every click by position is hit tested right before the press, and refused when something else lies there.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from ..core.appnames import closest
from ..core.cancel import CancelToken
from ..core.elements import Element, Rect, Snapshot, Window
from ..core.matching import normalise
from ..core.screens import Screen
from . import macos_windows as wins
from .base import Hotkeys, Platform, PlatformCaps, PlatformError, Shot
from .macos_ax import (
    CANNOT_COMPLETE,
    INVALID_ELEMENT,
    SUCCESS,
    WINDOW_ATTRIBUTES,
    Frameworks,
    Handle,
    Reader,
    load,
)
from .macos_input import KEYCODES, Input
from .macos_watch import Watcher
from .pynput_hotkeys import OwnKeys, PynputHotkeys

__all__ = ["KEYCODES", "MacPlatform"]
SHORTCUTS = {
    "undo": "cmd+z", "redo": "cmd+shift+z", "copy": "cmd+c", "paste": "cmd+v", "select_all": "cmd+a", "save": "cmd+s",
    "back": "cmd+left", "new_tab": "cmd+t", "next_tab": "ctrl+tab",
    "previous_tab": "ctrl+shift+tab", "close_tab": "cmd+w", "reopen_tab": "cmd+shift+t", "new_window": "cmd+n", "reload": "cmd+r",
    "forward": "cmd+right", "zoom_in": "cmd+=", "zoom_out": "cmd+-", "zoom_reset": "cmd+0",
}  # fmt: skip
MAX_ELEMENTS, MAX_VISITS, MAX_WINDOWS = 250, 3000, 20
TIMEOUT = 1.0  # seconds an app may take to answer one AX message. The default is 6
ELECTRON = Path("Contents/Frameworks/Electron Framework.framework")  # in the bundle of every app made with it
SHOWS_S = 1.0  # how long such an app gets to show its elements, the first time that it is asked for them
FEW = 6  # usable elements. Three are the window's own buttons, which are there also when the app shows nothing
APP_FOLDERS = (Path("/Applications"), Path("/System/Applications"), Path("/System/Applications/Utilities"))
# The Finder lives in a folder of system parts. Newer systems do not list Safari in its folder, though it can be opened there.
MORE_APPS = (Path("/System/Library/CoreServices/Finder.app"), Path("/Applications/Safari.app"))
ACCESSIBILITY = "allow this terminal in System Settings, Privacy & Security, Accessibility"
SCREEN_RECORDING = "allow this terminal in System Settings, Privacy & Security, Screen Recording, then open the terminal again"
NO_PICTURES = (
    "You get no pictures, because macOS does not let Groundjump see the screen yet. If the order needs one, say in \"done\" "
    "that the user has to " + SCREEN_RECORDING + "."
)


class MacPlatform(Platform):
    def __init__(self, frameworks: Frameworks | None = None) -> None:
        super().__init__(PlatformCaps("macOS", tested=False), SHORTCUTS)
        self.own_pids = {os.getpid()}
        self.host_pid = 0
        self._own = OwnKeys()
        self._given = frameworks
        self._input: Input | None = None
        self._windows: dict[int, Any] = {}  # window id -> AX window, from the last look
        self._checked: tuple[int, int, Any] | None = None  # the last place element_at looked at, and what was there
        self._target_pid = 0
        self._asked: set[int] = set()  # apps that have been asked to show their elements
        self._apps: dict[str, Path] | None = None

    def start(self) -> None:
        self.fw = self._given or load()
        ax = self.fw.ax
        if not ax.AXIsProcessTrustedWithOptions({ax.kAXTrustedCheckOptionPrompt: True}):
            raise PlatformError(ACCESSIBILITY)
        if not wins.may_take_pictures(self.fw.quartz):
            self.fw.quartz.CGRequestScreenCaptureAccess()  # macOS asks the user, once
            self.caps = replace(self.caps, capture=False, notes=NO_PICTURES)
        self.reader = Reader(self.fw)
        # on the system-wide element it is the timeout for every element of this process (AXUIElement.h)
        ax.AXUIElementSetMessagingTimeout(self.reader.system, TIMEOUT)
        self._input = Input(self.fw.quartz)
        self.watcher = Watcher(ax, self.fw.cf, self.fw.callback_for)

    def close(self) -> None:
        if hasattr(self, "watcher"):
            self.watcher.close()

    def missing_permissions(self) -> list[str]:
        """What the user still has to allow. Only looks, so macOS shows no question."""
        fw = self._given or load()
        granted = (fw.ax.AXIsProcessTrusted(), ACCESSIBILITY), (wins.may_take_pictures(fw.quartz), SCREEN_RECORDING)
        return [what for given, what in granted if not given]

    def use_terminal_as_host(self) -> None:
        """Runs before `start`, while the terminal is in front: the front window's owner is the terminal."""
        quartz = self._given.quartz if self._given else load().quartz
        front = wins.entries(quartz, self.own_pids)
        self.host_pid = front[0].pid if front else 0

    def hotkeys(self) -> Hotkeys:
        return PynputHotkeys(self._own)

    def pointer(self) -> tuple[int, int, int] | None:
        return self._input.pointer() if self._input else None

    # -------------------------------------------------------------- windows

    def _entries(self) -> list[wins.Entry]:
        return wins.entries(self.fw.quartz, self.own_pids | {self.host_pid})

    def _target(self, known: list[wins.Entry] | None = None) -> tuple[Window, Any] | None:
        """The front app's focused window, numbered as the window server numbers it."""
        known = self._entries() if known is None else known
        if not known:
            return None
        pid = known[0].pid
        root = self.fw.ax.AXUIElementCreateApplication(pid)
        ref = self.reader.get(root, "AXFocusedWindow") or self.reader.get(root, "AXMainWindow")
        if ref is None:
            return None
        got = self.reader.many(ref, WINDOW_ATTRIBUTES) or {}
        rect = self.reader.rect(got.get("AXPosition"), got.get("AXSize"))
        title = str(got.get("AXTitle") or "")
        entry = wins.match(pid, title, rect, known)
        number = entry.id if entry else wins.fallback_id(self.fw.cf, ref)
        app = entry.app if entry else known[0].app
        self._windows[number] = ref
        self._target_pid = pid
        return Window(number, title or app, app.casefold(), pid, rect), ref

    def current_window(self) -> Window | None:
        found = self._target()
        return found[0] if found else None

    def _front_pid(self) -> int:
        """Asked from AX, live. NSWorkspace.frontmostApplication can be stale off the main thread."""
        app = self.reader.get(self.reader.system, "AXFocusedApplication")
        if app is not None:
            return self.reader.pid(app)
        front = wins.entries(self.fw.quartz, set())
        return front[0].pid if front else 0

    def _bring_to_front(self) -> Window:
        found = self._target()
        if not found:
            raise PlatformError("there is no window to act on")
        if self._front_pid() != found[0].pid:
            self.focus_window(found[0])
        return found[0]

    def _guard(self, pid: int) -> Callable[[], None]:
        def check() -> None:
            if self._front_pid() != pid:
                raise PlatformError("another window came to the front, so I stopped")

        return check

    def _ax_window(self, window: Window) -> Any:
        """The AX window for an id from an earlier look, found again by its place when it was not kept."""
        if (ref := self._windows.get(window.id)) is not None and self.reader.pid(ref) == window.pid:
            return ref
        entry = next((e for e in self._entries() if e.id == window.id), None)
        rect = entry.rect if entry else window.rect
        root = self.fw.ax.AXUIElementCreateApplication(window.pid)
        for ref in self.reader.get(root, "AXWindows") or []:
            got = self.reader.many(ref, WINDOW_ATTRIBUTES) or {}
            if self.reader.rect(got.get("AXPosition"), got.get("AXSize")) == rect:
                self._windows[window.id] = ref  # so that it is known again when it is busy, or not listed any more
                return ref
        raise PlatformError("that window has gone")

    def focus_window(self, window: Window) -> None:
        """AXRaise the window and make its app frontmost. NSApplicationActivateIgnoringOtherApps has no effect from
        macOS 14 on, so AXFrontmost does the work and activation only helps on older systems."""
        ax = self.fw.ax
        ref = self._ax_window(window)
        ax.AXUIElementPerformAction(ref, "AXRaise")
        ax.AXUIElementSetAttributeValue(ref, "AXMain", True)
        ax.AXUIElementSetAttributeValue(ax.AXUIElementCreateApplication(window.pid), "AXFrontmost", True)
        if self._front_pid() != window.pid:
            app = self.fw.appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(window.pid)
            if app is None:
                raise PlatformError("that app has closed")
            app.activateWithOptions_(self.fw.appkit.NSApplicationActivateAllWindows)
        deadline = time.monotonic() + 1
        while self._front_pid() != window.pid:
            if time.monotonic() > deadline:
                raise PlatformError("macOS did not let me bring that app to the front")
            time.sleep(0.02)

    def screens(self) -> list[Screen]:
        return wins.screens(self.fw.quartz, self.fw.appkit)

    def arrange_window(self, window: Window, place: str, screen: Screen | None = None) -> None:
        wins.arrange(wins.Mover(self.reader, self._ax_window(window)), place, screen, self.screens())

    # -------------------------------------------------------------- looking

    def snapshot(self) -> Snapshot:
        known = self._entries()
        found = self._target(known)
        windows = [e.window() for e in known[:MAX_WINDOWS]]
        if found:  # the AX title needs no Screen Recording permission, so it is the better one
            windows = [found[0] if w.id == found[0].id else w for w in windows]
        if not found:
            return Snapshot(None, [], windows, screens=self.screens())
        window, root = found
        new = self._ask_for_elements(window.pid)
        elements, truncated = self._elements(root, window.rect)
        deadline = time.monotonic() + SHOWS_S
        while new and sum(1 for e in elements if e.actions) < FEW and time.monotonic() < deadline:  # it needs a moment
            time.sleep(0.05)
            elements, truncated = self._elements(root, window.rect)
        return Snapshot(window, elements, windows, truncated=truncated, screens=self.screens())

    def snapshot_of(self, window: Window) -> Snapshot | None:
        try:
            ref = self._ax_window(window)
        except PlatformError:
            return Snapshot(None, [])
        got = self.reader.many(ref, WINDOW_ATTRIBUTES)
        if got is None:  # it does not answer now, or it was kept from before and has closed since
            return Snapshot(None, []) if self._has_gone(ref, window) else None
        if self.reader.get(ref, "AXMinimized"):
            return None
        rect = self.reader.rect(got.get("AXPosition"), got.get("AXSize"))
        elements, truncated = self._elements(ref, rect)
        return Snapshot(replace(window, title=str(got.get("AXTitle") or window.title), rect=rect), elements, truncated=truncated)

    def _has_gone(self, ref: Any, window: Window) -> bool:
        """Not only that it is not listed: a minimised window and one on another Space are not either."""
        if any(e.id == window.id for e in self._entries()):
            return False
        error, _ = self.fw.ax.AXUIElementCopyAttributeValue(ref, "AXRole", None)
        return error == INVALID_ELEMENT or self.fw.appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(window.pid) is None

    def _ask_for_elements(self, pid: int) -> bool:
        """Apps made with Electron, such as VS Code and Slack, only tell what is in their window once somebody sets this
        (Electron's documentation, "Accessibility"). Others do not know it, which does no harm. True when this is such an app
        and it has only just been asked."""
        if pid in self._asked:
            return False
        self._asked.add(pid)
        self.fw.ax.AXUIElementSetAttributeValue(self.fw.ax.AXUIElementCreateApplication(pid), "AXManualAccessibility", True)
        app = self.fw.appkit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
        bundle = app.bundleURL() if app is not None else None
        return bundle is not None and (Path(str(bundle.path())) / ELECTRON).exists()

    def _elements(self, root: Any, rect: Rect | None) -> tuple[list[Element], bool]:
        """What is in the window, and whether some was left out."""
        elements: list[Element] = []
        stack, visits = [Handle(root, rect)], 0
        while stack and len(elements) < MAX_ELEMENTS and visits < MAX_VISITS:
            visits += 1
            element, children, seen = self.reader.read(stack.pop(), len(elements) + 1)
            if element and seen and (element.actions or (element.role == "text" and element.title)):
                elements.append(element)
            stack.extend(reversed(children))
        return elements, bool(stack)

    def refresh(self, element: Element) -> Element | None:
        found, _, seen = self.reader.read(element.handle, element.id)
        return found if seen else None

    def focused(self) -> Element | None:
        window = self._bring_to_front()
        ref = self.reader.get(self.fw.ax.AXUIElementCreateApplication(window.pid), "AXFocusedUIElement")
        return self.reader.read(Handle(ref), -1)[0] if ref is not None else None

    def element_at(self, x: int, y: int) -> Element | None:
        """What is really on top there, as Windows does: None when it belongs to another app."""
        window = self._bring_to_front()
        ref = self.reader.at(x, y)
        if ref is None or self.reader.pid(ref) != window.pid:
            self._checked = None
            return None
        self._checked = (x, y, ref)
        return self.reader.read(Handle(ref), -1)[0]

    def read_text(self, element: Element) -> str:
        if element.password:
            return ""
        value = self.reader.get(element.handle.ref, "AXValue")
        return str(value) if isinstance(value, (str, int, float)) else element.name

    def capture(self) -> Shot:
        """mss asks for a rectangle in points and returns pixels, twice as many on a Retina screen. The picture's
        own size and Shot.rect are what map a place in it back to the screen, so that is fine."""
        import mss
        from PIL import Image

        if not wins.may_take_pictures(self.fw.quartz):  # else the picture shows the desktop without the window, and no error
            raise PlatformError(SCREEN_RECORDING)
        rect = self._bring_to_front().rect
        if rect is None or rect.area == 0:
            raise PlatformError("the window is not visible")
        with mss.MSS() as screen, self.without_overlay():
            raw = screen.grab({"left": rect.x, "top": rect.y, "width": rect.w, "height": rect.h})
        return Shot(Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"), rect)

    def watch(self) -> None:
        if hasattr(self, "watcher"):
            self.watcher.watch(self._target_pid)

    def changed(self, seconds: float, cancel: CancelToken) -> bool | None:
        return self.watcher.changed(seconds, cancel) if hasattr(self, "watcher") else None

    # --------------------------------------------------------------- acting

    def _press(self, element: Element, action: str) -> bool:
        """False means that it was not delivered, so another way may be tried. An app that opens a dialog may not
        answer before the dialog is closed: that press has arrived, and a click after it would be a second one."""
        return self.fw.ax.AXUIElementPerformAction(element.handle.ref, action) in {SUCCESS, CANNOT_COMPLETE}

    def click(self, element: Element, how: str, cancel: CancelToken) -> None:
        cancel.check()
        if how == "left" and "click" in element.actions and self._press(element, "AXPress"):
            return
        if how == "right" and self._press(element, "AXShowMenu"):  # the context menu, without the mouse
            return
        if how == "left" and "set" in element.actions:
            self.fw.ax.AXUIElementSetAttributeValue(element.handle.ref, "AXFocused", True)
            return
        window = self._bring_to_front()
        fresh = self.refresh(element)  # the window may have moved when it came forward
        if fresh is None or fresh.rect is None or fresh.rect.area == 0:
            raise PlatformError("that element is not visible")
        x, y = fresh.rect.center
        self._hit(element.handle.ref, x, y, window.pid)
        self._mouse().click(x, y, how, cancel, self._guard(window.pid))

    def _hit(self, ref: Any, x: int, y: int, pid: int) -> None:
        if not self.reader.lands_on(ref, x, y, pid):
            raise PlatformError("something else lies over that element now, so I did not click")

    def _still_there(self, x: int, y: int, pid: int) -> None:
        if self._checked and self._checked[:2] == (x, y):
            return self._hit(self._checked[2], x, y, pid)
        ref = self.reader.at(x, y)
        if ref is None or self.reader.pid(ref) != pid:
            raise PlatformError("another app lies over that place, or nothing can be read there, so I did not click")

    def _mouse(self) -> Input:
        if self._input is None:
            raise PlatformError("the macOS backend has not started")
        return self._input

    def set_text(self, element: Element, text: str, cancel: CancelToken) -> None:
        cancel.check()
        ax, ref = self.fw.ax, element.handle.ref
        ax.AXUIElementSetAttributeValue(ref, "AXFocused", True)
        ax.AXUIElementSetAttributeValue(ref, "AXValue", text)
        if self.read_text(element).strip() == text.strip():
            return
        focused = self.reader.get(ax.AXUIElementCreateApplication(self._bring_to_front().pid), "AXFocusedUIElement")
        if focused is None or not self.reader.same(focused, ref):
            raise PlatformError("that field would not take the focus")
        self.press("cmd+a", 1, cancel)
        if text:
            self.type_text(text, cancel)
        else:
            self.press("delete", 1, cancel)

    def type_text(self, text: str, cancel: CancelToken) -> None:
        pid = self._bring_to_front().pid
        self._mouse().type_text(text, cancel, self._guard(pid))

    def press(self, keys: str, times: int, cancel: CancelToken) -> None:
        pid = self._bring_to_front().pid
        self._mouse().press(keys, times, cancel, self._own.marking(keys, self._guard(pid)))

    def scroll(self, direction: str, amount: int, element: Element | None, cancel: CancelToken) -> None:
        window = self._bring_to_front()
        rect: Rect | None = (element.rect if element else None) or window.rect
        if rect is None:
            raise PlatformError("the window is not visible")
        self._mouse().wheel(*rect.center, direction, amount, cancel, self._guard(window.pid))

    def click_at(self, x: int, y: int, how: str, cancel: CancelToken) -> None:
        """Lands only on the app in front: on the element that element_at found at this very place, when it was
        asked, else at least on something of that app."""
        window = self._bring_to_front()
        cancel.check()
        self._still_there(x, y, window.pid)
        self._mouse().click(x, y, how, cancel, self._guard(window.pid))

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken) -> None:
        window = self._bring_to_front()
        self._still_there(x, y, window.pid)
        self._mouse().drag(x, y, to_x, to_y, cancel, self._guard(window.pid))

    # ----------------------------------------------------------------- apps

    def _installed(self) -> dict[str, Path]:
        """Apps one folder deep, as the Finder shows them. Not deeper: the bundles hold thousands of folders."""
        if self._apps is None:
            found = [p for folder in (*APP_FOLDERS, Path.home() / "Applications") for p in folder.glob("*.app")]
            found += [p for folder in APP_FOLDERS[:1] for p in folder.glob("*/*.app")]
            found += [p for p in MORE_APPS if p.exists()]
            self._apps = {normalise(p.stem): p for p in found}
        return self._apps

    def _find_app(self, name: str) -> Path | None:
        apps = self._installed()
        return apps.get(closest(normalise(name), apps))

    def has_app(self, name: str) -> bool:
        return self._find_app(name) is not None

    def open_app(self, name: str) -> None:
        app = self._find_app(name)
        if app is None:
            raise PlatformError(f"there is no installed app called {name}")
        try:
            subprocess.run(["open", "-a", str(app)], check=True, timeout=10, capture_output=True)
        except (OSError, subprocess.SubprocessError) as exc:
            raise PlatformError(f"macOS could not open {app.stem}") from exc
