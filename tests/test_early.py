"""Recognising early in a pause, and ending the pause sooner after a complete, known order."""

import time

import numpy as np
from test_endings import Hears, word
from test_parts import quiet

from groundjump.voice.attention import Attention
from groundjump.voice.endings import patience
from groundjump.voice.listener import Listener
from groundjump.voice.segmenter import FRAME, Segmenter

KNOWN = {"scroll down", "open notepad"}


def frames(sound):
    return [sound[start : start + FRAME] for start in range(0, len(sound), FRAME)]


def until(check, seconds=2.0):
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "it never happened"
        time.sleep(0.002)


class Rig:
    """A listener with a made-up transcriber. Records what reaches the user and how often things ran."""

    def __init__(self, *words, hints=list, **more):
        self.speech = Hears(*words)
        self.heard, self.ms, self.accepted, self.previewed, self.waiting = [], [], [], [], []

        def accept(text):
            self.accepted.append(text)
            return text

        def preview(text):
            self.previewed.append(text)
            return text

        self.it = Listener(
            self.speech, self._order, lambda on: None, accept=accept, preview=preview, hints=hints,
            patience=lambda text: patience(text, text in KNOWN), on_waiting=self.waiting.append, **more,
        )  # fmt: skip
        self.it.start()

    def _order(self, text, ms):
        self.heard.append(text)
        self.ms.append(ms)

    def say(self, *parts):
        for part in parts:
            for frame in frames(part):
                self.it.feed(frame)

    def early_done(self):
        """Or the piece has already ended, which "stop" may do on the next frame."""
        until(lambda: self.heard or (self.it._early is not None and self.it._early.result.done()))

    def close(self):
        self.it.close()
        return self.heard


def test_the_segmenter_hands_on_the_sound_early_once_per_pause():
    cutter = Segmenter()
    pieces = []
    for frame in frames(np.concatenate([word(1), quiet(0.2), word(1), quiet(0.6)])):
        pieces += cutter.cut(frame)
    first, second, final = pieces
    assert not first.final and not second.final and final.final
    assert first.serial == second.serial == final.serial
    assert first.spoken != second.spoken == final.spoken  # the user went on after the first
    assert np.array_equal(final.sound[: len(second.sound)], second.sound)
    assert len(second.sound) - second.spoken == 5 * FRAME  # 150 ms into the pause


def test_the_early_result_is_used_when_the_pause_completes():
    rig = Rig("format this text")
    rig.say(word(1), quiet(0.6))
    assert rig.close() == [] and rig.waiting == ["format this text"]  # it waits a moment for more
    assert rig.speech.asked == 1 and rig.accepted == ["format this text"]


def test_going_on_throws_the_early_result_away():
    rig = Rig("open a", "blank notepad")
    rig.say(word(1), quiet(0.2))
    rig.early_done()
    rig.say(word(2), quiet(1.0))
    rig.it._sound.put("flush")
    assert rig.close() == ["open a blank notepad"]
    assert rig.accepted == ["open a blank notepad"]  # accept ran once, for the real piece only
    assert "open a" in rig.previewed and "open a" not in rig.waiting  # nothing shown for the early words


def test_a_known_order_ends_the_pause_sooner():
    rig = Rig("scroll down")
    rig.say(word(1), quiet(0.18))  # the word ends inside a frame
    rig.early_done()
    rig.say(quiet(0.15))  # about 330 ms in all, short of the usual 450
    until(lambda: rig.heard)
    assert rig.close() == ["scroll down"] and rig.speech.asked == 1


def test_anything_else_waits_for_the_whole_pause():
    rig = Rig("scroll down slowly please")
    rig.say(word(1), quiet(0.18))  # the word ends inside a frame
    rig.early_done()
    rig.say(quiet(0.2))
    time.sleep(0.05)
    assert rig.heard == [] and rig.it._segmenter.hearing
    rig.close()


def test_stop_ends_the_pause_as_soon_as_it_is_known():
    rig = Rig("stop")
    rig.say(word(1), quiet(0.18))  # the word ends inside a frame
    rig.early_done()
    rig.say(quiet(0.03))
    until(lambda: rig.heard)
    assert rig.close() == ["stop"]


def test_the_trace_shows_only_the_wait_after_the_pause():
    class Slow(Hears):
        def transcribe(self, audio, hints):
            time.sleep(0.1)
            return super().transcribe(audio, hints)

    rig = Rig("format this text")
    rig.it.transcriber = Slow("format this text")
    rig.say(word(1), quiet(0.18))  # the word ends inside a frame
    rig.early_done()
    rig.say(quiet(1.5))
    until(lambda: rig.heard)
    rig.close()
    late = Rig("format this text", early=False)
    late.it.transcriber = Slow("format this text")
    late.say(word(1), quiet(1.5))
    until(lambda: late.heard)
    late.close()
    assert rig.ms[0] < 50 and late.ms[0] >= 100


def test_no_early_tries_when_recognition_is_slow():
    rig = Rig("format this text")
    rig.it.last_ms = 5000
    rig.say(word(1), quiet(0.2))
    until(lambda: rig.it._sound.empty())
    time.sleep(0.02)
    assert rig.it._early is None
    rig.close()


def test_releasing_the_key_uses_the_early_result():
    rig = Rig("open a")
    rig.say(word(1), quiet(0.2))
    rig.early_done()
    rig.it._sound.put("flush")
    assert rig.close() == ["open a"] and rig.speech.asked == 1


def test_other_hints_mean_recognising_again():
    names = iter([["Send"], ["Send", "Save"], ["Send", "Save"]])
    rig = Rig("press save", hints=lambda: next(names))
    rig.say(word(1), quiet(0.2))
    rig.early_done()
    rig.it._sound.put("flush")
    assert rig.close() == ["press save"] and rig.speech.asked == 2


def test_a_louder_ending_means_recognising_again():
    rig = Rig("open a")
    rig.say(word(1), quiet(0.2))
    rig.early_done()
    rig.it.feed(np.full(FRAME // 2, 0.011, np.float32))  # half a frame, cut off by the key
    rig.it._sound.put("flush")
    rig.close()
    assert rig.speech.asked == 2


def test_peeking_wakes_nothing():
    woke, ignored = [], []
    attention = Attention("groundjump", on_wake=lambda: woke.append(1), on_ignored=ignored.append)
    assert attention.peek("Groundjump") is None and attention.peek("press send") is None
    assert attention.peek("Groundjump, press send") == "press send" and attention.peek("press send", awake=True) == "press send"
    assert woke == ignored == [] and attention.order("press send") is None and ignored == ["press send"]
