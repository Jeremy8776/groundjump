"""Linux backend: AT-SPI over D-Bus for the elements, python-xlib (XTEST and EWMH) for input and windows.

Tested on X11 only, under Xvfb with Openbox and GTK 3 (tests/test_linux.py). Needs the system package
python3-gi in a virtual environment that can see system packages, and at-spi2-core.

Which window is the target? The one in front, unless that is Groundjump itself or the terminal it was
started from, in which case the next app window behind it.

On Wayland an app cannot see other windows or send input to them, so there Groundjump only reads elements,
presses them and fills in fields through AT-SPI. The window it works in is the one AT-SPI calls active.
"""

from __future__ import annotations

import os
import time
from typing import Any

from ..core.appnames import closest
from ..core.cancel import CancelToken
from ..core.elements import Element, Rect, Snapshot, Window
from ..core.matching import normalise
from ..core.screens import Screen
from .base import Hotkeys, KeyBindings, KeyHandlers, Platform, PlatformCaps, PlatformError, Shot
from .linux_bus import ACCESSIBLE, ACTIVE, DEFUNCT, SHOWING, Bus, Ref, has
from .linux_events import Watcher
from .linux_tree import Tree
from .linux_x11 import X11
from .pynput_hotkeys import OwnKeys, PynputHotkeys

SHORTCUTS = {
    "undo": "ctrl+z", "redo": "ctrl+shift+z", "copy": "ctrl+c", "paste": "ctrl+v", "select_all": "ctrl+a",
    "save": "ctrl+s", "back": "alt+left", "new_tab": "ctrl+t", "next_tab": "ctrl+tab",
    "previous_tab": "ctrl+shift+tab", "close_tab": "ctrl+w", "reopen_tab": "ctrl+shift+t", "new_window": "ctrl+n", "reload": "f5",
    "forward": "alt+right", "zoom_in": "ctrl+plus", "zoom_out": "ctrl+-", "zoom_reset": "ctrl+0", "close_window": "alt+f4",
}  # fmt: skip
AHEAD = 32  # characters typed that the app has not taken in yet
SLOW_APP_S = 2.0  # how long an app may take to read characters that are not on the keyboard
# shortcut: a fixed wait for apps that report nothing, so one that is slower still can lose such characters. Upgrade:
# paste them, once the clipboard can be put back as it was.
SILENT_APP_S = 0.3
WAYLAND_NOTE = (
    "On this Wayland desktop you can only press elements and fill in fields. Typing, keys, scrolling, clicking "
    'at a place and switching windows are impossible: if the order needs them, say so in "done".'
)


def on_wayland() -> bool:
    return os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))


