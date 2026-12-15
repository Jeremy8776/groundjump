"""The overlay: a status pill, highlights, notes with arrows, the pointer, the answer card and a command bar.

Runs as its own process, because Tk needs the main thread on macOS and because drawing must
never delay an action. Events come in as JSON lines on stdin, typed orders go out as JSON
lines on stdout, and the process ends when stdin closes. Clicks pass straight through.
"""

from __future__ import annotations

import json
import os
import queue
import signal
import sys
import threading
import time
import tkinter as tk
from typing import Any

from . import native
from .card import Card
from .layout import Box, arrow, note_spot
from .pointer import Pointer

KEY = "#010203"  # this exact colour is transparent
PILL, INK, DIM = "#16181d", "#f2f3f5", "#9aa0aa"
STATES = {
    "idle": ("#6b7280", "Ready"), "listening": ("#2dd4bf", "Listening"), "thinking": ("#fbbf24", "Thinking"),
    "acting": ("#60a5fa", "Working"), "confirm": ("#fb923c", "Waiting for your yes"), "asking": ("#fb923c", "Question"),
    "stopped": ("#9aa0aa", "Stopped"), "error": ("#f87171", "Problem"),
}  # fmt: skip
NOTE, NOTE_INK = "#facc15", "#1a1a1a"
HIGHLIGHT_SECONDS, MESSAGE_SECONDS = 0.9, 6.0


def place(width: int, height: int, left: int, top: int) -> str:
    """A Tk geometry string. Tk reads "-1080" as "1080 from the right edge", so a screen to the left
    of, or above, the main one must be written "+-1080"."""
    return f"{width}x{height}+{left}+{top}"


