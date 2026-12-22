"""Starting the first step of a sentence while the user is still saying the rest."""

import asyncio
import time

import numpy as np
import pytest
from helpers import Rig, mail, say
from test_early import frames, until
from test_endings import Hears, word
from test_parts import quiet

from groundjump.config import Config
from groundjump.core.ahead import early_plan, first_step, rest_of
from groundjump.core.elements import Snapshot, Window
from groundjump.voice.control import VoiceControl
from groundjump.voice.listener import Listener

APPS = {"notepad", "paint", "factory reset", "uninstall notes"}


def starts(text, platform=None):
    """What would run early, as short text, or None."""
    platform = platform or mail()
    actions = early_plan(first_step(text), platform.snapshot(), platform.shortcuts, lambda name: name.casefold() in APPS)
    return actions[0].short() if actions else None


@pytest.mark.parametrize(("heard", "step"), [
    ("Open Notepad and then", "Open Notepad"), ("open notepad, then write a", "open notepad"), ("scroll down and press", "scroll down"),
    ("open notepad and go", "open notepad"),
    ("Scroll down, open", "Scroll down"), ("please open notepad and type hello", "please open notepad"),
    ("open drag and drop and then", "open drag and drop"),
    # not clear yet, or not any more
    ("open notepad", ""), ("open notepad and", ""), ("open notepad and wordpad", ""), ("open notepad and th", ""), ("then", ""),
    ("open notepad, no, open paint", ""), ("open notepad and then no wait", ""), ("don't open notepad and then", ""),
    ("if it rains open notepad and then", ""), ("open notepad when it is done and then", ""), ("", ""),
])  # fmt: skip
def test_the_first_step_is_complete_once_the_next_one_begins(heard, step):
    assert first_step(heard) == step


def test_only_opening_focusing_and_scrolling_may_start_early():
    platform = mail()
    platform.others = [Window(2, "Letters", "writer")]
    assert starts("open notepad and then") and starts("scroll down and then") and starts("switch to letters and then", platform)
    for order in (
        "press send", "press bold", "type hello", "set subject to lunch", "press enter", "press delete", "undo", "save", "go back",
        "open github.com", "minimise this", "put this on the left", "circle send", "go to bold", "press bold twice",
        "open factory reset", "open uninstall notes", "write Andrew an email", "open something unknown", "delete the draft",
    ):  # fmt: skip
        assert starts(f"{order} and then") is None, order


def test_scrolling_waits_until_the_screen_has_been_read():
    assert early_plan("scroll down", Snapshot(None), {}, lambda name: False) is None


@pytest.mark.parametrize(("sentence", "rest"), [
    ("Open Notepad and then type hello.", ["type hello."]), ("open notepad, then scroll down then scroll up", ["scroll down", "scroll up"]),
    ("Open Notepad.", []), ("open notepad and then", []), ("open notepad and then stop", []),
    ("open notepad and then, no, open paint", ["no, open paint"]),
    ("open paint and then type hello", None), ("please do something else", None),
])  # fmt: skip
def test_the_rest_of_the_sentence(sentence, rest):
    assert rest_of(sentence, "open notepad") == rest


# ---------------------------------------------------------------- the engine


async def test_the_first_step_runs_before_the_sentence_ends_and_only_once():
    async with Rig() as rig:
        assert rig.engine.begin("open notepad")
        await rig.until(lambda: rig.done == ["open notepad"])
        assert rig.engine.busy and not rig.engine.working and not rig.engine.could_begin("scroll down and then")
        rig.engine.submit("Open Notepad and then press bold", begun=True)
        assert (await rig.finish())["ok"]
        assert rig.done == ["open notepad", "click Bold"] and not rig.model.requests
        assert "before the sentence was complete" in rig.of("finished")[-1]["timing"]


