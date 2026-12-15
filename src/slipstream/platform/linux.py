"""Linux backend: AT-SPI for the element tree, xdotool for input (X11).

UNTESTED: written without a Linux desktop to run it on. On Wayland, reading and pressing
elements through AT-SPI should work, but typing, scrolling and clicks by position will not.
Needs the system packages python3-gi, gir1.2-atspi-2.0 and xdotool, and a virtual environment
that can see system packages.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import Any

from ..core.cancel import CancelToken
from ..core.elements import Element, Rect, Snapshot, Window
from ..core.matching import normalise, score
from .base import Hotkeys, Platform, PlatformCaps, PlatformError, Shot

ROLES = {
    "push button": "button", "button": "button", "toggle button": "button", "check box": "checkbox",
    "radio button": "radiobutton", "entry": "edit", "password text": "edit", "text": "document",
    "document text": "document", "combo box": "combobox", "link": "link", "menu item": "menuitem", "menu": "menuitem",
    "check menu item": "menuitem", "list item": "listitem", "tree item": "treeitem", "page tab": "tab",
    "table cell": "dataitem", "label": "text", "static": "text", "heading": "text", "paragraph": "text",
    "image": "image", "icon": "image", "slider": "slider", "spin button": "spinner",
}  # fmt: skip
XKEYS = {
    "enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab", "space": "space",
    "backspace": "BackSpace", "delete": "Delete", "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right", "win": "super", "cmd": "super", "control": "ctrl",
    **{f"f{n}": f"F{n}" for n in range(1, 13)},
}  # fmt: skip
SHORTCUTS = {
    "undo": "ctrl+z", "redo": "ctrl+shift+z", "copy": "ctrl+c", "paste": "ctrl+v", "select_all": "ctrl+a",
    "save": "ctrl+s", "back": "alt+left", "new_tab": "ctrl+t", "next_tab": "ctrl+tab",
}  # fmt: skip
SCROLL_BUTTONS = {"up": "4", "top": "4", "down": "5", "bottom": "5", "left": "6", "right": "7"}
MAX_ELEMENTS, MAX_VISITS = 250, 3000


class LinuxPlatform(Platform):
    def __init__(self) -> None:
        super().__init__(PlatformCaps("Linux", tested=False), SHORTCUTS)
        self.own_pids = {os.getpid()}
        self.host_pid = 0
        self._esc_until = 0.0

    def start(self) -> None:
        try:
            import gi

            gi.require_version("Atspi", "2.0")
            from gi.repository import Atspi
        except (ImportError, ValueError) as exc:
            raise PlatformError("install python3-gi and gir1.2-atspi-2.0, and use system site packages") from exc
        self.atspi = Atspi
        Atspi.init()
        Atspi.set_timeout(2000, 5000)

    def use_terminal_as_host(self) -> None:
        self.host_pid = self._front_pid()

    def hotkeys(self) -> Hotkeys:
        from .pynput_hotkeys import PynputHotkeys

        return PynputHotkeys(lambda: time.monotonic() < self._esc_until)

    def _xdo(self, *arguments: str) -> str:
        if not shutil.which("xdotool"):
            raise PlatformError("install xdotool so I can type and click")
        done = subprocess.run(["xdotool", *arguments], capture_output=True, text=True, timeout=10, check=False)
        if done.returncode != 0:
            raise PlatformError(f"xdotool failed: {done.stderr.strip()[:120]}")
        return done.stdout.strip()

    def _front_pid(self) -> int:
        try:
            return int(self._xdo("getactivewindow", "getwindowpid") or 0)
        except (PlatformError, ValueError):
            return 0

    # -------------------------------------------------------------- windows

    def _frames(self) -> list[tuple[Window, Any, bool]]:
        """(window, handle, is in front) for every visible app window."""
        desktop, found = self.atspi.get_desktop(0), []
        for i in range(desktop.get_child_count()):
            app = desktop.get_child_at_index(i)
            if app is None or app.get_process_id() in self.own_pids | {self.host_pid}:
                continue
            for j in range(app.get_child_count()):
                frame = app.get_child_at_index(j)
                if frame is None:
                    continue
                states = frame.get_state_set()
                if not states.contains(self.atspi.StateType.SHOWING):
                    continue
                pid, name = app.get_process_id(), (app.get_name() or "").casefold()
                window = Window(hash((pid, j)), frame.get_name() or name, name, pid, self._rect(frame))
                found.append((window, frame, states.contains(self.atspi.StateType.ACTIVE)))
        return sorted(found, key=lambda item: not item[2])

    def current_window(self) -> Window | None:
        frames = self._frames()
        return frames[0][0] if frames else None

    def _bring_to_front(self) -> Window:
        window = self.current_window()
        if not window:
            raise PlatformError("there is no window to act on")
        if self._front_pid() != window.pid:
            self.focus_window(window)
        return window

    def focus_window(self, window: Window) -> None:
        self._xdo("search", "--onlyvisible", "--pid", str(window.pid), "windowactivate", "--sync")
        if self._front_pid() != window.pid:
            raise PlatformError("the desktop did not let me bring that window to the front")

    # -------------------------------------------------------------- looking

    def snapshot(self) -> Snapshot:
        frames = self._frames()
        windows = [f[0] for f in frames[:20]]
        if not frames:
            return Snapshot(None, [], windows)
        window, root, _ = frames[0]
        elements: list[Element] = []
        stack, visits = [root], 0
        while stack and len(elements) < MAX_ELEMENTS and visits < MAX_VISITS:
            visits += 1
            handle = stack.pop()
            element = self._read(handle, len(elements) + 1)
            if element is None:
                continue
            if element.actions or (element.role == "text" and element.name):
                elements.append(element)
            children = [handle.get_child_at_index(i) for i in range(min(handle.get_child_count(), 500))]
            stack.extend(c for c in reversed(children) if c is not None)
        return Snapshot(window, elements, windows, truncated=bool(stack))

    def _rect(self, handle: Any) -> Rect | None:
        component = handle.get_component_iface()
        if component is None:
            return None
        box = component.get_extents(self.atspi.CoordType.SCREEN)
        return Rect(box.x, box.y, box.width, box.height)

    def _read(self, handle: Any, element_id: int) -> Element | None:
        kinds = self.atspi.StateType
        try:
            handle.clear_cache_single()
            states = handle.get_state_set()
            if states.contains(kinds.DEFUNCT) or not states.contains(kinds.SHOWING):
                return None
            raw_role = handle.get_role_name()
            role, password = ROLES.get(raw_role, "custom"), raw_role == "password text"
            action, editable = handle.get_action_iface(), handle.get_editable_text_iface()
            text = handle.get_text_iface()
            actions = {"click"} if action and action.get_n_actions() > 0 else set()
            actions |= {"set"} if editable and states.contains(kinds.EDITABLE) else set()
            value = "" if password or text is None else text.get_text(0, min(text.get_character_count(), 500))
            checkable = states.contains(kinds.CHECKABLE) or role in {"checkbox", "radiobutton"}
            return Element(
                id=element_id,
                role=role,
                name=" ".join((handle.get_name() or "").split()),
                value=value if "set" in actions else "",
                enabled=states.contains(kinds.SENSITIVE),
                focused=states.contains(kinds.FOCUSED),
                password=password,
                checked=states.contains(kinds.CHECKED) if checkable else None,
                selected=states.contains(kinds.SELECTED),
                rect=self._rect(handle),
                actions=frozenset(actions),
                hint=handle.get_description() or "",
                handle=handle,
            )
        except Exception:  # noqa: BLE001  (GLib.Error: the app or the element has gone)
            return None

    def refresh(self, element: Element) -> Element | None:
        return self._read(element.handle, element.id)

    def focused(self) -> Element | None:
        self._bring_to_front()
        return self.snapshot().focused

    def element_at(self, x: int, y: int) -> Element | None:
        self._bring_to_front()
        hits = [e for e in self.snapshot().elements if e.rect and e.rect.contains(Rect(x, y, 1, 1))]
        return min(hits, key=lambda e: e.rect.area) if hits else None

    def read_text(self, element: Element) -> str:
        text = None if element.password else element.handle.get_text_iface()
        return text.get_text(0, min(text.get_character_count(), 20_000)) if text else element.name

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
        if how == "left" and "set" in element.actions and element.handle.get_component_iface().grab_focus():
            return
        if how == "left" and "click" in element.actions and element.handle.get_action_iface().do_action(0):
            return
        if element.rect is None:
            raise PlatformError("that element is not visible")
        self.click_at(*element.rect.center, how, cancel)

    def set_text(self, element: Element, text: str, cancel: CancelToken) -> None:
        cancel.check()
        element.handle.get_component_iface().grab_focus()
        editable = element.handle.get_editable_text_iface()
        if editable and editable.set_text_contents(text):
            return
        self.press("ctrl+a", 1, cancel)
        self.type_text(text, cancel)

    def _guard(self, pid: int, cancel: CancelToken) -> None:
        cancel.check()
        if self._front_pid() != pid:
            raise PlatformError("another window came to the front, so I stopped")

    def type_text(self, text: str, cancel: CancelToken) -> None:
        pid = self._bring_to_front().pid
        for index, line in enumerate(text.split("\n")):
            if index:
                self.press("shift+enter", 1, cancel)
            for start in range(0, len(line), 20):
                self._guard(pid, cancel)
                self._xdo("type", "--clearmodifiers", "--delay", "2", "--", line[start : start + 20])

    def press(self, keys: str, times: int, cancel: CancelToken) -> None:
        pid = self._bring_to_front().pid
        chord = "+".join(XKEYS.get(k, k) for k in keys.casefold().replace(" ", "").split("+"))
        if chord == "Escape":
            self._esc_until = time.monotonic() + 0.3
        for _ in range(times):
            self._guard(pid, cancel)
            self._xdo("key", "--clearmodifiers", chord)

    def scroll(self, direction: str, amount: int, element: Element | None, cancel: CancelToken) -> None:
        window = self._bring_to_front()
        if rect := (element.rect if element else None) or window.rect:
            self._xdo("mousemove", str(rect.center[0]), str(rect.center[1]))
        for _ in range(60 if direction in {"top", "bottom"} else amount):
            self._guard(window.pid, cancel)
            self._xdo("click", SCROLL_BUTTONS[direction])

    def click_at(self, x: int, y: int, how: str, cancel: CancelToken) -> None:
        self._guard(self._bring_to_front().pid, cancel)
        button, repeat = ("3" if how == "right" else "1"), ("2" if how == "double" else "1")
        self._xdo("mousemove", str(x), str(y), "click", "--repeat", repeat, "--delay", "60", button)

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken) -> None:
        self._guard(self._bring_to_front().pid, cancel)
        self._xdo("mousemove", str(x), str(y), "mousedown", "1")
        try:
            cancel.sleep(0.05)
            self._xdo("mousemove", str(to_x), str(to_y))
            cancel.sleep(0.05)
        finally:
            self._xdo("mouseup", "1")

    # ----------------------------------------------------------------- apps

    def open_app(self, name: str) -> None:
        from gi.repository import Gio

        apps = {normalise(a.get_display_name()): a for a in Gio.AppInfo.get_all() if a.should_show()}
        wanted = normalise(name)
        best = max(apps, key=lambda known: score(wanted, known), default="")
        if score(wanted, best) < 0.8:
            raise PlatformError(f"there is no installed app called {name}")
        apps[best].launch([], None)
