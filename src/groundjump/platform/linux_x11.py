"""X11 through python-xlib, which pynput already brings: windows from EWMH, and keys and the mouse through
XTEST, so input looks like a real keyboard to every app. No process is started for any of it.

The Display is not thread safe, so every use goes through one lock. `pointer()` may come from any thread.
Characters that the keyboard layout lacks are put on spare key codes for the time of one `type_text`, then
the layout is put back. An app reads each key with the layout of the moment it gets round to it, so a spare key
is never emptied or used again before the app has taken in what was typed with it.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import Any

from ..core.cancel import CancelToken
from ..core.elements import Rect
from .base import PlatformError

Guard = Callable[[], None]
NAMES = {
    "enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab", "space": "space",
    "backspace": "BackSpace", "delete": "Delete", "del": "Delete", "insert": "Insert", "home": "Home", "end": "End",
    "pageup": "Prior", "pagedown": "Next", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "ctrl": "Control_L", "control": "Control_L", "alt": "Alt_L", "option": "Alt_L", "shift": "Shift_L",
    "win": "Super_L", "cmd": "Super_L", "super": "Super_L", "meta": "Super_L", "menu": "Menu", "capslock": "Caps_Lock",
    "printscreen": "Print", "+": "plus", "-": "minus", ",": "comma", ".": "period", "/": "slash",
    **{f"f{n}": f"F{n}" for n in range(1, 25)},
}  # fmt: skip
MODIFIERS = ("Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R", "Super_L", "Super_R")
SCROLL = {"up": 4, "top": 4, "down": 5, "bottom": 5, "left": 6, "right": 7}


class X11:
    def __init__(self) -> None:
        try:
            from Xlib import XK, X, display, error
            from Xlib.ext import xtest
        except ImportError as exc:
            raise PlatformError("python-xlib is missing: reinstall Groundjump") from exc
        try:
            self.display = display.Display()
        except (error.DisplayError, error.XauthError, OSError) as exc:
            raise PlatformError(f"I cannot reach the X display: {exc}") from exc
        if not self.display.has_extension("XTEST"):
            raise PlatformError("the X server has no XTEST, so I cannot type or click")
        self.X, self.XK, self.xtest, self.error = X, XK, xtest, error
        self.root = self.display.screen().root
        self.lock = threading.RLock()
        self._atoms: dict[str, int] = {}
        self._names: dict[int, str] = {}  # atom -> name
        self._own_moves = 0

    def atom(self, name: str) -> int:
        if name not in self._atoms:
            self._atoms[name] = self.display.intern_atom(name)
        return self._atoms[name]

    def window(self, wid: int) -> Any:
        return self.display.create_resource_object("window", wid)

    def prop(self, wid: int, name: str, kind: int = 0) -> list[Any] | None:
        with self.lock:
            try:
                found = self.window(wid).get_full_property(self.atom(name), kind or self.X.AnyPropertyType)
            except self.error.XError:
                return None
        return list(found.value) if found is not None else None

    # -------------------------------------------------------------- windows

    def active(self) -> int:
        found = self.prop(self.root.id, "_NET_ACTIVE_WINDOW")
        return int(found[0]) if found else 0

    def pid(self, wid: int) -> int:
        found = self.prop(wid, "_NET_WM_PID") if wid else None
        return int(found[0]) if found else 0

    def has_keyboard(self, wid: int) -> bool:
        """True when keys go to `wid` or a window inside it. The input focus is where keys really go, and it
        can move before the window manager updates _NET_ACTIVE_WINDOW."""
        with self.lock:
            try:
                focus = self.display.get_input_focus().focus
                here = focus if isinstance(focus, int) else focus.id
                for _ in range(8):
                    if here == wid:
                        return True
                    if here in (0, 1, self.root.id):  # None, PointerRoot, the desktop
                        return False
                    here = self.window(here).query_tree().parent.id
            except self.error.XError:
                return False
        return False

    def reaches(self, x: int, y: int, wid: int) -> bool:
        """Whether a click there would reach the app of window `wid`. The window manager wraps each app window in
        a frame of its own, so this goes down from the desktop. Popup menus name no process, but every window that
        one connection made has the same upper bits in its number."""
        with self.lock:
            own, pid = ~self.display.display.info.resource_id_mask, self.pid(wid)
            try:
                here: Any = self.root
                for _ in range(8):
                    here = here.translate_coords(self.root, x, y).child
                    if not here or isinstance(here, int):
                        return False
                    if here.id & own == wid & own or (pid and self.pid(here.id) == pid):
                        return True
            except self.error.XError:
                return False
        return False

    def stacking(self) -> list[int]:
        """Client windows, the one in front first."""
        found = self.prop(self.root.id, "_NET_CLIENT_LIST_STACKING") or self.prop(self.root.id, "_NET_CLIENT_LIST") or []
        return [int(w) for w in reversed(found)]

    def title(self, wid: int) -> str:
        with self.lock:
            try:
                found = self.window(wid).get_full_property(self.atom("_NET_WM_NAME"), self.atom("UTF8_STRING"))
                if found is not None:
                    return found.value.decode("utf-8", "replace") if isinstance(found.value, bytes) else str(found.value)
                name = self.window(wid).get_wm_name()
            except self.error.XError:
                return ""
        return name.decode("latin-1") if isinstance(name, bytes) else (name or "")

    def states(self, wid: int) -> set[str]:
        found = self.prop(wid, "_NET_WM_STATE") or []
        with self.lock:
            for atom in found:
                if atom not in self._names:
                    self._names[atom] = self.display.get_atom_name(atom)
        return {self._names[atom] for atom in found}

    def is_app_window(self, wid: int, minimised: bool = False) -> bool:
        kinds = self.prop(wid, "_NET_WM_WINDOW_TYPE")
        if kinds and self.atom("_NET_WM_WINDOW_TYPE_NORMAL") not in kinds and self.atom("_NET_WM_WINDOW_TYPE_DIALOG") not in kinds:
            return False
        states = self.states(wid)
        return "_NET_WM_STATE_SKIP_TASKBAR" not in states and (minimised or "_NET_WM_STATE_HIDDEN" not in states)

    def frame(self, wid: int) -> Rect | None:
        """The window with its title bar and borders, on the desktop."""
        with self.lock:
            try:
                window = self.window(wid)
                geometry = window.get_geometry()
                at = window.translate_coords(self.root, 0, 0)
            except self.error.XError:
                return None
        left, right, top, bottom = (self.prop(wid, "_NET_FRAME_EXTENTS") or [0, 0, 0, 0])[:4]
        return Rect(-at.x - left, -at.y - top, geometry.width + left + right, geometry.height + top + bottom)

    def message(self, wid: int, name: str, data: list[int]) -> None:
        from Xlib.protocol import event

        sent = event.ClientMessage(window=self.window(wid), client_type=self.atom(name), data=(32, (data + [0] * 5)[:5]))
        with self.lock:
            self.root.send_event(sent, event_mask=self.X.SubstructureRedirectMask | self.X.SubstructureNotifyMask)
            self.display.flush()

    def activate(self, wid: int) -> bool:
        self.message(wid, "_NET_ACTIVE_WINDOW", [2, self.X.CurrentTime, 0])
        deadline = time.monotonic() + 1
        while self.active() != wid:
            if time.monotonic() > deadline:
                return False
            time.sleep(0.01)
        return True

    # --------------------------------------------------------------- input

    def _layout(self) -> tuple[dict[int, tuple[int, int]], list[int]]:
        """keysym -> (key code, 0 or 1 for Shift), and the key codes that have nothing on them. Read fresh each
        time, because python-xlib's own copy only learns of changes from events nobody reads here."""
        with self.lock:
            first = self.display.display.info.min_keycode
            rows = self.display.get_keyboard_mapping(first, self.display.display.info.max_keycode - first + 1)
            while self.display.pending_events():
                self.display.next_event()  # MappingNotify after borrowing keys: not needed, so dropped
        syms: dict[int, tuple[int, int]] = {}
        spare = []
        for n, row in enumerate(rows):
            if not any(row):
                spare.append(first + n)
            for index, sym in enumerate(row[:2]):
                if sym and (sym not in syms or syms[sym][1] > index):
                    syms[sym] = (first + n, index)
        return syms, spare

    def _key(self, keycode: int, down: bool) -> None:
        self.xtest.fake_input(self.display, self.X.KeyPress if down else self.X.KeyRelease, keycode)

    def keysym(self, name: str) -> int:
        """A key name such as "Return" or "a"."""
        found = self.XK.string_to_keysym(name)
        if not found and len(name) == 1:
            found = self._char_keysym(name)
        if not found:
            raise PlatformError(f'I do not know the key "{name}"')
        return found

    @staticmethod
    def _char_keysym(char: str) -> int:
        code = ord(char)
        return code if 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF else 0x01000000 | code

    def held_modifiers(self) -> list[str]:
        with self.lock:
            pressed = self.display.query_keymap()
            held = []
            for name in MODIFIERS:
                code = self.display.keysym_to_keycode(self.XK.string_to_keysym(name))
                if code and pressed[code // 8] & (1 << (code % 8)):
                    held.append(name.split("_")[0].lower())
        return held

    def wait_for_free_modifiers(self, cancel: CancelToken) -> None:
        """With Ctrl still down from the yes key, a letter or a click would mean something else."""
        deadline = time.monotonic() + 2
        while held := self.held_modifiers():
            if time.monotonic() > deadline:
                raise PlatformError(f"please let go of {' and '.join(held)} first")
            cancel.sleep(0.02)

    def chord(self, keys: str, times: int, cancel: CancelToken, guard: Guard) -> None:
        parts = [part for part in keys.casefold().replace(" ", "").replace("++", "+plus").split("+") if part]
        syms, _ = self._layout()
        codes: list[int] = []
        for part in parts or ["plus"]:
            found = syms.get(self.keysym(NAMES.get(part, part)))
            if found is None:
                raise PlatformError(f'the keyboard layout has no key for "{part}" in "{keys}"')
            if found[1] and syms[self.keysym("Shift_L")][0] not in codes:
                codes.insert(0, syms[self.keysym("Shift_L")][0])
            codes.append(found[0])
        self.wait_for_free_modifiers(cancel)
        for turn in range(times):
            cancel.check()
            guard()
            with self.lock:
                try:
                    for code in codes:
                        self._key(code, True)
                finally:
                    for code in reversed(codes):
                        self._key(code, False)
                    self.display.sync()
            if turn + 1 < times:
                cancel.sleep(0.012)

    def _caps_lock(self) -> bool:
        with self.lock:
            return bool(self.root.query_pointer().mask & self.X.LockMask)

    @contextmanager
    def caps_lock_off(self, syms: dict[int, tuple[int, int]]) -> Iterator[None]:
        """With Caps Lock on, apps turn the letters round, also those on borrowed keys. So it goes off while typing."""
        if not self._caps_lock():
            yield
            return
        code, index = syms.get(self.keysym("Caps_Lock"), (0, 0))

        def tap() -> None:
            with self.lock:
                self._key(code, True)
                self._key(code, False)
                self.display.sync()

        if code and not index:
            tap()
        if self._caps_lock():
            raise PlatformError("please turn Caps Lock off first")
        try:
            yield
        finally:
            if not self._caps_lock():  # the user may have pressed it meanwhile
                tap()

    def type_text(
        self, text: str, cancel: CancelToken, guard: Guard, newline: Callable[[], None], pace: Callable[[int], None],
        taken: Callable[[int], None],
    ) -> None:  # fmt: skip
        """Checks `guard` before every character, so nothing goes to a window that came to the front. Calls
        `pace` with the number of characters sent after every few, so the caller can wait for the app. `taken`
        waits until the app has taken in that many, and is called before a borrowed key changes."""
        self.wait_for_free_modifiers(cancel)
        syms, spare = self._layout()
        with self.caps_lock_off(syms):
            self._type(text, cancel, guard, newline, pace, taken, syms, spare)

    def _type(
        self, text: str, cancel: CancelToken, guard: Guard, newline: Callable[[], None], pace: Callable[[int], None],
        taken: Callable[[int], None], syms: dict[int, tuple[int, int]], spare: list[int],
    ) -> None:  # fmt: skip
        shift = syms[self.keysym("Shift_L")][0]
        borrowed: dict[int, int] = {}  # keysym -> spare key code
        sent = 0
        try:
            for char in text:
                if char != "\n" and sent and sent % 8 == 0:
                    pace(sent)
                cancel.check()
                guard()
                if char == "\n":
                    newline()
                    continue
                sym = self.XK.string_to_keysym("Tab") if char == "\t" else self._char_keysym(char)
                if sym not in syms and sym not in borrowed and borrowed and len(borrowed) == len(spare):
                    taken(sent)  # every spare key is in use, and the oldest is about to change
                    borrowed.pop(next(iter(borrowed)))
                code, index = syms.get(sym) or (self._borrow(sym, borrowed, spare), 0)
                sent += 1
                with self.lock:
                    if index:
                        self._key(shift, True)
                    self._key(code, True)
                    self._key(code, False)
                    if index:
                        self._key(shift, False)
                    self.display.flush()
            if borrowed:
                taken(sent)
        finally:
            with self.lock:
                self.display.sync()
                if borrowed:
                    for code in borrowed.values():
                        self.display.change_keyboard_mapping(code, [(0, 0)])
                    self.display.sync()

    def _borrow(self, sym: int, borrowed: dict[int, int], spare: list[int]) -> int:
        if sym in borrowed:
            return borrowed[sym]
        if not spare:
            raise PlatformError("the keyboard layout has no free key for that character")
        with self.lock:
            code = next(c for c in spare if c not in borrowed.values())
            self.display.change_keyboard_mapping(code, [(sym, sym)])
            self.display.sync()
        borrowed[sym] = code
        return code

    # ---------------------------------------------------------------- mouse

    def pointer(self) -> tuple[int, int, int] | None:
        """Where the mouse is, and a counter of Groundjump's own moves."""
        with self.lock:
            try:
                at = self.root.query_pointer()
            except self.error.XError:
                return None
            return at.root_x, at.root_y, self._own_moves

    def move(self, x: int, y: int) -> None:
        with self.lock:
            self._own_moves += 1
            self.xtest.fake_input(self.display, self.X.MotionNotify, x=x, y=y)
            self.display.sync()
            self._own_moves += 1

    def button(self, number: int, down: bool) -> None:
        with self.lock:
            self.xtest.fake_input(self.display, self.X.ButtonPress if down else self.X.ButtonRelease, number)
            self.display.sync()

    @contextmanager
    def borrowed_mouse(self) -> Iterator[None]:
        """Puts the mouse back where the user left it."""
        before = self.pointer()
        try:
            yield
        finally:
            if before:
                with suppress(self.error.XError):
                    self.move(*before[:2])

    def click(self, x: int, y: int, how: str, cancel: CancelToken, guard: Guard) -> None:
        self.wait_for_free_modifiers(cancel)
        cancel.check()
        guard()
        number = 3 if how == "right" else 1
        with self.borrowed_mouse():
            self.move(x, y)
            cancel.sleep(0.02)  # let hover effects happen, as they do for a person
            guard()
            for _ in range(2 if how == "double" else 1):
                self.button(number, True)
                # Released in the same instant, a press was sometimes lost under Openbox, which holds the
                # pointer for a moment to raise the window. 0 ms lost 3 of 24 presses, 10 ms none of 24 or in 10 test runs.
                time.sleep(0.01)
                self.button(number, False)

    def wheel(self, x: int, y: int, direction: str, amount: int, cancel: CancelToken, guard: Guard) -> None:
        self.wait_for_free_modifiers(cancel)  # Ctrl and the wheel zoom
        with self.borrowed_mouse():
            self.move(x, y)
            for _ in range(60 if direction in {"top", "bottom"} else amount):
                cancel.check()
                guard()
                self.button(SCROLL[direction], True)
                self.button(SCROLL[direction], False)
                cancel.sleep(0.008)

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken, guard: Guard) -> None:
        self.wait_for_free_modifiers(cancel)
        guard()
        with self.borrowed_mouse():
            self.move(x, y)
            cancel.sleep(0.03)
            self.button(1, True)
            try:
                for step in range(1, 21):
                    cancel.sleep(0.01)
                    self.move(round(x + (to_x - x) * step / 20), round(y + (to_y - y) * step / 20))
                cancel.sleep(0.03)
            finally:
                self.button(1, False)
