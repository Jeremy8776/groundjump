"""What the overlay says, for how long, and whether it fits. No window is opened."""

import sys
import time

import pytest

from groundjump.overlay import bar as bar_module
from groundjump.overlay.__main__ import Overlay
from groundjump.overlay.bar import CommandBar
from groundjump.overlay.character import Speech, speech
from groundjump.overlay.speech import Page

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@pytest.fixture
def overlay():
    """The part that decides what is said, without any window."""
    made = Overlay.__new__(Overlay)
    made.state, made.text, made.message, made.message_until = "idle", "", "", 0.0
    made.message_yours = made.text_yours = False
    made.listening, made.name, made.keys, made.labels, made.highlight = "", "", {}, [], None
    made.card = type("Card", (), {"text": "", "hide": lambda self: None})()
    return made


def _reads(overlay):
    mood, title, detail = overlay._words()
    yours = overlay.message_yours if overlay.message else overlay.text_yours
    shown = speech(mood, title, detail, message=bool(overlay.message), hint=False, card=None, yours=yours)
    return shown.title if shown else ""


def test_a_question_is_never_behind_an_older_message(overlay):
    overlay.handle({"type": "status", "state": "thinking", "text": "make a presentation", "yours": True})
    overlay.handle({"type": "say", "text": "I will make 8 parts."})
    assert _reads(overlay) == "I will make 8 parts."
    overlay.handle({"type": "status", "state": "asking", "text": "What is it about?"})
    assert _reads(overlay) == "What is it about?"
    overlay.handle({"type": "say", "text": "Yes?"})
    assert _reads(overlay) == "What is it about?"
    overlay.handle({"type": "hearing", "text": "about the ..."})  # the answer, while it is being said
    assert "about the" in _reads(overlay)


def test_an_older_answer_does_not_cover_a_question_but_an_answer_to_help_does(overlay):
    overlay.card.show = lambda *_: None
    overlay.scale, overlay.note_boxes = 1.0, []
    card = {"type": "card", "text": "It is 30 degrees.", "size": 2, "seconds": 9, "near": None}
    overlay.handle(card)
    overlay.handle({"type": "status", "state": "confirm", "text": "OK to press Send?"})
    assert not overlay.card_is_new
    overlay.handle({**card, "text": "Say, for example: scroll down"})
    assert overlay.card_is_new


def test_a_long_error_stays_until_it_can_be_read_but_not_over_the_next_order(overlay):
    long = "I got stuck, so I stopped. " + "Something in the window changed. " * 6
    overlay.handle({"type": "status", "state": "error", "text": long})
    assert overlay.message_until - time.monotonic() > 15
    overlay.handle({"type": "status", "state": "thinking", "text": "scroll down", "yours": True})
    assert "scroll down" in _reads(overlay)
    overlay.handle({"type": "say", "text": "Done."})
    assert 5 < overlay.message_until - time.monotonic() <= 6.1


class _Entry:
    text = ""
    changed = staticmethod(lambda: None)

    def get(self):
        return self.text

    def delete(self, first, last):
        self.text = ""
        self.changed()

    def focus_set(self): ...

    def icursor(self, where): ...


def test_the_command_box_keeps_a_half_typed_order_when_a_task_takes_the_front(overlay, monkeypatch):
    sent = []
    bar = CommandBar.__new__(CommandBar)
    bar.send = sent.append
    bar.overlay, bar.entry, bar.shown = overlay, _Entry(), True
    monkeypatch.setattr(bar_module.native, "WINDOWS", False)
    bar.window = type("Window", (), {"withdraw": lambda self: bar.lost()})()  # closing it takes the focus away as well
    overlay.keys = {"command_bar": "ctrl+alt+enter"}
    bar.entry.text = "no, the other"
    bar.lost()
    assert not bar.shown and bar.entry.text == "no, the other" and "Press ctrl+alt+enter" in overlay.message
    bar.shown, overlay.message = True, ""
    bar.toggle()  # closed with the key: kept as well, and there is nothing to explain
    assert bar.entry.text == "no, the other" and not overlay.message
    assert sent == [{"type": "bar", "open": False}] * 2
    bar.shown = True
    sent.clear()
    bar._submit(None)
    # the order goes first, so that nothing goes on without it when the box is said to be closed
    assert sent == [{"type": "text", "text": "no, the other"}, {"type": "bar", "open": False}]
    assert not bar.entry.text and not overlay.message


