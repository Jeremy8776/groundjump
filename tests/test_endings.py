"""Pauses in the middle of a spoken order: how long to wait, and what is heard in the end."""

import asyncio

import numpy as np
import pytest
from helpers import Rig, say
from test_parts import quiet

from groundjump.config import Config
from groundjump.voice.base import Transcriber
from groundjump.voice.control import VoiceControl
from groundjump.voice.endings import A_MOMENT, LONG, goes_on, only_an_opening, patience, unfinished
from groundjump.voice.listener import Listener


@pytest.mark.parametrize("text", [
    "Could you?", "Can you please", "Format.", "Could you format", "open up a blank...", "Open up a blank.", "Open", "Put this on the",
    "Write Andrew an email about", "Draw a", "Make it bigger and", "move this to", "I want you to", "First, open Notepad,",
])  # fmt: skip
def test_half_a_sentence_waits(text):
    assert unfinished(text) and patience(text, known=True) == LONG


@pytest.mark.parametrize("text", [
    "scroll down", "undo that", "open notepad", "go back", "page up", "press Save", "put this on the left", "bigger",
])  # fmt: skip
def test_a_simple_order_does_not_wait(text):
    assert patience(text, known=True) == 0


@pytest.mark.parametrize("text", ["Stop.", "stop it", "Yes.", "No", "go ahead"])
def test_stop_and_answers_never_wait(text):
    assert patience(text, known=False) == 0


@pytest.mark.parametrize("text", [
    "format this text", "zoom in", "log in", "turn the sound on", "what is this for", "no, the other one", "type dear Andrew",
    "what time is it", "write Andrew an email about lunch",
])  # fmt: skip
def test_anything_else_waits_a_moment(text):
    assert not unfinished(text) and patience(text, known=text.startswith("type")) == A_MOMENT


def test_openings_and_continuations():
    assert only_an_opening("Hey, could you") and not only_an_opening("could you format")
    assert goes_on("Using Markdown in the notepad.") and not goes_on("and scroll down") and not goes_on("open the notes")


