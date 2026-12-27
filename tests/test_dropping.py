"""Words that were heard but have not run: dropped by a stop or by muting. And what happens when recognition fails."""

import asyncio
import threading
import time

import numpy as np
from helpers import Rig, say
from test_early import frames, until
from test_endings import Hears, word
from test_parts import quiet

from groundjump.config import Config
from groundjump.voice import whisper
from groundjump.voice.control import VoiceControl
from groundjump.voice.listener import Listener
from groundjump.voice.segmenter import Segmenter


class Talk:
    def __init__(self, speech, **more):
        self.log = []
        self.it = Listener(
            speech, lambda text, ms: self.log.append(text), lambda on: None, early=False,
            on_dropped=lambda: self.log.append("dropped"), on_trouble=lambda text: self.log.append(f"! {text}"), **more,
        )  # fmt: skip
        self.it.start()

    def say(self, *sounds):
        for sound in sounds:
            for frame in frames(sound):
                self.it.feed(frame)


class Slow(Hears):
    """Recognises only when it may."""

    def __init__(self, *words):
        super().__init__(*words)
        self.busy, self.go = threading.Event(), threading.Event()

    def transcribe(self, audio, hints):
        self.busy.set()
        assert self.go.wait(2)
        return super().transcribe(audio, hints)


def test_a_held_sentence_is_dropped_and_the_next_one_is_heard():
    talk = Talk(Hears("open the", "scroll down"), patience=lambda text: 1.0 if text == "open the" else 0.0)
    talk.say(word(1), quiet(0.6))
    until(lambda: talk.it._held is not None)
    talk.it.drop()
    talk.say(quiet(2))
    until(lambda: talk.log)
    talk.say(word(2), quiet(0.6))
    talk.it.close()
    assert talk.log == ["dropped", "scroll down"]


def test_words_that_are_being_recognised_are_dropped_and_so_is_the_sound_behind_them():
    speech = Slow("press save", "scroll down", "go back")
    talk = Talk(speech)
    talk.say(word(1), quiet(0.6), word(2), quiet(0.6))
    assert speech.busy.wait(2)
    talk.it.drop()
    talk.say(word(3), quiet(0.6))
    speech.go.set()
    until(lambda: talk.log)
    talk.it.close()
    assert talk.log == ["go back"]


def spoken(talk, *sounds):
    """And wait until the voice thread has dealt with it."""
    talk.say(*sounds)
    until(talk.it._sound.empty)
    time.sleep(0.02)


def test_the_rest_of_a_sentence_that_was_stopped_is_no_order():
    talk = Talk(Hears("no don't", "scroll down", "go back"))
    spoken(talk, word(1))
    talk.it.drop()
    spoken(talk, word(2), quiet(0.2), word(2), quiet(0.6))  # a gap between words is not a pause
    assert talk.log == []
    spoken(talk, word(3), quiet(0.6))  # after a real pause it is a new order
    talk.it.close()
    assert talk.log == ["go back"]


def test_a_stop_in_the_gap_between_two_words_counts_as_in_the_middle():
    talk = Talk(Hears("no don't", "scroll down", "go back"))
    spoken(talk, word(1), quiet(0.2))
    talk.it.drop()
    spoken(talk, word(2), quiet(0.6))
    talk.it.close()
    assert talk.log == []


def test_a_sentence_that_began_while_an_older_one_was_recognised_is_not_run_from_its_middle():
    speech = Slow("press save", "no don't", "scroll down")
    talk = Talk(speech)
    talk.say(word(1), quiet(0.6))
    assert speech.busy.wait(2)
    talk.say(word(2))
    talk.it.drop()
    speech.go.set()
    spoken(talk, word(3), quiet(0.6))
    talk.it.close()
    assert talk.log == []


def test_a_long_talk_that_was_stopped_is_thrown_away_up_to_its_pause():
    talk = Talk(Hears("a", "b"))
    spoken(talk, word(1))
    talk.it.drop()
    spoken(talk, word(1, 25), quiet(0.6), word(2), quiet(0.6))  # longer than the longest piece
    talk.it.close()
    assert talk.log == ["b"]


