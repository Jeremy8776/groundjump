"""The open microphone: who is being spoken to, muting, and choosing a microphone."""

import asyncio

import numpy as np
import pytest
from helpers import Rig
from test_parts import quiet, tone

from slipstream.cli import _config, _parser
from slipstream.config import Config
from slipstream.voice import control as control_module
from slipstream.voice.attention import WINDOW_SECONDS, Attention, addressed
from slipstream.voice.base import SAMPLE_RATE, Transcriber, VoiceError
from slipstream.voice.control import VoiceControl
from slipstream.voice.listener import Listener
from slipstream.voice.microphones import Microphone, listing, pick, remember, remembered
from slipstream.voice.segmenter import Segmenter
from slipstream.voice.whisper import is_echo


@pytest.mark.parametrize(
    ("heard", "order"),
    [
        ("Slipstream, press send.", "press send."), ("Hey slip stream open notepad", "open notepad"),
        ("Hay slipstream scroll down.", "scroll down."), ("Sleepstream Yes", "Yes"), ("Slipstream.", ""),
        ("Hayslipstream open the folder.", "open the folder."), ("Hase lips dream open the folder", "open the folder"),
        ("Slickstream Press New Game", "Press New Game"), ("Um, hi, slip stream, undo", "undo"),
        ("I told her to press send", None), ("Slipstreaming is fun", None), ("Livestream starts now", None), ("", None),
        ("The stream is down", None), ("Select the string", None), ("Please press send", None),
    ],
)  # fmt: skip
def test_the_name(heard, order):
    assert addressed(heard, "slipstream") == order


def test_a_short_name_is_compared_by_spelling():
    assert addressed("Mary, scroll down", "mary") == "scroll down"
    assert addressed("More of that", "mary") is None


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def test_the_name_can_be_left_out_for_a_short_while():
    clock = Clock()
    attention = Attention("slipstream", clock)
    assert attention.order("press send") is None
    assert attention.order("Slipstream.") is None  # only wakes it
    assert attention.order("press send") == "press send"
    assert attention.order("Thank you.") is None  # what Whisper writes for noise
    clock.now += WINDOW_SECONDS + 1
    assert attention.order("press send") is None
    assert attention.order("Stop!") == "Stop!"


def test_the_user_can_see_what_happened():
    woke, ignored = [], []
    attention = Attention("slipstream", Clock(), on_wake=lambda: woke.append(1), on_ignored=ignored.append)
    attention.order("press send")
    attention.order("Thank you.")
    attention.order("Slipstream")
    assert ignored == ["press send"] and woke == [1]


def test_a_misheard_name_is_not_an_order():
    woke = []
    attention = Attention("slipstream", Clock(), on_wake=lambda: woke.append(1))
    assert attention.order("TipStream") is None and woke == []  # not awake, so it means nothing
    attention.order("Slipstream")
    assert attention.order("TipStream") is None and woke == [1, 1]
    assert attention.order("press Bold") == "press Bold" and attention.order("scroll down") == "scroll down"


def test_a_quiet_microphone_is_heard():
    cutter, sound = Segmenter(), np.concatenate([quiet(4), tone(0.6) * 0.02, quiet(0.6)])
    assert len(cutter.feed(sound)) == 1


def test_whisper_is_not_asked_about_sounds_that_are_not_speech():
    class Deaf(Says):
        def is_speech(self, audio):
            return False

    asked = []
    listener = Listener(Deaf(), lambda *a: asked.append(a), lambda on: None, on_speech=lambda: asked.append(1))
    listener.start()
    listener.feed(np.concatenate([tone(0.5), quiet(0.6)]))
    listener.close()
    assert asked == []


def test_a_yes_to_somebody_else_approves_nothing():
    clock = Clock()
    attention = Attention("slipstream", clock)
    assert attention.order("yes", confirming=True) is None
    assert attention.order("Slipstream, yes", confirming=True) == "yes"
    assert attention.order("what a day", confirming=True) is None
    assert attention.order("no", confirming=True) == "no"


def test_hints_written_out_for_noise_are_dropped():
    hints = ["New game", "Top left", "Send"]
    assert is_echo("New game, Top left, Send", hints) and is_echo("New game, Top", hints)
    assert not is_echo("New game", hints) and not is_echo("press Send", hints) and not is_echo("hello", [])