class Hears(Transcriber):
    """Each tone is a word. Says every word whose tone is in the sound it is given."""

    name = "hears"
    knows_names = False

    def __init__(self, *words):
        self.words, self.asked = words, 0

    def prepare(self): ...

    def transcribe(self, audio, hints):
        self.asked += 1
        found = sorted({round(float(v) * 1000) for v in audio[:: 400] if v > 0}, key=lambda n: n)
        return " ".join(self.words[n // 10 - 1] for n in found if n % 10 == 0)


def word(n, seconds=0.5):
    """A sound that stands for word `n`: 1, 2, 3 ..."""
    return np.full(int(16000 * seconds), n / 100, np.float32)


def listen(words, *sound, **more):
    heard, waiting = [], []
    speech = Hears(*words)
    it = Listener(speech, lambda text, ms: heard.append(text), lambda on: None,
                  patience=lambda text: patience(text, text in {"scroll down", "open notepad"}), on_waiting=waiting.append, **more)  # fmt: skip
    it.start()
    for part in sound:
        for start in range(0, len(part), 480) if isinstance(part, np.ndarray) else ():
            it.feed(part[start : start + 480])
        if isinstance(part, str):
            it._sound.put(part)
    it.close()
    return heard, waiting


def test_his_own_example_arrives_as_one_order():
    words = ("Could you", "format", "using Markdown in the notepad")
    heard, waiting = listen(words, word(1), quiet(1.2), word(2), quiet(1.2), word(3), quiet(1.0))
    assert heard == ["Could you format using Markdown in the notepad"]
    assert waiting[:2] == ["Could you", "Could you format"]


def test_a_short_order_comes_at_once_and_half_a_one_after_a_while():
    assert listen(["scroll down"], word(1), quiet(0.5))[0] == ["scroll down"]
    assert listen(["put this on the"], word(1), quiet(2.0))[0] == []
    assert listen(["put this on the"], word(1), quiet(3.2))[0] == ["put this on the"]
    assert listen(["format this text"], word(1), quiet(0.6))[0] == []
    assert listen(["format this text"], word(1), quiet(1.0))[0] == ["format this text"]


def test_stop_drops_what_was_held_and_a_new_start_replaces_it():
    assert listen(["open a", "stop"], word(1), quiet(1), word(2), quiet(0.6))[0] == ["stop"]
    again = {"starts_over": lambda text: text.startswith("scroll")}
    assert listen(["open a", "scroll down"], word(1), quiet(1), word(2), quiet(0.6), **again)[0] == ["scroll down"]
    both = listen(["format this text", "scroll down"], word(1), quiet(0.6), word(2), quiet(0.6), **again)[0]
    assert both == ["format this text", "scroll down"]  # the first one was complete


def test_letting_go_of_the_key_ends_the_wait_and_muting_drops_it():
    assert listen(["open a"], word(1), quiet(0.6), "flush")[0] == ["open a"]
    assert listen(["open a"], word(1), quiet(0.6), "drop")[0] == []


async def test_the_rest_of_a_sentence_joins_the_order_it_belongs_to():
    async with Rig([say({"do": "wait", "ms": 300}), say({"do": "done"})]) as rig:
        loop = asyncio.get_running_loop()
        voice = VoiceControl(Config(), rig.engine, rig.engine.events, loop.call_soon_threadsafe, Hears())
        voice._heard("Could you", 1)
        assert not rig.engine.busy and rig.of("say")[-1]["text"] == "Yes?"
        voice._heard("Format this text.", 1)
        await rig.until(lambda: rig.model.requests)
        voice._heard("using Markdown", 1)
        await rig.finish()
        assert "Format this text using Markdown" in rig.model.requests[-1].user
        voice._heard("using bold", 1)  # nothing is running, so it stands alone
        await rig.finish()
        assert rig.of("heard")[-1]["text"] == "using bold" and "Markdown using bold" not in rig.model.requests[-1].user


async def test_it_knows_which_orders_are_complete():
    async with Rig() as rig:
        assert rig.engine.knows("scroll down") and rig.engine.knows("open notepad") and not rig.engine.knows("press send")
        rig.engine.prewarm()
        await rig.until(lambda: rig.engine.glance.seen())
        assert rig.engine.knows("press send") and not rig.engine.knows("format this")




@pytest.mark.parametrize("text", [
    "I want to draw", "let's open", "draw me", "put this", "make it", "draw a red", "draw a big red", "Jewelry.", "Erm.", "Okay.",
])  # fmt: skip
def test_more_halves_wait_long(text):
    assert patience(text, known=False) == LONG


@pytest.mark.parametrize("text", ["faster", "again", "bigger", "read what it says", "draw a house"])
def test_short_wholes_do_not(text):
    assert patience(text, known=False) == A_MOMENT


def test_breathing_is_not_the_rest_of_the_sentence():
    words = ("draw a", "Thank you. Thank you.", "house")
    assert listen(words, word(1), quiet(0.8), word(2), quiet(0.8), word(3), quiet(1.2))[0][0].endswith("house")
    assert listen(words[:2], word(1), quiet(0.8), word(2), quiet(3))[0] == ["draw a"]


async def test_a_correction_after_half_a_sentence_starts_over():
    async with Rig() as rig:
        voice = VoiceControl(Config(), rig.engine, rig.engine.events, lambda *a: None, Hears())
        assert voice._starts_over("No, open Notepad.") and voice._starts_over("Actually, scroll down")
        assert not voice._starts_over("no the left one") and not voice._starts_over("second screen")


async def test_a_yes_is_taken_at_once_only_when_one_was_asked_for():
    async with Rig([say({"do": "click", "id": 5})]) as rig:
        voice = VoiceControl(Config(), rig.engine, rig.engine.events, lambda *a: None, Hears())
        assert voice._patience("Okay.") == LONG
        rig.engine.submit("off it goes")
        await rig.until_asked()
        assert voice._patience("Okay.") == 0 and voice._accept("Yeah.") is None  # nobody spoke this task
        voice.attention.wake()
        assert voice._accept("Yeah.") == "Yeah."
        rig.engine.submit("Yeah.")
        await rig.finish()
        assert rig.done == ["click Send"]