def test_a_second_stop_in_the_same_long_sentence_changes_nothing():
    cutter = Segmenter(max_s=1)
    cutter.feed(word(1))
    cutter.forget()
    while cutter._voiced:  # up to the longest piece, where it starts a new one in the middle of speech
        assert cutter.feed(word(1, 0.03)) == []
    cutter.forget()
    assert cutter.feed(np.concatenate([word(1), quiet(0.6)])) == []
    assert len(cutter.feed(np.concatenate([word(2), quiet(0.6)]))) == 1


def test_releasing_the_key_or_muting_ends_what_is_thrown_away():
    talk = Talk(Hears("no don't", "scroll down", "go back"))
    spoken(talk, word(1))
    talk.it.drop()
    talk.say(word(2))
    talk.it.cut_off()  # the release
    talk.say(word(3), quiet(0.6))
    until(lambda: talk.log)
    assert talk.log == ["go back"]
    spoken(talk, word(1))
    talk.it.listen(False)
    talk.say(word(3), quiet(0.6))  # it was opened again, a while later
    talk.it.close()
    assert talk.log == ["go back", "go back"]


async def test_the_stop_key_in_the_middle_of_a_sentence_and_a_spoken_stop_with_an_order_behind_it():
    for listen in ("open", "push"):
        async with Rig([say({"do": "wait", "ms": 3000})] * 3) as rig:
            config = Config()
            config.voice.listen = listen
            speech = Hears("no don't", "scroll down", "stop", "scroll up instead")
            voice = VoiceControl(config, rig.engine, rig.engine.events, asyncio.get_running_loop().call_soon_threadsafe, speech)
            voice.listener.start()

            async def speak(*sounds, voice=voice):
                for sound in sounds:
                    for frame in frames(sound):
                        voice.listener.feed(frame)
                        await asyncio.sleep(0.001)

            voice._heard("tidy up my letter to Bob", 1)
            await rig.until(lambda rig=rig: rig.engine.busy)
            await speak(word(1))
            rig.engine.stop()  # the key
            await speak(word(2), quiet(0.6))
            await asyncio.sleep(0.05)
            assert rig.done == [] and len(rig.of("heard")) == 1, listen
            voice._heard("tidy up my letter to Ann", 1)
            await speak(word(3), quiet(0.6), word(4), quiet(1.2))
            await rig.until(lambda rig=rig: [e["text"] for e in rig.of("heard")][-2:] == ["stop", "scroll up instead"])
            voice.close()


def test_muting_drops_them_as_well():
    speech = Slow("press save")
    talk = Talk(speech)
    talk.say(word(1), quiet(0.6))
    assert speech.busy.wait(2)
    talk.it.listen(False)
    speech.go.set()
    talk.it.close()
    assert talk.log == []


def test_no_first_step_begins_after_a_drop():
    begun = []
    talk = Talk(Hears("scroll down"), begins=lambda text: begun.append(text) or True)
    talk.it.generation += 1  # as in `drop`, before the voice thread has come to it
    assert talk.it._begin("scroll down and then") is False and begun == []
    talk.it.generation -= 1
    assert talk.it._begin("scroll down and then") and begun
    talk.it.close()


async def test_words_on_their_way_to_the_engine_are_dropped_and_a_spoken_stop_keeps_the_next_words():
    async with Rig() as rig:
        voice = VoiceControl(Config(), rig.engine, rig.engine.events, asyncio.get_running_loop().call_soon_threadsafe, Hears())
        voice.listener.wanted = True
        assert rig.engine.on_stop == voice.drop  # the engine calls it for every stop
        voice._heard("scroll down", 1, voice.listener.generation)
        await rig.engine.wait()
        assert rig.done == ["scroll down 4"]
        old = voice.listener.generation
        voice.drop()
        voice._heard("scroll down", 1, old)
        voice._begin("scroll down", old)
        assert not rig.engine.busy and rig.of("say")[-1]["text"] == "OK, I will not do that."
        rig.engine.submit = lambda text, **more: voice.drop()  # what the engine does for "stop"
        before = voice.listener.generation
        voice._heard("stop", 1, before)
        assert voice.listener.generation == before
        voice.drop()  # from a key
        assert voice.listener.generation == before + 1