class Overlay:
    def __init__(self) -> None:
        self.inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.keys: dict[str, str] = {}
        self.state, self.text = "idle", ""
        self.listening, self.name = "", ""  # "open", "muted", or "" without an open microphone
        self.message, self.message_until = "", 0.0
        self.highlight: tuple[list[int], str, float] | None = None
        self.labels: list[tuple[list[int], str, float]] = []
        self.note_boxes: list[Box] = []  # where the notes were drawn

        self.root = tk.Tk()
        self.root.withdraw()
        self.scale = max(self.root.winfo_fpixels("1i") / 96, 1.0)
        self.left, self.top, width, height = self._desktop()
        self.window = tk.Toplevel(self.root, bg=KEY)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.geometry(place(width, height, self.left, self.top))
        self.canvas = tk.Canvas(self.window, bg=KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self._make_click_through()
        self.bar = CommandBar(self)
        self.card = Card(self.root, self.scale)
        middle, low = self.root.winfo_screenwidth() / 2, self.root.winfo_screenheight() - 90 * self.scale
        self.pointer = Pointer(self.root, self.scale, (middle, low)) if native.WINDOWS else None  # comes out of the pill
        self.draw()
        threading.Thread(target=self._read, daemon=True).start()
        self.root.after(15, self._tick)

    def _desktop(self) -> tuple[int, int, int, int]:
        if sys.platform == "win32":
            import ctypes

            metrics = ctypes.windll.user32.GetSystemMetrics
            return metrics(76), metrics(77), metrics(78), metrics(79)
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _make_click_through(self) -> None:
        self.window.update_idletasks()
        if native.WINDOWS:
            self.window.attributes("-transparentcolor", KEY)
            native.click_through(self.window)
        elif sys.platform == "darwin":
            self.window.attributes("-transparent", True)
            self.canvas.configure(bg="systemTransparent")
        else:
            self.window.attributes("-alpha", 0.85)
            # X11 cannot make one colour transparent, so show only the pill's own area.
            width, height = int(900 * self.scale), int(120 * self.scale)
            x = (self.root.winfo_screenwidth() - width) // 2
            y = self.root.winfo_screenheight() - height
            self.left, self.top = x, y
            self.window.geometry(f"{width}x{height}+{x}+{y}")

    # --------------------------------------------------------------- events

    def _read(self) -> None:
        for line in sys.stdin:
            try:
                self.inbox.put(json.loads(line))
            except ValueError:
                continue
        self.inbox.put(None)

    def _tick(self) -> None:
        changed = self._expire()
        while True:
            try:
                event = self.inbox.get_nowait()
            except queue.Empty:
                break
            if event is None:
                self.root.destroy()
                return
            self.handle(event)
            changed = True
        if changed:
            self.draw()
        self.card.tick()
        if self.pointer:
            self.pointer.tick()
        self.root.after(15, self._tick)

    def _expire(self) -> bool:
        now, before = time.monotonic(), (self.highlight, len(self.labels), self.message)
        if self.highlight and self.highlight[2] < now and self.state != "confirm":
            self.highlight = None
        self.labels = [item for item in self.labels if item[2] > now]
        if self.message and self.message_until < now:
            self.message = ""
        return before != (self.highlight, len(self.labels), self.message)

    def handle(self, event: dict[str, Any]) -> None:
        kind, now = event.get("type"), time.monotonic()
        if kind == "status":
            self.state, self.text = event["state"], event.get("text", "")
            if self.text and self.text == self.card.text:
                self.text = ""  # the card says it already
            elif self.state in {"stopped", "error", "idle"} and self.text:
                self.message, self.message_until, self.text = self.text, now + MESSAGE_SECONDS, ""
        elif kind == "highlight":
            self.highlight = (event["rect"], event["text"], now + HIGHLIGHT_SECONDS)
        elif kind == "label":
            self.labels.append((event["rect"], event["text"], now + event["seconds"]))
        elif kind == "card":
            if self.message == event["text"]:
                self.message = ""
            self.card.show(event["text"], event["size"], event["seconds"], event["near"], 150 * self.scale, self.note_boxes)
        elif kind == "hide":
            self.card.hide()
            self.labels = []
        elif kind == "pointer":
            if self.pointer:
                self.pointer.go(*event["at"], event["act"])
        elif kind == "say" and event["text"].strip() == self.card.text:
            pass
        elif kind in {"say", "heard"}:
            self.message, self.message_until = event["text"], now + MESSAGE_SECONDS
        elif kind == "ignored":
            if self.state == "idle":
                self.message, self.message_until = event["text"], now + MESSAGE_SECONDS / 2
        elif kind == "clear":
            self.highlight = None
            if self.pointer:
                self.pointer.rest()
        elif kind == "keys":
            self.keys = event["keys"]
        elif kind == "voice":
            self.listening, self.name = event["mode"], event["name"]
        elif kind == "command_bar":
            self.bar.toggle()

    # -------------------------------------------------------------- drawing

    def draw(self) -> None:
        self.canvas.delete("all")
        if self.highlight:
            self._box(self.highlight[0], STATES["confirm" if self.state == "confirm" else "acting"][0])
        self._notes()
        self._pill()

    def _box(self, rect: list[int], colour: str) -> None:
        x, y, pad = rect[0] - self.left, rect[1] - self.top, 3
        self.canvas.create_rectangle(x - pad, y - pad, x + rect[2] + pad, y + rect[3] + pad, outline=colour, width=3)

    def _notes(self) -> None:
        """Boxes first, then notes where they cover no box or other note, then arrows between them."""
        s = self.scale
        taken: list[Box] = [tuple(rect) for rect, _, _ in self.labels]
        if self.card.box:
            taken.append(self.card.box)
        self.note_boxes = []
        for rect, text, _ in self.labels:
            self._box(rect, NOTE)
            item = self.canvas.create_text(
                0, 0, text=text, anchor="nw", fill=NOTE_INK, font=("Segoe UI Semibold", 13), width=int(340 * s)
            )
            size = self.canvas.bbox(item)
            wide, high = size[2] - size[0] + 24 * s, size[3] - size[1] + 14 * s
            spot = note_spot(tuple(rect), (wide, high), native.screen_of(self.root, rect), taken, 64 * s)
            taken.append(spot)
            self.note_boxes.append(spot)
            x, y = spot[0] - self.left, spot[1] - self.top
            self._arrow(arrow(spot, (rect[0] - 4, rect[1] - 4, rect[2] + 8, rect[3] + 8)))
            self.canvas.tag_raise(rounded(self.canvas, x, y, wide, high, 9 * s, fill=NOTE, outline=NOTE_INK), "all")
            self.canvas.coords(item, x + 12 * s, y + 7 * s)
            self.canvas.tag_raise(item)

    def _arrow(self, points: tuple[float, ...] | None) -> None:
        if points is None:
            return
        s = self.scale
        line = [p - (self.top if n % 2 else self.left) for n, p in enumerate(points)]
        for colour, extra in ((NOTE_INK, 2.5 * s), (NOTE, 0)):  # a dark rim, so it shows on any background
            head = (14 * s + extra, 17 * s + extra, 7 * s + extra)
            self.canvas.create_line(line, smooth=True, arrow="last", arrowshape=head, width=4 * s + extra, fill=colour)

    def _pill(self) -> None:
        colour, title = STATES.get(self.state, STATES["idle"])
        detail = self.message or self.text
        if self.state == "confirm":
            title = self.text
            spoken = f'"{self.name}, yes"' if self.listening == "open" else "yes"
            detail = f"Say {spoken}, or {self.keys.get('approve', '')}.  No: {self.keys.get('deny', '')}"
        elif self.state == "idle" and self.listening:
            on, key = self.listening == "open", self.keys.get("talk", "").upper()
            colour, title = STATES["listening"] if on else (STATES["idle"][0], "Microphone off")
            hints = [f'Say "{self.name}" and then your order'] if on else []
            hints += [f"{key}: microphone {'off' if on else 'on'}"] if key else []
            detail = detail or "   ".join(hints)
        elif self.state == "idle" and not detail:
            detail = f"hold {self.keys['talk'].upper()} to talk" if self.keys.get("talk") else ""
        s = self.scale
        centre = self.root.winfo_screenwidth() / 2 - self.left
        bottom = self.root.winfo_screenheight() - self.top - 70 * s
        wide = int(640 * s)
        items = [
            self.canvas.create_text(0, 0, text=title, anchor="nw", fill=INK, font=("Segoe UI Semibold", 11), width=wide)
        ]
        if detail:
            items.append(
                self.canvas.create_text(0, 0, text=detail, anchor="nw", fill=DIM, font=("Segoe UI", 10), width=wide)
            )
        sizes = [self.canvas.bbox(i) for i in items]
        width = max(b[2] - b[0] for b in sizes) + 50 * s
        height = sum(b[3] - b[1] for b in sizes) + 20 * s
        x, y = centre - width / 2, bottom - height
        back = rounded(self.canvas, x, y, width, height, min(18 * s, height / 2), fill=PILL, outline="#2b2f38")
        self.canvas.tag_raise(back)
        for item in items:
            self.canvas.tag_raise(item)
        dot = 5 * s
        self.canvas.create_oval(x + 16 * s, y + 15 * s, x + 16 * s + 2 * dot, y + 15 * s + 2 * dot, fill=colour, outline="")
        line = y + 10 * s
        for item, box in zip(items, sizes, strict=True):
            self.canvas.coords(item, x + 36 * s, line)
            line += box[3] - box[1]


def rounded(canvas: tk.Canvas, x: float, y: float, w: float, h: float, r: float, **look: str) -> int:
    shape = [x + r, y, x + w - r, y, x + w, y, x + w, y + r, x + w, y + h - r, x + w, y + h, x + w - r, y + h,
             x + r, y + h, x, y + h, x, y + h - r, x, y + r, x, y]  # fmt: skip
    return canvas.create_polygon(shape, smooth=True, **look)


class CommandBar:
    """A one-line box for typing an order without a terminal."""

    def __init__(self, overlay: Overlay) -> None:
        self.overlay = overlay
        s = overlay.scale
        self.window = tk.Toplevel(overlay.root, bg=PILL, padx=int(14 * s), pady=int(12 * s))
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.title("Slipstream command")
        self.entry = tk.Entry(
            self.window, font=("Segoe UI", 14), bg=PILL, fg=INK, insertbackground=INK, relief="flat", width=48
        )
        self.entry.pack()
        self.entry.bind("<Return>", self._submit)
        self.entry.bind("<Escape>", lambda _: self.hide())
        self.window.bind("<FocusOut>", lambda _: self.hide())
        self.window.withdraw()
        self.shown = False

    def toggle(self) -> None:
        self.hide() if self.shown else self.show()

    def show(self) -> None:
        root, s = self.overlay.root, self.overlay.scale
        self.window.update_idletasks()
        x = (root.winfo_screenwidth() - self.window.winfo_reqwidth()) // 2
        self.window.geometry(f"+{x}+{int(root.winfo_screenheight() - 200 * s)}")
        self.window.deiconify()
        self.window.lift()
        self.window.focus_force()
        self.entry.focus_set()
        self.shown = True

    def hide(self) -> None:
        self.entry.delete(0, "end")
        self.window.withdraw()
        self.shown = False

    def _submit(self, _: object) -> None:
        text = self.entry.get().strip()
        self.hide()
        if text:
            send({"type": "text", "text": text})


def send(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def main() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C belongs to the engine, which then closes stdin
    sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    if sys.platform == "win32":
        from ..platform.windows.win32 import make_dpi_aware

        make_dpi_aware()
    before = native.front() if native.WINDOWS else None
    overlay = Overlay()
    overlay.root.update()
    if native.WINDOWS:
        native.give_back(before)
    send({"type": "ready", "pid": os.getpid()})
    overlay.root.mainloop()


if __name__ == "__main__":
    main()
