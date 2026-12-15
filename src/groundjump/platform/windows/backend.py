"""The Windows backend: joins UI Automation, SendInput, windows and the Start menu.

Which window is the target? The one in front, unless that is Groundjump itself or the
terminal it was started from, in which case the next app window behind it. With `pin`, only
that window and other windows of the same process can ever be read or touched.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from ...core.cancel import CancelToken
from ...core.elements import Element, Rect, Snapshot, Window
from ...core.screens import Screen
from ..base import Hotkeys, Platform, PlatformCaps, PlatformError, Shot, Sight
from . import keyboard, layout, win32
from .apps import StartMenu

if TYPE_CHECKING:
    from PIL.Image import Image

MAX_ELEMENTS = 250
SHORTCUTS = {
    "undo": "ctrl+z", "redo": "ctrl+y", "copy": "ctrl+c", "paste": "ctrl+v", "select_all": "ctrl+a", "save": "ctrl+s",
    "back": "alt+left", "new_tab": "ctrl+t", "next_tab": "ctrl+tab",
}  # fmt: skip


class WindowsPlatform(Platform):
    def __init__(self, *, pin: int = 0) -> None:
        limit = "You can only use this one window. Opening apps, websites or other windows is impossible: if the order needs that, say so in \"done\"."
        super().__init__(PlatformCaps("Windows", tested=True, drawing=True, painting=True, notes=limit if pin else ""), SHORTCUTS)
        self.pin = pin
        self.own_pids = {os.getpid()}
        self.host = 0  # the terminal window Groundjump was started from
        self.menu = StartMenu()
        self._esc_until = 0.0

    def start(self) -> None:
        win32.make_dpi_aware()
        sys.coinit_flags = 0  # type: ignore[attr-defined]  # multithreaded COM, read by comtypes
        import comtypes

        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        from .uia import Uia

        self.uia = Uia()
        if not self.pin:
            self.menu.load()

    def close(self) -> None:
        self.uia = None
        import comtypes

        comtypes.CoUninitialize()

    def use_terminal_as_host(self) -> None:
        """Call at startup, while the terminal the user typed the command in is still in front."""
        self.host = win32.root(win32.foreground())

    def pointer(self) -> tuple[int, int, int] | None:
        return keyboard.pointer()

    def hotkeys(self) -> Hotkeys:
        from .hotkeys import WindowsHotkeys

        return WindowsHotkeys(lambda: time.monotonic() < self._esc_until)

    # -------------------------------------------------------------- windows

    def _is_ours(self, hwnd: int) -> bool:
        return hwnd == self.host or win32.pid_of(hwnd) in self.own_pids

    def _target(self) -> int:
        front = win32.root(win32.foreground())
        if self.pin:
            if not win32.user32.IsWindow(self.pin):
                return 0
            if front and win32.pid_of(front) == win32.pid_of(self.pin):
                return front
            return win32.user32.GetLastActivePopup(self.pin) or self.pin
        if front and not self._is_ours(front) and win32.is_app_window(front):
            return front
        return next((h for h in win32.top_level() if win32.is_app_window(h) and not self._is_ours(h)), 0)

    def current_window(self) -> Window | None:
        hwnd = self._target()
        return win32.describe(hwnd) if hwnd else None

    def _windows(self) -> list[Window]:
        if self.pin:
            mine = win32.pid_of(self.pin)
            handles = [h for h in win32.top_level() if win32.pid_of(h) == mine]
        else:
            handles = win32.top_level()
        return [win32.describe(h) for h in handles if win32.is_app_window(h, minimised=True) and not self._is_ours(h)][:20]

    def _popups(self, hwnd: int) -> list[int]:
        """Open menus and drop-down lists live in windows of their own, in front of the main one."""
        pid, found = win32.pid_of(hwnd), []
        for other in win32.top_level():
            if other == hwnd or len(found) == 3:
                break
            if win32.pid_of(other) != pid or not win32.user32.IsWindowVisible(other):
                continue
            if win32.class_of(other) == win32.MENU_CLASS or win32.owner(other) == hwnd:
                found.append(other)
        return found

    def _bring_to_front(self) -> int:
        """Keyboard and mouse input goes to whatever is in front, so make sure and check."""
        hwnd = self._target()
        if not hwnd:
            raise PlatformError("there is no window to act on")
        if win32.root(win32.foreground()) != win32.root(hwnd):
            win32.bring_to_front(hwnd)
            deadline = time.monotonic() + 0.5
            while win32.root(win32.foreground()) != win32.root(hwnd):
                if time.monotonic() > deadline:
                    raise PlatformError("Windows did not let me bring that window to the front")
                time.sleep(0.01)
        if win32.is_elevated(win32.pid_of(hwnd)) and not win32.is_elevated():
            raise PlatformError("that app runs as administrator, so Windows blocks my input to it")
        return hwnd

    def _guard(self, hwnd: int):
        pid = win32.pid_of(hwnd)

        def check() -> None:
            if win32.pid_of(win32.foreground()) != pid:
                raise PlatformError("another window came to the front, so I stopped")

        return check

    # -------------------------------------------------------------- looking

    def snapshot(self) -> Snapshot:
        hwnd = self._target()
        if not hwnd:
            return Snapshot(None, [], self._windows(), screens=self.screens())
        elements: list[Element] = []
        truncated = False
        for handle in [*self._popups(hwnd), hwnd]:
            found, cut = self.uia.window_elements(handle, len(elements) + 1, MAX_ELEMENTS - len(elements))
            elements += [replace(e, id=len(elements) + i) for i, e in enumerate(found, 1)]
            truncated |= cut
            if len(elements) >= MAX_ELEMENTS:
                break
        return Snapshot(win32.describe(hwnd), elements, self._windows(), truncated, self.screens())

    def refresh(self, element: Element) -> Element | None:
        return self.uia.refresh(element)

    def focused(self) -> Element | None:
        pid = win32.pid_of(self._bring_to_front())
        found = self.uia.focused()
        return found[0] if found and found[1] == pid else None

    def element_at(self, x: int, y: int) -> Element | None:
        pid = win32.pid_of(self._bring_to_front())
        found = self.uia.at_point(x, y)
        return found[0] if found and found[1] == pid else None

    def read_text(self, element: Element) -> str:
        return self.uia.text(element)

    def capture(self) -> Shot:
        rect = win32.rect_of(self._bring_to_front())
        if rect.area == 0:
            raise PlatformError("the window is not visible")
        return Shot(self._picture(rect), rect)

    def _picture(self, rect: Rect) -> Image:
        import mss
        from PIL import Image

        with mss.MSS() as screen, self.without_overlay():
            raw = screen.grab({"left": rect.x, "top": rect.y, "width": rect.w, "height": rect.h})
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    def screens(self) -> list[Screen]:
        return layout.screens()

    def sight(self, screen: Screen) -> Sight | None:
        """With `pin` only that window is looked at, as everywhere else."""
        area = screen.work
        if self.pin:
            hwnd = self._target()
            area = win32.rect_of(hwnd).shared(area) if hwnd and not win32.user32.IsIconic(hwnd) else None
            if area is None:
                return None
        # the terminal is left out of snapshots, but the user does read it
        shown = [h for h in win32.top_level() if win32.is_app_window(h)]
        return Sight(self._picture(area), area, [win32.rect_of(h) for h in shown])

    # --------------------------------------------------------------- acting

    def click(self, element: Element, how: str, cancel: CancelToken) -> None:
        cancel.check()
        if how == "left" and self.uia.press(element):
            return
        guard = self._guard(self._bring_to_front())
        fresh = self.uia.refresh(element)  # the window may have moved when it came forward
        if fresh is None or fresh.rect is None or fresh.rect.area == 0:
            raise PlatformError("that element is not visible")
        keyboard.click(*fresh.rect.center, how, cancel, guard)

    def set_text(self, element: Element, text: str, cancel: CancelToken) -> None:
        cancel.check()
        if element.role == "combobox" and self.uia.choose(element, text):
            return
        self.uia.focus(element)
        if self.uia.set_value(element, text):
            return
        guard = self._guard(self._bring_to_front())
        self.uia.focus(element)
        if not self.uia.is_focused(element):
            raise PlatformError("that field would not take the focus")
        keyboard.press("ctrl+a", 1, cancel, guard)
        if text:
            keyboard.type_text(text, cancel, guard)
        else:
            keyboard.press("delete", 1, cancel, guard)

    def type_text(self, text: str, cancel: CancelToken) -> None:
        keyboard.type_text(text, cancel, self._guard(self._bring_to_front()))
        self._wait_until_typed(text, cancel)

    def _wait_until_typed(self, text: str, cancel: CancelToken) -> None:
        """Keystrokes wait in a queue. Without this, a following "press Send" could overtake
        them and send half a message."""
        ending = "".join(text.split())[-12:]
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            cancel.sleep(0.02)
            found = self.uia.focused()
            if not found or "set" not in found[0].actions:
                cancel.sleep(0.05)
                return
            try:
                if ending in "".join(self.uia.text(found[0]).split()):
                    return
            except PlatformError:
                return  # the app has put another field there. The text was typed, and typing it again would double it

    def press(self, keys: str, times: int, cancel: CancelToken) -> None:
        guard = self._guard(self._bring_to_front())
        if keys.casefold() in {"esc", "escape"}:
            self._esc_until = time.monotonic() + 0.2
        keyboard.press(keys, times, cancel, guard)
        cancel.sleep(0.03)  # let the app take the key before anything else happens

    def scroll(self, direction: str, amount: int, element: Element | None, cancel: CancelToken) -> None:
        cancel.check()
        hwnd = self._target()
        if self.uia.scroll(hwnd, element, direction, amount):
            return
        hwnd = self._bring_to_front()
        rect: Rect = element.rect if element and element.rect else win32.rect_of(hwnd)
        keyboard.wheel(*rect.center, direction, amount, cancel, self._guard(hwnd))

    def click_at(self, x: int, y: int, how: str, cancel: CancelToken) -> None:
        keyboard.click(x, y, how, cancel, self._guard(self._bring_to_front()))

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken) -> None:
        keyboard.drag(x, y, to_x, to_y, cancel, self._guard(self._bring_to_front()))

    def paint(self, strokes: list[list[tuple[int, int]]], cancel: CancelToken) -> None:
        keyboard.paint(strokes, cancel, self._guard(self._bring_to_front()))

    # ----------------------------------------------------------------- apps

    def focus_window(self, window: Window) -> None:
        if self.pin and win32.pid_of(window.id) != win32.pid_of(self.pin):
            raise PlatformError("I am limited to one window in this session")
        if not win32.user32.IsWindow(window.id) or not win32.bring_to_front(window.id):
            raise PlatformError("Windows did not let me switch to that window")

    def arrange_window(self, window: Window, place: str, screen: Screen | None = None) -> None:
        if self.pin and win32.pid_of(window.id) != win32.pid_of(self.pin):
            raise PlatformError("I am limited to one window in this session")
        if not win32.user32.IsWindow(window.id):
            raise PlatformError("that window has gone")
        layout.arrange(window.id, place, screen)

    def has_app(self, name: str) -> bool:
        return not self.pin and self.menu.knows(name)

    def open_app(self, name: str) -> None:
        if self.pin:
            raise PlatformError("I am limited to one window in this session")
        app = self.menu.find(name)
        if app is None:
            raise PlatformError(f"there is no installed app called {name}")
        self._launch(lambda: self.menu.launch(app[1]), app[0])

    def open_url(self, url: str) -> None:
        if self.pin:
            raise PlatformError("I am limited to one window in this session")
        self._launch(lambda: os.startfile(url), "the browser")

    def _launch(self, start: Callable[[], None], name: str) -> None:
        """Start something and wait for its window. One that is open already only comes to the
        front, or changes its title when Windows keeps it behind."""
        before = {h: win32.describe(h).title for h in win32.top_level()}
        front = win32.foreground()
        try:
            start()
        except OSError as exc:
            raise PlatformError(f"could not open {name}: {exc}") from exc
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            now = win32.foreground()
            if now != front and win32.is_app_window(now) and not self._is_ours(now):
                return
            if now and not self._is_ours(now) and win32.describe(now).title != before.get(now):
                return
            new = [h for h in win32.top_level() if win32.describe(h).title != before.get(h) and win32.is_app_window(h) and not self._is_ours(h)]
            if new and win32.bring_to_front(new[0]):
                return
            time.sleep(0.05)
        raise PlatformError(f"{name} did not open a window")