# ------------------------------------------------------ recognition that fails


class Fails(Hears):
    """Raises for the first `times` tries. `models`: how many it can fall back to."""

    def __init__(self, *words, times, models=0):
        super().__init__(*words)
        self.times, self.models, self.tries = times, models, 0

    def transcribe(self, audio, hints):
        self.tries += 1
        if self.tries <= self.times:
            raise RuntimeError("CUDA failed with error out of memory")
        return super().transcribe(audio, hints)

    def fall_back(self):
        self.models, more = self.models - 1, self.models > 0
        self.name = "Whisper small"
        return more


def heard(speech, sentences=1):
    talk = Talk(speech)
    for n in range(1, sentences + 1):
        talk.say(word(n), quiet(0.6))
    talk.it.close()
    return talk.log


def test_a_short_failure_costs_nothing():
    assert heard(Fails("scroll down", times=1)) == ["scroll down"]


def test_the_next_model_takes_over_and_the_order_is_not_lost():
    (told, order, after) = heard(Fails("scroll down", "scroll down go back", times=3, models=2), sentences=2)
    assert told.startswith("! ") and "Whisper small" in told and order == "scroll down" and "go back" in after


def test_a_failure_that_stays_is_said_once():
    speech = Fails("scroll down", "b", "c", times=99)
    talk = Talk(speech)
    for n in (1, 2, 3):
        talk.say(word(n), quiet(0.6))
    until(lambda: speech.tries == 6)  # each sentence twice
    talk.it.close()
    assert len(talk.log) == 1 and "Type your order" in talk.log[0]


def test_it_is_said_again_when_it_failed_worked_and_failed_again():
    speech = Fails("scroll down", times=0)
    log = []
    listener = Listener(speech, lambda text, ms: log.append(text), lambda on: None, on_trouble=lambda text: log.append("!"))
    listener.start()
    for fails in (True, False, True):
        speech.tries, speech.times = 0, 99 if fails else 0
        before = len(log)
        for frame in frames(np.concatenate([word(1), quiet(0.2)])):
            listener.feed(frame)
        until(lambda: listener._early is not None and listener._early.result.done())
        listener.feed(quiet(0.6))
        until(lambda before=before: len(log) > before)
    listener.close()
    assert log == ["!", "scroll down", "!"]


def test_whisper_falls_back_down_the_same_list(monkeypatch):
    monkeypatch.setattr(whisper, "installed", lambda: {"large-v3-turbo", "small"})
    monkeypatch.setattr(whisper, "graphics_card", lambda: True)
    loaded, broken = [], {("small", "cuda")}

    def load(self, size, device):
        if (size, device) in broken:
            raise RuntimeError("out of memory")
        loaded.append((size, device))
        self._model, self.size = object(), size

    monkeypatch.setattr(whisper.WhisperTranscriber, "_load", load)
    speech = whisper.WhisperTranscriber()
    speech.prepare()
    assert speech.fall_back() and loaded == [("large-v3-turbo", "cuda"), ("small", "cpu")]
    assert not speech.fall_back() and speech._model  # nothing below it, so it stays
    chosen = whisper.WhisperTranscriber("small", device="cpu")
    chosen.prepare()
    assert not chosen.fall_back()  # what the user chose is kept to


def test_the_microphone_control_shows_the_trouble():
    async def run():
        async with Rig() as rig:
            speech = Fails("scroll down", times=99)
            voice = VoiceControl(Config(), rig.engine, rig.engine.events, asyncio.get_running_loop().call_soon_threadsafe, speech)
            voice.listener.start()
            for frame in frames(word(1)):
                voice.listener.feed(frame)
            voice.listener.feed(quiet(0.6))
            await rig.until(lambda: rig.of("say"))
            assert "could not turn your speech into text" in rig.of("say")[0]["text"]
            voice.close()

    started = time.monotonic()
    asyncio.run(run())
    assert time.monotonic() - started < 5
