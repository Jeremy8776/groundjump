"""The Groundjump test window for Linux: a pretend mail app and a target game, in GTK 3. It sends nothing anywhere.

Run with the system Python, which has PyGObject: `python3 tests/linux_testapp.py STATE_FILE [--intruder | --cover]`.
Every change is written to the state file at once, so tests check what really happened in the app, not what
the accessibility tree says. With `--intruder` it is a small other window that takes the focus after half a
second and records any keys it gets, for the test that typing never spills into another window. With `--cover` it stays
on top without ever taking the focus, and counts clicks, for the test that the mouse never presses it.
"""

from __future__ import annotations

import faulthandler
import json
import os
import random
import sys

# Before GTK is loaded, because that can be the slow part: a start that hangs says in the log where it is.
# It must come before START_SECONDS in test_linux.py is over.
faulthandler.dump_traceback_later(25)

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk

TARGETS = [f"{row}{column}" for row in "ABCD" for column in range(1, 5)]


class Recorder:
    def __init__(self, path: str, **start: object) -> None:
        self.path, self.state = path, {"ready": False, "pid": os.getpid(), **start}
        self.pending = False

    def set(self, **changes: object) -> None:
        """Written within 10 ms, once for many changes, so that thousands of typed keys do not swamp the app."""
        self.state.update(changes)
        if not self.pending:
            self.pending = True
            GLib.timeout_add(10, self.write)

    def write(self) -> bool:
        self.pending = False
        partial = self.path + ".tmp"
        with open(partial, "w", encoding="utf-8") as file:
            json.dump(self.state, file)
        os.replace(partial, self.path)
        return False


def named(widget: Gtk.Widget, name: str) -> Gtk.Widget:
    widget.get_accessible().set_name(name)
    return widget


def mail_window(record: Recorder) -> Gtk.Window:
    window = Gtk.Window(title="Groundjump Linux Test Window")
    window.set_default_size(720, 560)
    window.move(60, 60)
    grid = Gtk.Grid(column_spacing=8, row_spacing=6, margin=10)
    window.add(grid)

    def field(label: str, row: int, secret: bool = False) -> Gtk.Entry:
        grid.attach(Gtk.Label(label=label, xalign=0), 0, row, 1, 1)
        entry = named(Gtk.Entry(hexpand=True), label)
        if secret:
            entry.set_visibility(False)
        key = label.casefold()
        entry.connect("changed", lambda e: record.set(**{key: e.get_text()}))
        grid.attach(entry, 1, row, 3, 1)
        return entry

    to, subject = field("To", 0), field("Subject", 1)
    field("Password", 2, secret=True)
    urgent = Gtk.CheckButton(label="Urgent")
    urgent.connect("toggled", lambda b: record.set(urgent=b.get_active()))
    grid.attach(urgent, 0, 3, 1, 1)
    send = Gtk.Button(label="Send")
    status = Gtk.Label(label="Ready", xalign=0)

    def sent(_button: Gtk.Button) -> None:
        record.set(sent=[*record.state["sent"], {"to": to.get_text(), "subject": subject.get_text()}])
        status.set_text(f"Sent to {to.get_text()}")

    send.connect("clicked", sent)
    grid.attach(send, 1, 3, 1, 1)

    # clicks by position: which button, and how often
    area = Gtk.EventBox()
    area.add(named(Gtk.Label(label="Click area"), "Click area"))
    area.set_size_request(200, 60)

    def pressed(_box: Gtk.EventBox, event: Gdk.EventButton) -> bool:
        kind = {Gdk.EventType.BUTTON_PRESS: "", Gdk.EventType._2BUTTON_PRESS: "double"}.get(event.type)
        if kind is not None:
            how = kind or {1: "left", 3: "right"}.get(event.button, str(event.button))
            record.set(clicks=[*record.state["clicks"], how])
        return True

    area.connect("button-press-event", pressed)
    grid.attach(area, 2, 3, 2, 1)

    # a list to scroll
    rows = Gtk.ListBox()
    for n in range(1, 61):
        rows.add(Gtk.Label(label=f"Message {n}", xalign=0))
    inbox = Gtk.ScrolledWindow(min_content_height=150, hexpand=True)
    inbox.add(rows)
    named(inbox, "Inbox")
    inbox.get_vadjustment().connect("value-changed", lambda a: record.set(scroll=round(a.get_value())))
    grid.attach(inbox, 0, 4, 4, 1)

    # the target game: the next button to press is shown on the screen
    chooser = random.Random(7)
    goal = Gtk.Label(label="", xalign=0)  # its name is its text: "Press C3"

    def next_target() -> None:
        target = chooser.choice([t for t in TARGETS if t != record.state.get("target")])
        goal.set_text(f"Press {target}")
        record.set(target=target)

    def hit(button: Gtk.Button) -> None:
        right = button.get_label() == record.state["target"]
        record.set(hits=record.state["hits"] + right, misses=record.state["misses"] + (not right))
        next_target()

    grid.attach(goal, 0, 5, 4, 1)
    board = Gtk.Grid(column_spacing=4, row_spacing=4)
    for n, name in enumerate(TARGETS):
        button = Gtk.Button(label=name)
        button.connect("clicked", hit)
        board.attach(button, n % 4, n // 4, 1, 1)
    grid.attach(board, 0, 6, 4, 1)
    grid.attach(status, 0, 7, 4, 1)

    def key(_window: Gtk.Window, event: Gdk.EventKey) -> bool:
        if not event.is_modifier:
            chord = Gtk.accelerator_name(event.keyval, event.state & Gtk.accelerator_get_default_mod_mask())
            record.set(keys=[*record.state["keys"][-19:], chord])  # the last 20
        return False

    window.connect("key-press-event", key)
    next_target()
    return window


def intruder_window(record: Recorder) -> Gtk.Window:
    window = Gtk.Window(title="Groundjump Intruder")
    window.set_default_size(300, 80)
    window.move(400, 300)
    entry = named(Gtk.Entry(), "Intruder field")
    entry.connect("changed", lambda e: record.set(typed=e.get_text()))
    window.add(entry)

    def take_focus() -> bool:
        window.present_with_time(Gdk.CURRENT_TIME)
        entry.grab_focus()
        record.set(front=True)
        return False

    GLib.timeout_add(500, take_focus)
    return window


def cover_window(record: Recorder) -> Gtk.Window:
    window = Gtk.Window(title="Groundjump Cover", accept_focus=False, focus_on_map=False)
    window.set_default_size(900, 700)
    window.move(40, 40)
    window.set_keep_above(True)
    window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    window.connect("button-press-event", lambda *_: record.set(clicks=record.state["clicks"] + 1))
    return window


def main() -> None:
    path, intruder = sys.argv[1], "--intruder" in sys.argv
    if "--cover" in sys.argv:
        record = Recorder(path, clicks=0)
        window = cover_window(record)
    elif intruder:
        record = Recorder(path, typed="", front=False)
        window = intruder_window(record)
    else:
        record = Recorder(path, to="", subject="", password="", urgent=False, sent=[], clicks=[], scroll=0,
                          keys=[], target="", hits=0, misses=0)  # fmt: skip
        window = mail_window(record)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()

    def ready() -> bool:
        faulthandler.cancel_dump_traceback_later()
        record.set(ready=True)
        return False

    GLib.idle_add(ready)
    Gtk.main()


if __name__ == "__main__":
    main()
