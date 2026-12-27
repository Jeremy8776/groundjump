"""The command box: one line for typing an order without a terminal.

Another window can come to the front at any moment, which closes the box. So what was typed is kept for the next
opening. Only Enter and Esc empty it.

The engine takes no new step while the box is open. So it hears of every opening and closing, and that the text changes,
but never the text itself. When it hears "closed", the keyboard is back in the app and the order was sent.
"""

from __future__ import annotations

import time
import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from . import native

if TYPE_CHECKING:
    from .__main__ import Overlay

PILL, INK = "#16181d", "#f2f3f5"
CHANGED_SECONDS = 1.0  # how often the engine hears that the text changes


class CommandBar:
    before: Any = None  # the window that was in front
    told = 0.0  # when the engine heard last that the box is in use

    def __init__(self, overlay: Overlay, send: Callable[[dict[str, Any]], None]) -> None:
        self.overlay, self.send = overlay, send
        s = overlay.scale
        self.window = tk.Toplevel(overlay.root, bg=PILL, padx=int(14 * s), pady=int(12 * s))
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.title("Groundjump command")
        self.text = tk.StringVar(overlay.root)
        self.text.trace_add("write", lambda *_: self.changed())
        self.entry = tk.Entry(
            self.window, font=("Segoe UI", 14), bg=PILL, fg=INK, insertbackground=INK, relief="flat", width=48, textvariable=self.text
        )
        self.entry.pack()
        self.entry.bind("<Return>", self._submit)
        self.entry.bind("<Escape>", lambda _: self.hide(empty=True))
        self.window.bind("<FocusOut>", lambda _: self.lost())
        self.window.withdraw()
        self.shown = False

    def toggle(self) -> None:
        self.hide() if self.shown else self.show()

    def show(self) -> None:
        root, s = self.overlay.root, self.overlay.scale
        if native.WINDOWS:
            self.before = native.front()
        self.window.update_idletasks()
        wide, high = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
        x, y = (root.winfo_screenwidth() - wide) / 2, root.winfo_screenheight() - 200 * s
        if self.overlay.bubble:
            x, y = self.overlay.bubble.beside((wide, high))
        self.window.geometry(f"+{round(x)}+{round(y)}")
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()
        self.entry.focus_set()
        self.entry.icursor("end")  # go on where it was left
        self.shown = True
        self._in_use()

    def _in_use(self) -> None:
        self.told = time.monotonic()
        self.send({"type": "bar", "open": True})

    def changed(self) -> None:
        if self.shown and time.monotonic() >= self.told + CHANGED_SECONDS:
            self._in_use()

    def hide(self, *, empty: bool = False) -> None:
        self._withdraw(empty)
        self.send({"type": "bar", "open": False})

    def _withdraw(self, empty: bool) -> None:
        self.shown = False  # first, see lost() and changed()
        if empty:
            self.entry.delete(0, "end")
        if native.WINDOWS:  # while it is still ours to give. Nothing happens when another window is in front already
            native.give_back(self.before)
        self.window.withdraw()

    def lost(self) -> None:
        """Another window came to the front."""
        if not self.shown:
            return  # it was closed on purpose, which takes the focus away too
        self.hide()
        if self.entry.get().strip():
            key = self.overlay.keys.get("command_bar", "")
            self.overlay.tell(f"I kept what you typed.{f' Press {key} to go on.' if key else ''}")

    def _submit(self, _: object) -> None:
        text = self.entry.get().strip()
        self._withdraw(empty=True)
        if text:
            self.send({"type": "text", "text": text})
        self.send({"type": "bar", "open": False})  # last, so that no step goes on without the order
