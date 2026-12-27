"""What the overlay says, for how long, and whether it fits. No window is opened."""

import sys
import time

import pytest

from groundjump.overlay import __main__ as overlay_process
from groundjump.overlay.__main__ import CommandBar, Overlay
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

    def get(self):
        return self.text

    def delete(self, first, last):
        self.text = ""


def test_the_command_box_keeps_a_half_typed_order_when_a_task_takes_the_front(overlay, monkeypatch):
    sent = []
    monkeypatch.setattr(overlay_process, "send", sent.append)
    bar = CommandBar.__new__(CommandBar)
    bar.overlay, bar.entry, bar.shown = overlay, _Entry(), True
    bar.window = type("Window", (), {"withdraw": lambda self: bar.lost()})()  # closing it takes the focus away as well
    overlay.keys = {"command_bar": "ctrl+alt+enter"}
    bar.entry.text = "no, the other"
    bar.lost()
    assert not bar.shown and bar.entry.text == "no, the other" and "Press ctrl+alt+enter" in overlay.message
    bar.shown, overlay.message = True, ""
    bar.toggle()  # closed with the key: kept as well, and there is nothing to explain
    assert bar.entry.text == "no, the other" and not overlay.message
    bar.shown = True
    bar._submit(None)
    assert sent == [{"type": "text", "text": "no, the other"}] and not bar.entry.text and not overlay.message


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
