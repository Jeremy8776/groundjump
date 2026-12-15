"""The answer card: what Slipstream has to tell, large enough to read from a distance."""

from __future__ import annotations

import time
import tkinter as tk
import tkinter.font as fonts

from . import native
from .layout import Box, card_spot, inside

BACK, INK = "#0b0d11", "#ffffff"
POINTS = (13, 17, 22, 29, 38, 50, 66)  # one per size the engine can ask for
MAX_TEXT = 1500


class Card:
    def __init__(self, root: tk.Misc, scale: float) -> None:
        self.root, self.scale = root, scale
        self.text, self._until = "", 0.0
        self.box: Box | None = None  # where it is, while it is shown
        self.window = tk.Toplevel(root, bg=BACK)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.font = fonts.Font(root=root, family="Segoe UI Semibold", size=POINTS[2])
        self.label = tk.Label(self.window, bg=BACK, fg=INK, font=self.font, justify="left", anchor="w", bd=0)
        self.label.pack(padx=round(26 * scale), pady=round(18 * scale))
        if native.WINDOWS:
            self.window.attributes("-alpha", 0.97)  # also makes Windows draw it, now that it is layered
            native.click_through(self.window)
            native.round_corners(self.window)
            self.window.geometry("1x1+0+0")
            self.window.deiconify()  # once, see native.reveal
            native.reveal(self.window, False)

    def show(self, text: str, size: int, seconds: float, near: list[int] | None, pill: float, notes: list[Box]) -> None:
        """`near` is the window the answer is about. `pill` is the space to leave free at the bottom."""
        self.text, self._until = text, time.monotonic() + seconds
        x, y, wide, high = native.screen_of(self.root, near)
        gap = 20 * self.scale
        free = (x + gap, y + gap, wide - 2 * gap, high - gap - max(pill, gap))
        self.label.configure(text=text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "…")
        step = min(max(size, 0), len(POINTS) - 1)
        while True:
            self.font.configure(size=POINTS[step])
            # a comfortable line at this size, so that larger text also gets a wider card
            line = min(self.font.measure("n" * 34), free[2] * 0.8)
            self.label.configure(wraplength=round(line))
            self.window.update_idletasks()
            needs = self.window.winfo_reqwidth(), self.window.winfo_reqheight()
            if step == 0 or (needs[0] <= free[2] and needs[1] <= free[3]):
                break
            step -= 1
        spot = inside(card_spot(needs, tuple(near) if near else None, free, gap, notes), free)
        self.box = (*spot[:2], *needs)
        self.window.geometry(f"{needs[0]}x{needs[1]}+{round(spot[0])}+{round(spot[1])}")
        if native.WINDOWS:
            native.reveal(self.window, True)
        else:
            self.window.deiconify()
            self.window.lift()

    def hide(self) -> None:
        if self.text:
            self.text, self.box = "", None
            if native.WINDOWS:
                native.reveal(self.window, False)
            else:
                self.window.withdraw()

    def tick(self) -> None:
        if self.text and time.monotonic() > self._until:
            self.hide()