async def test_the_model_gets_the_whole_sentence_and_knows_what_was_done():
    async with Rig([say({"do": "done"})]) as rig:
        rig.engine.begin("open notepad")
        await rig.until(lambda: rig.done)
        rig.engine.submit("open notepad and then write a poem", begun=True)
        await rig.finish()
        asked = rig.model.requests[0].user
        assert "The user said: open notepad and then write a poem" in asked
        assert '{"do": "open", "app": "notepad"} -> ok' in asked and "while the user was still speaking" in asked


async def test_a_correction_after_the_step_is_followed():
    async with Rig([say({"do": "done"})]) as rig:
        rig.engine.begin("scroll down")
        await rig.until(lambda: rig.done)
        rig.engine.submit("scroll down and then, no, scroll up", begun=True)
        await rig.finish()
        assert rig.done == ["scroll down 4", "scroll up 4"]
        rig.engine.begin("scroll down")
        await rig.until(lambda: len(rig.done) == 3)
        rig.engine.submit("scroll down and then no, the other one", begun=True)
        await rig.finish()
        assert "no, the other one" in rig.model.requests[0].user and "corrects it" in rig.model.requests[0].user


async def test_a_sentence_that_was_heard_differently_in_the_end_runs_as_a_whole():
    async with Rig() as rig:
        rig.engine.begin("scroll up")
        await rig.until(lambda: rig.done)
        rig.engine.submit("scroll down then press bold", begun=True)
        await rig.finish()
        assert rig.done == ["scroll up 4", "scroll down 4", "click Bold"]


async def test_nothing_that_is_not_harmless_runs_even_when_it_is_asked_for():
    async with Rig() as rig:
        for step in ("press send", "type hello", "press bold"):
            rig.engine.begin(step)
            await rig.until(lambda: rig.engine.live.snap)
            await asyncio.sleep(0.02)
            assert rig.done == [] and not rig.of("confirm")
            rig.engine.nothing_more()
            assert (await rig.finish())["ok"]
        assert rig.done == []


async def test_a_step_that_needs_a_yes_is_asked_about_only_at_the_end():
    async with Rig() as rig:
        rig.engine.begin("scroll down")
        await rig.until(lambda: rig.done)
        assert not rig.of("confirm")
        rig.engine.submit("scroll down and then press send", begun=True)
        assert "Send" in await rig.until_asked()
        rig.engine.submit("no")
        await rig.finish()
        assert rig.done == ["scroll down 4"]


async def test_stop_in_the_middle_of_a_sentence_drops_the_rest_of_it():
    async with Rig() as rig:
        rig.engine.begin("scroll down")
        await rig.until(lambda: rig.done)
        rig.engine.stop()
        assert (await rig.finish())["state"] == "stopped"
        rig.engine.submit("scroll down and then press bold", begun=True)
        assert not rig.engine.busy
        await rig.order("press bold")  # the next sentence is a new one
        assert rig.done == ["scroll down 4", "click Bold"]


async def test_a_typed_order_meanwhile_is_not_lost():
    async with Rig() as rig:
        rig.engine.begin("scroll down")
        await rig.until(lambda: rig.done)
        rig.engine.submit("press bold")
        await rig.finish()
        assert rig.done == ["scroll down 4", "click Bold"]


async def test_never_in_careful_mode_nor_during_another_task():
    async with Rig(careful=True) as rig:
        assert not rig.engine.could_begin("open notepad and then") and not rig.engine.begin("open notepad")
    async with Rig([say({"do": "wait", "ms": 300})]) as rig:
        assert rig.engine.could_begin("open notepad and then") == "open notepad"
        rig.engine.submit("write a poem")
        assert not rig.engine.could_begin("open notepad and then") and not rig.engine.begin("open notepad")


# -------------------------------------------------------------- the listener