def test_every_new_wait_can_be_read_again(overlay):
    overlay.handle({"type": "status", "state": "waiting", "text": "Waiting until \u201cReady\u201d shows"})
    first = overlay.read_at
    assert first > time.monotonic() + 4
    overlay.read_at = 0.0
    overlay.handle({"type": "say", "text": "I cannot read it now."})
    assert overlay.read_at == 0.0  # the message shows by itself, and the words of the wait stay away after it
    overlay.handle({"type": "status", "state": "waiting", "text": "Waiting until \u201cReady\u201d shows"})
    assert overlay.read_at >= first


@pytest.fixture
def box(overlay, monkeypatch):
    """A command box without its window. `box.log` has what happens, in order."""
    log = []
    monkeypatch.setattr(bar_module.native, "WINDOWS", True)
    monkeypatch.setattr(bar_module.native, "front", lambda: "Mail", raising=False)
    monkeypatch.setattr(bar_module.native, "give_back", lambda before: log.append(f"focus to {before}"), raising=False)
    bar = CommandBar.__new__(CommandBar)
    bar.overlay, bar.entry, bar.shown, bar.log, bar.send = overlay, _Entry(), False, log, log.append
    bar.entry.changed = bar.changed
    overlay.scale, overlay.bubble = 1.0, None
    overlay.root = type("Root", (), {"winfo_screenwidth": lambda self: 1920, "winfo_screenheight": lambda self: 1080})()
    window = {name: lambda self, *_: None for name in ("update_idletasks", "geometry", "deiconify", "lift", "focus_force")}
    sizes = {"winfo_reqwidth": lambda self: 400, "winfo_reqheight": lambda self: 40}
    bar.window = type("Window", (), {**window, **sizes, "withdraw": lambda self: bar.lost() or log.append("hidden")})()
    return bar


OPEN, CLOSED = {"type": "bar", "open": True}, {"type": "bar", "open": False}


@pytest.mark.parametrize("leave, sent", [
    (lambda box: box._submit(None), [{"type": "text", "text": "secret"}, CLOSED]),
    (lambda box: box.hide(empty=True), [CLOSED]),  # Esc
    (lambda box: box.toggle(), [CLOSED]),
])  # fmt: skip
def test_the_keyboard_is_back_in_the_app_before_the_command_box_is_closed(box, leave, sent):
    box.toggle()
    assert box.log == [OPEN]
    box.entry.text = "secret"
    box.told = 0.0
    leave(box)
    assert box.log[1:] == ["focus to Mail", "hidden", *sent]


def test_the_engine_hears_that_the_text_changes_but_not_the_text(box, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(bar_module.time, "monotonic", lambda: now[0])
    box.changed()
    assert box.log == []  # it is not open
    box.toggle()
    for _ in range(25):
        now[0] += 0.1
        box.entry.text += "x"
        box.changed()
    assert box.log == [OPEN] * 3


@windows_only
@pytest.mark.parametrize("size", range(7))
@pytest.mark.parametrize(("screen", "scale"), [((1366, 728), 1.0), ((1920, 1040), 1.5), ((3840, 2080), 1.5)])
def test_a_long_question_always_keeps_its_last_line_and_the_yes_or_no(size, screen, scale):
    question = "Run mail.send with " + ", ".join(f'field{n} = "{"word " * 20}"' for n in range(9)) + "?"
    page = Page(Speech(question, "Say yes, or ctrl+alt+y.  No: ctrl+alt+n", calm=True, size=size), screen, scale)
    assert page.size[1] <= screen[1]
    assert page._title.height + page._detail.height + 2 * page.pad[1] <= page.size[1]  # nothing is cut off
    last = page._title.crop((0, page._title.height - page._line, *page._title.size))
    assert last.getbbox()  # it ends in words, not in half a line


@windows_only
def test_words_that_do_not_fit_at_any_size_say_that_they_go_on():
    short = Page(Speech("Paris", step=2, calm=True), (1920, 1040), 1.0)
    assert short._detail is None
    for long in ("\n".join(f"{n}. item" for n in range(90)), "word " * 600):
        page = Page(Speech(long, step=2, calm=True), (1920, 1040), 1.0)
        assert page._detail is not None and page._title.height + page._detail.height + 2 * page.pad[1] <= page.size[1] <= 1040
    tiny = Page(Speech("\n".join("abcdefghi"), "Say yes.", calm=True, size=2), (300, 120), 1.0)
    assert tiny._detail.height > 1.5 * tiny._line and tiny._title.height % tiny._line == 0  # both lines, and whole lines above them
