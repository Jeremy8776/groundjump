"""The Windows backend: joins UI Automation, SendInput, windows and the Start menu.

Which window is the target? The one in front, unless that is Groundjump itself or the
terminal it was started from, in which case the app window that was in front last. With `pin`, only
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
from . import aim, focus, keyboard, launch, layout, win32
from .apps import StartMenu
from .idle import Idle
from .watch import ChangeWatch, Delivery

if TYPE_CHECKING:
    from PIL.Image import Image

MAX_ELEMENTS = 250
SHORTCUTS = {
    "undo": "ctrl+z", "redo": "ctrl+y", "copy": "ctrl+c", "paste": "ctrl+v", "select_all": "ctrl+a", "save": "ctrl+s",
    "back": "alt+left", "new_tab": "ctrl+t", "next_tab": "ctrl+tab",
    "previous_tab": "ctrl+shift+tab", "close_tab": "ctrl+w", "reopen_tab": "ctrl+shift+t", "new_window": "ctrl+n", "reload": "f5",
    "forward": "alt+right", "zoom_in": "ctrl+plus", "zoom_out": "ctrl+-", "zoom_reset": "ctrl+0", "close_window": "alt+f4", "desktop": "win+d",
    "volume_up": "volumeup", "volume_down": "volumedown", "mute": "volumemute", "play_pause": "playpause", "next_track": "nexttrack",
    "previous_track": "previoustrack",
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
        self._idle = Idle()
        self._checked_at: tuple[tuple[int, int] | None, Element | None] = (None, None)
        self.watcher: ChangeWatch | None = None

    def start(self) -> None:
        win32.make_dpi_aware()
        sys.coinit_flags = 0  # type: ignore[attr-defined]  # multithreaded COM, read by comtypes
        import comtypes

        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        from .tree import TreeCache
        from .uia import Uia

        self.uia = Uia()
        self.watcher = None
        self.tree: TreeCache | None = None
        self._mark = 0
        try:
            self.watcher = ChangeWatch(lambda pid: pid in self.own_pids or self._is_ours_pid(pid), self._is_ours)
            self.tree = TreeCache(self.uia, self.watcher)
            if self.pin:
                self.watcher.follow(self.pin, pinned=True)
        except OSError:
            self.watcher = None  # changed() then says it cannot tell, and every snapshot reads in full
        if not self.pin:
            self.menu.load()

    def close(self) -> None:
        if getattr(self, "tree", None):
            self.tree.close()
        if getattr(self, "watcher", None):
            self.watcher.close()
            self.watcher = self.tree = None
        self.uia = None
        import comtypes

        comtypes.CoUninitialize()

    def use_terminal_as_host(self) -> None:
        """Call at startup, while the terminal the user typed the command in is still in front."""
        self.host = win32.root(win32.foreground())

    def last_input(self) -> float | None:
        return self._idle.last_input()

    def pointer(self) -> tuple[int, int, int] | None:
        return keyboard.pointer()

    def hotkeys(self) -> Hotkeys:
        from .hotkeys import WindowsHotkeys

        return WindowsHotkeys(lambda: time.monotonic() < self._esc_until)

    # -------------------------------------------------------------- windows

    def _is_ours(self, hwnd: int) -> bool:
        return hwnd == self.host or win32.pid_of(hwnd) in self.own_pids

    def _is_ours_pid(self, pid: int) -> bool:
        return bool(self.host) and pid == win32.pid_of(self.host)

    # ------------------------------------------------------------- changes

    def watch(self) -> None:
        if not self.watcher:
            return
        try:
            hwnd = self._target()
            if hwnd:
                self.watcher.follow(hwnd, pinned=bool(self.pin))
        except OSError:
            pass
        self._mark = self.watcher.mark()

    def changed(self, seconds: float, cancel: CancelToken) -> bool | None:
        if not self.watcher:
            return None
        return self.watcher.wait(self._mark, seconds, cancel)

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
        apps = [h for h in win32.top_level() if win32.is_app_window(h) and not self._is_ours(h)]
        # Front to back is the order they were used in, but Windows puts those kept on top before all others. So
        # one of these only counts when it was seen in front last.
        last = next((h for h in self.watcher.fronts if h in apps), 0) if self.watcher else 0
        return next((h for h in apps if h == last or not win32.is_topmost(h)), apps[0] if apps else 0)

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
        pids, found = win32.drawn_by(hwnd), []
        for other in win32.top_level():
            if other == hwnd or len(found) == 3:
                break
            if win32.pid_of(other) not in pids or not win32.user32.IsWindowVisible(other):
                continue
            menu = win32.class_of(other) == win32.MENU_CLASS and win32.pid_of(other) == win32.pid_of(hwnd)
            if menu or win32.root(win32.owner(other)) == hwnd:
                found.append(other)
        return found

    def _bring_to_front(self) -> int:
        """Keyboard and mouse input goes to whatever is in front, so make sure and check."""
        hwnd = self._target()
        if not hwnd:
            raise PlatformError("there is no window to act on")
        focus.switch(hwnd)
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
        if self.tree:
            self.watcher.follow(hwnd, pinned=bool(self.pin))
        elements, truncated = self._read(hwnd, self.tree.elements if self.tree else self.uia.window_elements)
        return Snapshot(win32.describe(hwnd), elements, self._windows(), truncated, self.screens())

    def snapshot_of(self, window: Window) -> Snapshot | None:
        """Read in full, and not through the tree: that one belongs to the window in front."""
        hwnd = window.id
        if not win32.user32.IsWindow(hwnd) or (window.pid and win32.pid_of(hwnd) != window.pid):
            return Snapshot(None, [])
        if self._is_ours(hwnd) or not win32.is_app_window(hwnd):  # minimised, hidden, or on another desktop
            return None
        elements, truncated = self._read(hwnd, self.uia.window_elements)
        return Snapshot(win32.describe(hwnd), elements, truncated=truncated)

    def _read(self, hwnd: int, whole: Callable[[int, int, int], tuple[list[Element], bool]]) -> tuple[list[Element], bool]:
        """The window and its open menus. `whole` reads the window itself."""
        elements: list[Element] = []
        truncated = False
        for handle in [*self._popups(hwnd), hwnd]:
            read = whole if handle == hwnd else self.uia.window_elements
            found, cut = read(handle, len(elements) + 1, MAX_ELEMENTS - len(elements))
            elements += [replace(e, id=len(elements) + i) for i, e in enumerate(found, 1)]
            truncated |= cut
            if len(elements) >= MAX_ELEMENTS:
                break
        return elements, truncated

    def refresh(self, element: Element) -> Element | None:
        return self.uia.refresh(element)

    def focused(self) -> Element | None:
        hwnd = self._bring_to_front()
        return self._if_in(hwnd, self.uia.focused())

    def element_at(self, x: int, y: int) -> Element | None:
        element = self._if_in(self._bring_to_front(), self.uia.at_point(x, y))
        self._checked_at = ((x, y), element)  # a click at this place must land on this element
        return element

    def _if_in(self, hwnd: int, found: tuple[Element, int] | None) -> Element | None:
        """The element, when it belongs to the target: to its process, or else to this very window, because
        Settings and apps with a web view show what another process draws. What only lies over it is refused."""
        if found and (found[1] == win32.pid_of(hwnd) or self.uia.window_of(found[0].handle) == win32.root(hwnd)):
            return found[0]
        return None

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
        if how == "left" and self.uia.press(element, self._delivered()):
            return
        hwnd = self._bring_to_front()
        guard = self._guard(hwnd)
        fresh = self.uia.refresh(element)  # the window may have moved when it came forward
        if fresh is None or fresh.rect is None or fresh.rect.area == 0:
            raise PlatformError("that element is not visible")
        pid = win32.pid_of(hwnd)
        seen = aim.visible(fresh.rect, win32.rect_of(hwnd), win32.desktop())
        spot = next((p for p in aim.places(seen) if self._lands_on(fresh, *p, pid)), None) if seen else None
        if spot is None:
            raise PlatformError("that element is hidden behind something else, so I did not click")

        def still_there() -> None:  # right before the button goes down: a menu or toast may have come up
            if not self._lands_on(fresh, *spot, pid):
                raise PlatformError("something came up over that element, so I did not click")

        keyboard.click(*spot, how, cancel, guard, still_there)

    def _lands_on(self, element: Element, x: int, y: int, pid: int) -> bool:
        return win32.pid_of(win32.window_at(x, y)) == pid and self.uia.covers(element.handle, x, y)

    def _delivered(self) -> Delivery | None:
        """Proof that the target app took a press. None when changes cannot be seen."""
        if not self.watcher:
            return None
        if hwnd := self._target():
            self.watcher.follow(hwnd, pinned=bool(self.pin))
        return self.watcher.delivery()

    def set_text(self, element: Element, text: str, cancel: CancelToken) -> None:
        cancel.check()
        if element.role == "combobox" and self.uia.choose(element, text):
            return
        if self.uia.slide(element, text):
            return
        self.uia.focus(element)
        if self.uia.set_value(element, text):
            return
        guard = self._guard(self._bring_to_front())
        self.uia.focus(element)
        if not self.uia.is_focused(element):
            if self.uia.holds(element, text):
                return  # it took the text after all, only later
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
        """Lands only on the app checked at this place: on the element that element_at found there, when
        it was asked about this very place, else at least on a window of the target app."""
        hwnd = self._bring_to_front()
        pid = win32.pid_of(hwnd)
        place, checked = self._checked_at
        element = checked if place == (x, y) else None

        def still_there() -> None:
            if win32.pid_of(win32.window_at(x, y)) != pid:
                raise PlatformError("another window lies over that place, so I did not click")
            if element is None or self.uia.covers(element.handle, x, y):
                return
            if not aim.redrawn(element, self._if_in(hwnd, self.uia.at_point(x, y))):
                raise PlatformError("something came up over that place, so I did not click")

        keyboard.click(x, y, how, cancel, self._guard(hwnd), still_there)

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken) -> None:
        hwnd = self._bring_to_front()
        self._uncovered(hwnd, (x, y))
        keyboard.drag(x, y, to_x, to_y, cancel, self._guard(hwnd))

    def paint(self, strokes: list[list[tuple[int, int]]], cancel: CancelToken) -> None:
        hwnd = self._bring_to_front()
        self._uncovered(hwnd, *(stroke[0] for stroke in strokes if stroke))
        keyboard.paint(strokes, cancel, self._guard(hwnd))

    def _uncovered(self, hwnd: int, *places: tuple[int, int]) -> None:
        """Where the button goes down, a window that stays on top may lie over the one in front."""
        pid = win32.pid_of(hwnd)
        if any(win32.pid_of(win32.window_at(x, y)) != pid for x, y in places):
            raise PlatformError("another window lies over that place, so I did not touch it")

    # ----------------------------------------------------------------- apps

    def focus_window(self, window: Window) -> None:
        if self.pin and win32.pid_of(window.id) != win32.pid_of(self.pin):
            raise PlatformError("I am limited to one window in this session")
        if not win32.user32.IsWindow(window.id):
            raise PlatformError("that window has gone")
        focus.switch(window.id)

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
        launch.launch(lambda: self.menu.launch(app[1]), app[0], launch.windows_of(*app), self._is_ours)

    def open_url(self, url: str) -> None:
        if self.pin:
            raise PlatformError("I am limited to one window in this session")
        launch.launch(lambda: os.startfile(url), "the browser", launch.browsers(), self._is_ours)