class Talk:
    """The listener with a made-up transcriber, and the order in which things happened."""

    def __init__(self, *words, yes=first_step, ms=100.0, **more):
        self.log, self.speech = [], Hears(*words)
        self.it = Listener(
            self.speech, lambda text, ms: self.log.append(f"order {text}"), lambda on: None,
            begins=self._begins, on_nothing=lambda: self.log.append("nothing"), **more,
        )  # fmt: skip
        self._yes = yes
        self.it.last_ms = ms
        self.it.start()

    def _begins(self, order):
        step = self._yes(order)
        if step:
            self.log.append(f"begin {step}")
        return bool(step)

    def say(self, *sounds):
        for sound in sounds:
            for frame in frames(sound):
                self.it.feed(frame)
                time.sleep(0.0005)


def test_a_step_begins_in_the_middle_of_speech_without_any_pause():
    talk = Talk("scroll down", "and then", "press bold")
    talk.say(word(1), word(2, 0.6))
    until(lambda: talk.log)
    assert talk.log == ["begin scroll down"] and talk.it._segmenter.hearing
    talk.say(word(3), quiet(0.6))
    talk.it.close()
    assert talk.log == ["begin scroll down", "order scroll down and then press bold"]  # once, and then all of it


def test_a_slow_computer_still_has_the_short_pauses_in_a_sentence():
    talk = Talk("scroll down and then", "press bold", ms=800.0)
    talk.say(word(1, 1.5))
    assert talk.speech.asked == 0  # never in the middle of speech
    talk.say(quiet(0.2))
    until(lambda: talk.log)
    talk.say(word(2), quiet(0.6))
    talk.it.close()
    assert talk.log == ["begin scroll down", "order scroll down and then press bold"]


def test_a_sentence_cut_by_a_pause_is_still_one():
    talk = Talk("scroll down", "then press bold", patience=lambda text: 2.0 if text == "scroll down" else 0.0)
    talk.say(word(1), quiet(0.6), word(2, 1.2))
    until(lambda: talk.log)
    assert talk.log == ["begin scroll down"]
    talk.say(quiet(0.6))
    talk.it.close()
    assert talk.log[1:] == ["order scroll down then press bold"]


def test_a_sentence_that_comes_to_nothing_says_so_once():
    talk = Talk("scroll down and then", accept=lambda text: None)
    talk.say(word(1, 1.5), quiet(0.6))
    until(lambda: "nothing" in talk.log)
    talk.say(quiet(0.5))
    talk.it.close()
    assert talk.log == ["begin scroll down", "nothing"]


def test_muting_in_the_middle_ends_it_too():
    talk = Talk("scroll down and then")
    talk.say(word(1, 1.5))
    until(lambda: talk.log)
    talk.it._sound.put("drop")
    talk.it.close()
    assert talk.log == ["begin scroll down", "nothing"]


def test_talk_that_is_not_for_it_is_soon_left_alone():
    talk = Talk("and then", preview=lambda text: None, accept=lambda text: None)
    talk.say(np.full(16000 * 6, 0.01, np.float32))
    talk.it.close()
    assert talk.speech.asked <= 3 and talk.log == []  # two tries, and the sentence itself


async def test_from_the_microphone_to_the_screen():
    """The voice control with the real engine: the name, the early step, and the sentence that follows."""
    async with Rig() as rig:
        speech = Hears("Groundjump,", "scroll down and then", "press bold")
        voice = VoiceControl(Config(), rig.engine, rig.engine.events, asyncio.get_running_loop().call_soon_threadsafe, speech)
        voice.listener.last_ms = 50.0
        voice.listener.start()

        async def speak(*sounds):
            for sound in sounds:
                for frame in frames(sound):
                    voice.listener.feed(frame)
                    await asyncio.sleep(0.001)

        await speak(word(1), word(2, 1.5))
        await rig.until(lambda: rig.done)
        assert rig.done == ["scroll down 4"] and voice.listener._segmenter.hearing and not rig.of("heard")
        await speak(word(3), quiet(1.2))
        await rig.until(lambda: rig.of("finished"))
        assert rig.done == ["scroll down 4", "click Bold"]
        assert [e["text"] for e in rig.of("heard")] == ["scroll down and then press bold"]
        voice.close()