class LinuxPlatform(Platform):
    def __init__(self) -> None:
        self.wayland = on_wayland()
        caps = PlatformCaps("Linux, Wayland" if self.wayland else "Linux", tested=not self.wayland,
                            notes=WAYLAND_NOTE if self.wayland else "")  # fmt: skip
        super().__init__(caps, SHORTCUTS)
        self.own_pids = {os.getpid()}
        self.host = 0  # the X window of the terminal Groundjump was started from
        self.x: X11 | None = None
        self._frames: dict[int, Ref] = {}  # X window -> its AT-SPI frame, checked before each use
        self._app = ""  # bus name of the target window's app, for `watch`
        self._own = OwnKeys()

    def start(self) -> None:
        self.bus = Bus()
        self.tree = Tree(self.bus)
        if not self.wayland and self.x is None:
            self.x = X11()
        self.watcher = Watcher(self.bus)
        self.watcher.start()

    def close(self) -> None:
        """Also after a start that failed halfway, so that its message is what the user sees."""
        if hasattr(self, "watcher"):
            self.watcher.close()
        if hasattr(self, "bus"):
            self.bus.close()
        if self.x:
            self.x.display.close()
            self.x = None

    def use_terminal_as_host(self) -> None:
        """Call at startup, while the terminal the user typed the command in is still in front."""
        if not self.wayland:
            try:
                self.x = self.x or X11()
                self.host = self.x.active()
            except PlatformError:
                pass  # start() says what is wrong

    def hotkeys(self) -> Hotkeys:
        if self.wayland:
            return _NoKeysOnWayland()
        return PynputHotkeys(self._own)

    def pointer(self) -> tuple[int, int, int] | None:
        return self.x.pointer() if self.x else None

    def _need_x(self, what: str) -> X11:
        if self.x is None:
            raise PlatformError(f"on Wayland I cannot {what}. I can only press elements and fill in fields")
        return self.x

    # -------------------------------------------------------------- windows

    def _is_ours(self, wid: int) -> bool:
        return wid == self.host or self._need_x("see windows").pid(wid) in self.own_pids

    def _describe(self, wid: int) -> Window:
        x = self._need_x("see windows")
        pid = x.pid(wid)
        try:
            with open(f"/proc/{pid}/comm", encoding="utf-8") as file:
                app = file.read().strip().casefold()
        except OSError:
            app = ""
        return Window(wid, x.title(wid), app, pid, x.frame(wid))

    def _target_id(self) -> int:
        x = self._need_x("see windows")
        front = x.active()
        if front and not self._is_ours(front) and x.is_app_window(front):
            return front
        return next((w for w in x.stacking() if x.is_app_window(w) and not self._is_ours(w)), 0)

    def _target(self) -> tuple[Window | None, Ref | None]:
        if self.x is None:
            return self._wayland_target()
        wid = self._target_id()
        if not wid:
            return None, None
        window = self._describe(wid)
        return window, self._frame(window)

    def _frame(self, window: Window, *, behind: bool = False) -> Ref | None:
        """The AT-SPI frame of an X window: same process, same title. None for apps without accessibility. `behind`: it is not
        in front, so nothing but its title tells it from the others of its app, and that has to be clear."""
        known = None if behind else self._frames.get(window.id)
        if known and self._frame_matches(known, window.title):
            return known
        apps = self.bus.apps()
        pids = self.bus.pids(apps)
        mine = [app for app in apps if pids[app.bus] == window.pid]
        frames = [frame for app in mine or apps for frame in self._children(app)]  # a sandbox may hide the real pid
        read = self._names_and_states(frames)
        showing = [(ref, name, states) for ref, (name, states) in zip(frames, read, strict=True) if states and has(states, SHOWING)]
        titled = [ref for ref, name, _ in showing if name == window.title]
        if behind:
            return titled[0] if len(titled) == 1 else None
        best = titled[0] if titled and (mine or len(titled) == 1) else None  # by title alone only when that is clear
        if best is None and len(mine) == 1:
            best = next((ref for ref, _, states in showing if has(states, ACTIVE)), None)
        if best:
            self._frames[window.id] = best
        return best

    def _children(self, ref: Ref) -> list[Ref]:
        try:
            return self.bus.children(ref)
        except self.bus.GLib.Error:
            return []

    def _names_and_states(self, refs: list[Ref]) -> list[tuple[str, list[int]]]:
        asked = [(ref, "org.freedesktop.DBus.Properties", "Get", self.bus.variant("(ss)", (ACCESSIBLE, "Name"))) for ref in refs]
        asked += [(ref, ACCESSIBLE, "GetState", None) for ref in refs]
        replies = self.bus.many(asked)
        names, states = replies[: len(refs)], replies[len(refs) :]
        return [
            (str(n[0]) if isinstance(n, tuple) else "", s[0] if isinstance(s, tuple) else [])
            for n, s in zip(names, states, strict=True)
        ]

    def _frame_matches(self, ref: Ref, title: str) -> bool:
        name, states = self._names_and_states([ref])[0]
        return bool(states) and not has(states, DEFUNCT) and has(states, SHOWING) and name == title

    def _wayland_target(self) -> tuple[Window | None, Ref | None]:
        """The frame that AT-SPI calls active, in an app that is not Groundjump."""
        apps = self.bus.apps()
        pids = self.bus.pids(apps)
        for app in apps:
            if pids[app.bus] in self.own_pids:
                continue
            frames = self._children(app)
            for ref, (name, states) in zip(frames, self._names_and_states(frames), strict=True):
                if states and has(states, ACTIVE) and has(states, SHOWING):
                    app_name = self._names_and_states([app])[0][0].casefold()
                    return Window(hash(ref) & 0x7FFFFFFF, name, app_name, pids[app.bus]), ref
        return None, None

    def _windows(self) -> list[Window]:
        if self.x is None:
            return []
        x = self.x
        shown = [w for w in x.stacking() if x.is_app_window(w, minimised=True) and not self._is_ours(w)]
        return [self._describe(w) for w in shown[:20]]

    def current_window(self) -> Window | None:
        return self._target()[0]

    def _bring_to_front(self) -> tuple[Window, Ref | None]:
        window, frame = self._target()
        if window is None:
            raise PlatformError("there is no window to act on")
        if self.x and self.x.active() != window.id and not self.x.activate(window.id):
            raise PlatformError("the desktop did not let me bring that window to the front")
        return window, frame

    def _guard(self, window: Window):
        x = self._need_x("type or click")

        def check() -> None:
            if x.has_keyboard(window.id):
                return
            front = x.active()  # a dialog of the same app may take the keys
            if front == window.id or x.pid(front) != window.pid or not x.has_keyboard(front):
                raise PlatformError("another window came to the front, so I stopped")

        return check

    def _aimed(self, x: int, y: int, window: Window | None = None):
        """For the mouse. The keyboard says which window is in front, but one that stays on top may lie over it."""
        window = window or self._bring_to_front()[0]
        keyboard, screen = self._guard(window), self._need_x("click")

        def check() -> None:
            keyboard()
            if not screen.reaches(x, y, window.id):
                raise PlatformError("another window lies over that place, so I did not click")

        return check

    def focus_window(self, window: Window) -> None:
        if not self._need_x("switch windows").activate(window.id):
            raise PlatformError("the desktop did not let me switch to that window")

    def arrange_window(self, window: Window, place: str, screen: Screen | None = None) -> None:
        from .linux_layout import arrange

        arrange(self._need_x("move windows"), window.id, place, screen)

    def screens(self) -> list[Screen]:
        from .linux_layout import screens

        return screens(self.x) if self.x else []

    # -------------------------------------------------------------- looking

    def snapshot(self) -> Snapshot:
        window, frame = self._target()
        windows, screens = self._windows(), self.screens()
        if window is None or frame is None:
            return Snapshot(window, [], windows, screens=screens)
        self._app = frame.bus
        elements, cut = self.tree.elements(frame, window.rect)
        return Snapshot(window, elements, windows, cut, screens)

    def snapshot_of(self, window: Window) -> Snapshot | None:
        if self.x is None:
            return None  # Wayland only tells which window is active
        if window.id not in self.x.stacking():
            return Snapshot(None, [])
        if not self.x.is_app_window(window.id):  # minimised
            return None
        now = self._describe(window.id)
        frame = self._frame(now, behind=window.id != self._target_id())
        if frame is None:
            return None
        elements, cut = self.tree.elements(frame, now.rect)
        return Snapshot(now, elements, truncated=cut)

    def refresh(self, element: Element) -> Element | None:
        return self.tree.refresh(element)

    def focused(self) -> Element | None:
        _, frame = self._bring_to_front()
        return self.tree.focused(frame) if frame else None

    def element_at(self, x: int, y: int) -> Element | None:
        _, frame = self._bring_to_front()
        return self.tree.at(frame, x, y) if frame else None

    def read_text(self, element: Element) -> str:
        return self.tree.text(element)

    def capture(self) -> Shot:
        import mss
        from PIL import Image

        self._need_x("take pictures of windows")
        rect = self._bring_to_front()[0].rect
        if rect is None or rect.area == 0:
            raise PlatformError("the window is not visible")
        with mss.MSS() as screen, self.without_overlay():
            raw = screen.grab({"left": rect.x, "top": rect.y, "width": rect.w, "height": rect.h})
        return Shot(Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX"), rect)

    # -------------------------------------------------- waiting for the screen

    def watch(self) -> None:
        self.watcher.watch(self._app)

    def changed(self, seconds: float, cancel: CancelToken) -> bool | None:
        return self.watcher.changed(seconds, cancel)

    # --------------------------------------------------------------- acting

    def click(self, element: Element, how: str, cancel: CancelToken) -> None:
        cancel.check()
        if how == "left" and "set" in element.actions and self.tree.focus(element):
            return  # pressing a field would be Enter in it
        if how == "left" and "set" not in element.actions and self.tree.press(element):
            return
        window, _ = self._bring_to_front()
        fresh = self.tree.refresh(element)  # the window may have moved when it came forward
        if fresh is None or fresh.rect is None:
            raise PlatformError("that element is not visible")
        self._need_x("click").click(*fresh.rect.center, how, cancel, self._aimed(*fresh.rect.center, window))

    def set_text(self, element: Element, text: str, cancel: CancelToken) -> None:
        cancel.check()
        self.tree.focus(element)
        if self.tree.set_text(element, text):
            return
        guard = self._guard(self._bring_to_front()[0])
        self.tree.focus(element)
        self._need_x("type").chord("ctrl+a", 1, cancel, guard)
        if text:
            self._type(text, cancel, guard, element.handle.bus)
        else:
            self._need_x("type").chord("delete", 1, cancel, guard)

    def type_text(self, text: str, cancel: CancelToken) -> None:
        window, frame = self._bring_to_front()
        if not self._type(text, cancel, self._guard(window), frame.bus if frame else "") and frame:
            self._wait_until_typed(frame, text, cancel)

    def _type(self, text: str, cancel: CancelToken, guard: Any, app: str) -> bool:
        """Keys must not outrun the app, or it goes on typing long after a stop. So while the app reports the
        text it takes in, at most AHEAD characters are on their way; an app that reports nothing gets a fixed
        pace. True when the app reported taking in all of it."""
        x = self._need_x("type")
        plain = "".join(c for c in text.replace("\r\n", "\n") if c >= " " or c in "\n\t")
        start, reported = self.watcher.count_typing(app) if app else 0, bool(app)

        def pace(sent: int) -> None:
            nonlocal reported
            if reported:
                reported = self.watcher.keep_pace(start + sent - AHEAD, cancel, 0.5)
            else:
                cancel.sleep(0.004)

        def taken(sent: int) -> None:
            nonlocal reported
            reported = reported and self.watcher.keep_pace(start + sent, cancel, SLOW_APP_S)
            if not reported:
                cancel.sleep(SILENT_APP_S)

        x.type_text(plain, cancel, guard, lambda: x.chord("shift+Return", 1, cancel, guard), pace, taken)
        typed = sum(1 for c in plain if c != "\n")
        return reported and self.watcher.keep_pace(start + typed, cancel, 0.6)

    def _wait_until_typed(self, frame: Ref, text: str, cancel: CancelToken) -> None:
        """Keys wait in a queue. Without this, a following "press Send" through AT-SPI could overtake them."""
        ending = "".join(text.split())[-12:]
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            found = self.tree.focused(frame)
            if not found or "set" not in found.actions or found.password:
                cancel.sleep(0.05)
                return
            if ending in "".join(self.tree.text(found).split()):
                return
            cancel.sleep(0.01)

    def press(self, keys: str, times: int, cancel: CancelToken) -> None:
        x = self._need_x("press keys")
        x.chord(keys, times, cancel, self._own.marking(keys, self._guard(self._bring_to_front()[0])))
        cancel.sleep(0.03)  # let the app take the key before anything else happens

    def scroll(self, direction: str, amount: int, element: Element | None, cancel: CancelToken) -> None:
        x = self._need_x("scroll")
        window, _ = self._bring_to_front()
        rect: Rect | None = (element.rect if element else None) or window.rect
        if rect is None:
            raise PlatformError("there is nothing visible to scroll")
        x.wheel(*rect.center, direction, amount, cancel, self._guard(window))

    def click_at(self, x: int, y: int, how: str, cancel: CancelToken) -> None:
        self._need_x("click at a place").click(x, y, how, cancel, self._aimed(x, y))

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken) -> None:
        self._need_x("drag").drag(x, y, to_x, to_y, cancel, self._aimed(x, y))

    # ----------------------------------------------------------------- apps

    def _apps(self) -> dict[str, Any]:
        from gi.repository import Gio

        return {normalise(a.get_display_name()): a for a in Gio.AppInfo.get_all() if a.should_show()}

    def has_app(self, name: str) -> bool:
        return bool(closest(normalise(name), self._apps()))

    def open_app(self, name: str) -> None:
        apps = self._apps()
        best = closest(normalise(name), apps)
        if not best:
            raise PlatformError(f"there is no installed app called {name}")
        apps[best].launch([], None)


class _NoKeysOnWayland(Hotkeys):
    """Wayland gives no app the keys pressed in other apps, so the stop key could not work. The contract says
    to refuse then. shortcut: no Wayland keys, until the GlobalShortcuts portal of xdg-desktop-portal is used."""

    def start(self, bindings: KeyBindings, handlers: KeyHandlers) -> list[str]:
        raise PlatformError("on Wayland I cannot see the stop key in other apps, so I will not start. Log in with X11")

    def close(self) -> None:
        pass
