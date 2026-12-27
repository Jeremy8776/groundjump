"""The overlay: the bubble beside the cursor, the pointer, highlights, notes with arrows and a command box.

On systems without the bubble, a status pill at the bottom of the screen and an answer card do its work.

Runs as its own process, because Tk needs the main thread on macOS and because drawing must
never delay an action. Events come in as JSON lines on stdin, typed orders go out as JSON
lines on stdout, and the process ends when stdin closes. Clicks pass straight through.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import signal
import sys
import threading
import time
import tkinter as tk
from typing import Any

from ..config import HOME
from ..core.latency import whereabouts
from ..core.shown import reading_seconds
from . import native, problems
from .bubble import Bubble
from .card import Card
from .character import STATES, speech, words
from .layout import Box, arrow, note_spot
from .pointer import Pointer
from .sheet import Sheet

KEY = "#010203"  # this exact colour is transparent
PILL, INK, DIM = "#16181d", "#f2f3f5", "#9aa0aa"
NOTE, NOTE_INK = "#facc15", "#1a1a1a"
HIGHLIGHT_SECONDS, HINT_SECONDS = 0.9, 9.0
MESSAGE_SECONDS = 6.0  # at least. A longer one stays until it can have been read
RESTING = {"idle", "stopped", "error"}
CHANGED_SECONDS = 1.0  # how often the engine hears that the text in the command box changes
DESKTOP_SECONDS = 1.0  # how often it looks whether the screens have changed
LEFT_OUT_SECONDS = 2.0  # at most, in case the engine never says that its picture is taken
_sending = threading.Lock()


def place(width: int, height: int, left: int, top: int) -> str:
    """A Tk geometry string. Tk reads "-1080" as "1080 from the right edge", so a screen to the left
    of, or above, the main one must be written "+-1080"."""
    return f"{width}x{height}+{left}+{top}"


class Overlay:
    def __init__(self, companion: bool = native.WINDOWS) -> None:
        self.inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.keys: dict[str, str] = {}
        self.state, self.text = "idle", ""
        self.listening, self.name = "", ""  # "open", "muted", "push" (while a key is held), or "" without voice
        self.message, self.message_until = "", 0.0
        self.message_yours = self.text_yours = False  # the user's own words, which look different
        self.card_is_new = False  # it came while the question was open, such as an answer to "help"
        self.hint_until = 0.0  # how long the bubble tells which keys there are
        self.highlight: tuple[list[int], str, float] | None = None
        self.labels: list[tuple[list[int], str, float]] = []
        self.note_boxes: list[Box] = []  # where the notes were drawn
        self.was_at_work = False  # the pointer, in the last picture
        self.left_out_until = 0.0  # 0 while screenshots show the overlay
        self.desktop_checked = 0.0

        self.root = tk.Tk()
        self.root.withdraw()
        if native.WINDOWS:
            native.cloak_helpers(self.root)
        self.scale = max(self.root.winfo_fpixels("1i") / 96, 1.0)
        self.desktop = self.left, self.top, width, height = self._desktop()
        self.window = tk.Toplevel(self.root, bg=KEY)
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.geometry(place(width, height, self.left, self.top))
        self.canvas = tk.Canvas(self.window, bg=KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self._make_click_through()
        self.bar = CommandBar(self)
        self.bubble = Bubble(self.root, self.scale) if companion else None
        self.card: Bubble | Card = self.bubble or Card(self.root, self.scale)
        self.pointer = Pointer(self.root, self.scale, self.bubble.middle) if self.bubble else None
        self.sheet = Sheet(self.root, self.scale, self.bubble.lowest) if self.bubble else None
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
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "leave_out":
                self._leave_out(event["on"], event["number"])
            else:
                self.inbox.put(event)
        self.inbox.put(None)

    def _leave_out(self, on: bool, number: int = 0) -> None:
        """For a picture the engine takes. Done on the reading thread, because the engine is waiting."""
        self.left_out_until = time.monotonic() + LEFT_OUT_SECONDS if on else 0.0
        if native.WINDOWS:
            native.left_out(on)
        if on:
            send({"type": "left_out", "number": number})

    def _tick(self) -> None:
        """One picture that cannot be drawn must not freeze everything after it."""
        try:
            self._frame()
        except Exception as exc:  # noqa: BLE001
            note_problem(whereabouts(exc))
        with contextlib.suppress(tk.TclError):  # it has just been closed
            self.root.after(15, self._tick)

    def _frame(self) -> None:
        if self.left_out_until and time.monotonic() > self.left_out_until:
            self._leave_out(False)
        changed = self._expire() | self._follow_desktop()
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
        self._animate()

    def _follow_desktop(self) -> bool:
        """A screen was plugged in, removed or moved: cover what there is now."""
        now = time.monotonic()
        if not native.WINDOWS or now < self.desktop_checked + DESKTOP_SECONDS:
            return False
        self.desktop_checked, desktop = now, self._desktop()
        if desktop == self.desktop:
            return False
        self.desktop = self.left, self.top, width, height = desktop
        self.window.geometry(place(width, height, self.left, self.top))
        self.highlight, self.labels = None, []  # windows move with their screens, so these are wrong now
        if self.sheet:
            self.sheet.erase()
        return True

    def _animate(self) -> None:
        if isinstance(self.card, Card):
            self.card.tick()
        if not self.bubble or not self.pointer:
            return
        mood, title, detail = self._words()
        card, hint = self.bubble.card, time.monotonic() < self.hint_until
        yours = self.message_yours if self.message else self.text_yours
        self.bubble.say(mood, speech(mood, title, detail, message=bool(self.message), hint=hint, card=card, new=self.card_is_new, yours=yours))
        self.bubble.avoid = [tuple(rect) for rect, _, _ in self.labels] + self.note_boxes
        if self.highlight:
            self.bubble.avoid.append(tuple(self.highlight[0]))
        if self.sheet:
            self.bubble.avoid += self.sheet.marked
        if self.sheet and (pen := self.sheet.tick()):
            self.pointer.carry(*pen)
        at_work = self.pointer.tick(self.bubble.middle)
        if self.was_at_work and not at_work:
            self.bubble.character.gulp()
        self.was_at_work = at_work is not None
        self.bubble.tick((at_work.x, at_work.y) if at_work else None)

    def _words(self) -> tuple[str, str, str]:
        yours = bool(self.message) and self.message_yours
        return words(self.state, self.text, self.message, self.listening, self.name, self.keys, yours=yours)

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
            if self.state in RESTING and event["state"] not in RESTING and not self.message_yours:
                self.message = ""  # about the order before, and this is a new one
            self.state, self.text, self.text_yours = event["state"], event.get("text", ""), event.get("yours", False)
            if self.state in {"acting", "confirm", "asking"}:
                self._answered()
                self.card_is_new = False
            if self.text and self.text == self.card.text:
                self.text = ""  # the card says it already
            elif self.state in RESTING and self.text:
                self.tell(self.text)
                self.text = ""
        elif kind == "highlight":
            self.highlight = (event["rect"], event["text"], now + HIGHLIGHT_SECONDS)
        elif kind == "label":
            self.labels.append((event["rect"], event["text"], now + event["seconds"]))
        elif kind == "card":
            self._answered()
            self.card_is_new = True
            if self.message == event["text"]:
                self.message = ""
            self.card.show(event["text"], event["size"], event["seconds"], event["near"], 150 * self.scale, self.note_boxes)
        elif kind == "text_size":
            if self.bubble:
                self.bubble.size = event["size"]
        elif kind == "hide":
            self.card.hide()
            self.labels = []
        elif kind == "pointer":
            if self.pointer:
                self.pointer.go(*event["at"], event["act"])
        elif kind in {"mark", "draw", "erase"}:
            self._ink(event)
        elif kind == "say" and event["text"].strip() == self.card.text:
            pass
        elif kind in {"say", "heard", "hearing"}:
            if kind == "heard":
                self.card.hide()  # the last answer has been read: this is about something new
            self.tell(event["text"], yours=kind != "say")
        elif kind == "ignored":
            if self.state == "idle":
                self.tell(event["text"], MESSAGE_SECONDS / 2)
        elif kind == "clear":
            self.highlight = None
            if self.pointer:
                self.pointer.rest()
        elif kind == "keys":
            self.keys, self.hint_until = event["keys"], now + HINT_SECONDS
        elif kind == "voice":
            self.listening, self.name, self.hint_until = event["mode"], event["name"], now + HINT_SECONDS
        elif kind == "command_bar":
            self.bar.toggle()

    def tell(self, text: str, seconds: float = 0.0, *, yours: bool = False) -> None:
        seconds = seconds or (MESSAGE_SECONDS if yours else max(MESSAGE_SECONDS, reading_seconds(text)))
        self.message, self.message_until, self.message_yours = text, time.monotonic() + seconds, yours

    def _answered(self) -> None:
        """Groundjump has something to show, so the user's own words make room at once."""
        if self.message_yours:
            self.message, self.message_yours = "", False

    def _ink(self, event: dict[str, Any]) -> None:
        if not self.sheet or not self.pointer or not self.bubble:
            return
        home = self.pointer.place or self.bubble.middle
        if event["type"] == "erase":
            self.sheet.erase()
        elif event["type"] == "mark":
            self.sheet.mark(tuple(event["rect"]), event["shape"], event["seconds"], home)
        else:
            self.sheet.draw(event, home)

    # -------------------------------------------------------------- drawing

    def draw(self) -> None:
        self.canvas.delete("all")
        if self.highlight:
            self._box(self.highlight[0], STATES["confirm" if self.state == "confirm" else "acting"][0])
        self._notes()
        if not self.bubble:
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
        mood, title, detail = self._words()
        colour = STATES["listening" if mood == "idle" and self.listening == "open" else mood][0]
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
    """A one-line box for typing an order without a terminal.

    A running task can bring its window to the front at any moment, which closes the box. So what was typed is kept for
    the next opening. Only Enter and Esc empty it.

    The engine takes no new step while the box is open. So it hears of every opening and closing, and that the text
    changes, but never the text itself. When it hears "closed", the keyboard is back in the app and the order was sent."""

    before: Any = None  # the window that was in front
    told = 0.0  # when the engine heard last that the box is in use

    def __init__(self, overlay: Overlay) -> None:
        self.overlay = overlay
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
        send({"type": "bar", "open": True})

    def changed(self) -> None:
        if self.shown and time.monotonic() >= self.told + CHANGED_SECONDS:
            self._in_use()

    def hide(self, *, empty: bool = False) -> None:
        self._withdraw(empty)
        send({"type": "bar", "open": False})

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
            send({"type": "text", "text": text})
        send({"type": "bar", "open": False})  # last, so that no step goes on without the order


_problems: set[str] = set()


def note_problem(what: str) -> None:
    """Once for each kind. Only the kind of error and the place in this program, never what was on show."""
    if what not in _problems:
        _problems.add(what)
        problems.write(what, HOME / problems.PLACE.name)


def send(message: dict[str, Any]) -> None:
    with _sending:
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
    overlay.root.report_callback_exception = lambda kind, exc, trace: note_problem(whereabouts(exc))
    overlay.root.update()
    if native.WINDOWS:
        native.give_back(before)
    send({"type": "ready", "pid": os.getpid()})
    overlay.root.mainloop()


if __name__ == "__main__":
    main()
