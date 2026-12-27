"""Words that were heard but have not run: dropped by a stop or by muting. And what happens when recognition fails."""

import asyncio
import threading
import time

from helpers import Rig
from test_early import frames, until
from test_endings import Hears, word
from test_parts import quiet

from groundjump.config import Config
from groundjump.voice import whisper
from groundjump.voice.control import VoiceControl
from groundjump.voice.listener import Listener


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
        voice._wanted = True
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