def test_a_noisy_room_stops_counting_as_speech():
    cutter, noise = Segmenter(), np.random.default_rng(0)
    fan = noise.normal(0, 0.03, SAMPLE_RATE * 10).astype(np.float32)
    for start in range(0, len(fan), 480):
        cutter.feed(fan[start : start + 480])
    sound = fan + np.concatenate([quiet(2), tone(1) * 2, quiet(7)])
    pieces = []
    for start in range(0, len(sound), 480):
        pieces += cutter.feed(sound[start : start + 480])
    assert len(pieces) == 1 and len(pieces[0]) / SAMPLE_RATE < 2


MICS = [Microphone(4, "Headset (A)"), Microphone(7, "Webcam (B)"), Microphone(9, "Headset")]


def test_picking_a_microphone(tmp_path):
    assert pick("2", MICS).device == 7 and pick("webcam", MICS).device == 7
    assert pick("headset", MICS).device == 9  # the exact name wins
    for wrong in ("9", "phone", "", "b)x"):
        with pytest.raises(VoiceError, match="no microphone"):
            pick(wrong, MICS)
    with pytest.raises(VoiceError, match="more than one"):
        pick("head", MICS)
    assert "* 2. Webcam (B)" in listing(MICS, "Webcam (B)") and "* default" in listing(MICS, "")
    file = tmp_path / "new" / "mic.txt"
    assert remembered(file) == ""
    remember("Webcam (B)", file)
    assert remembered(file) == "Webcam (B)"


def test_listening_is_open_unless_push_is_chosen(monkeypatch):
    monkeypatch.setattr("slipstream.cli.remembered", lambda: "Webcam (B)")
    monkeypatch.setattr("slipstream.cli.model_choice.remembered", lambda: "")
    monkeypatch.setattr("slipstream.cli.load", lambda path: Config())
    read = lambda *args: _config(_parser().parse_args(args)).voice  # noqa: E731
    assert (read().listen, read().microphone) == ("open", "Webcam (B)")
    assert read("--listen", "push").listen == "push" and read("--mic", "headset").microphone == "headset"


class Says(Transcriber):
    name = "says"

    def __init__(self):
        self.next = []

    def prepare(self): ...

    def transcribe(self, audio, hints):
        assert hints == []
        return self.next.pop(0)


@pytest.fixture
def no_hardware(monkeypatch):
    """The microphone "opens" without touching a real one."""
    opened = []

    def open_(self):
        if self._stream is None:
            self._stream = type("Fake", (), {"stop": lambda s: None, "close": lambda s: None})()
            opened.append(self._device)

    monkeypatch.setattr("slipstream.voice.listener.Listener._open", open_)
    monkeypatch.setattr(control_module, "microphones", lambda refresh=False: MICS)
    monkeypatch.setattr(control_module, "SILENT_SECONDS", 0)
    saved = []
    monkeypatch.setattr(control_module, "remember", saved.append)
    return opened, saved


async def test_speaking_muting_and_changing_the_microphone(no_hardware):
    opened, saved = no_hardware
    async with Rig([]) as rig:
        loop, speech = asyncio.get_running_loop(), Says()
        config = Config()
        config.voice.microphone = "gone"
        voice = VoiceControl(config, rig.engine, rig.engine.events, loop.call_soon_threadsafe, speech)
        heard, modes, said = [], [], []
        rig.engine.events.sinks.append(
            lambda e: {"heard": heard, "voice": modes, "say": said}.get(e["type"], []).append(e)
        )
        await voice.start()
        assert opened == [None] and modes[-1]["mode"] == "open"  # not there any more, so the default

        async def speak(text):
            speech.next.append(text)
            voice.listener.feed(np.concatenate([tone(0.5), quiet(0.6)]))
            await asyncio.sleep(0.15)
            await rig.engine.wait()

        await speak("press Bold")
        assert heard == []
        await speak("Slipstream, scroll down")
        await speak("scroll up")
        assert [e["text"] for e in heard] == ["scroll down", "scroll up"]

        voice.attention._until = 0  # the ten seconds are over
        assert voice._accept("no, the other one") is None
        rig.engine.submit("write something long")  # no reply left, but it is busy for now
        assert rig.engine.busy and voice._accept("no, the other one") == "no, the other one"
        await rig.engine.wait()

        assert voice.command("mic 2") and not voice.command("mice are nice")
        await asyncio.sleep(0.1)
        assert opened == [None, 7] and saved == ["Webcam (B)"]
        voice.command("mic phone")
        await asyncio.sleep(0.1)
        assert opened[-1] == 7 and "no microphone" in said[-1]["text"] and len(saved) == 1

        voice.key(True)
        voice.key(False)
        await asyncio.sleep(0.1)
        assert modes[-1]["mode"] == "muted" and voice.listener._stream is None
        voice.close()
