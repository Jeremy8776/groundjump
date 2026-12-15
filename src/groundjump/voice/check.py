"""`groundjump mic test`: shows what the chosen microphone picks up and what is made of it.

`groundjump mic compare` does the same with every installed speech model, to find the best for a voice.

Nothing is stored or sent, and no order is carried out.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np

from .. import naming
from ..config import load
from .attention import addressed
from .base import Transcriber, VoiceError
from .listener import Listener
from .microphones import microphones, pick, remembered
from .whisper import SIZES_MB, WhisperTranscriber, installed

SECONDS = 20


def decibels(audio: np.ndarray) -> float:
    return 20 * math.log10(max(float(np.sqrt(np.mean(audio * audio))), 1e-6)) if len(audio) else -120.0


class Meter(Transcriber):
    """Prints how loud each piece was and why it was or was not an order."""

    def __init__(self, inner: Transcriber, name: str, others: list[Transcriber] | None = None) -> None:
        self.inner, self.word, self.name = inner, name, inner.name
        self.others = others or []
        self.heard = self.named = 0

    def prepare(self) -> None:
        for each in (self.inner, *self.others):
            each.prepare()

    def transcribe(self, audio: np.ndarray, hints: list[str]) -> str:
        level = f"{decibels(audio):4.0f} dB"
        if not self.inner.is_speech(audio):
            print(f"  {level}  a sound, but not a voice")
            return ""
        self.heard += 1
        for each in (self.inner, *self.others):
            started = time.perf_counter()
            text = each.transcribe(audio, hints)
            took = (time.perf_counter() - started) * 1000
            order = addressed(text, self.word)
            self.named += order is not None
            result = "no name" if order is None else f'NAME HEARD, order: "{order}"' if order else "NAME HEARD"
            which = f"{each.name}, {took:.0f} ms: " if self.others else ""
            print(f'  {level}  {which}heard "{text}"  {result}')
        return ""


def run(path: Path | None, *, compare: bool = False) -> int:
    voice = load(path).voice
    wanted = remembered() or voice.microphone
    chosen = pick(wanted, microphones()) if wanted else None
    name = naming.remembered() or voice.name
    sizes = [size for size in SIZES_MB if size in installed()] if compare else [voice.model]
    if not sizes:
        raise VoiceError("no speech model is installed. Run: uv run groundjump voice-setup")
    first, *others = [WhisperTranscriber(size, language=voice.language, device=voice.device) for size in sizes]
    meter = Meter(first, name, others)
    listener = Listener(meter, lambda text, ms: None, lambda on: None, device=chosen.device if chosen else None, early=False)
    print("Loading the speech model ...")
    listener.start()
    print("\n".join(each.name for each in (first, *others)))
    try:
        listener.listen(True)
        print(f'Microphone: {chosen.name if chosen else "the system default"}')
        print(f'For {SECONDS} seconds, say things like "{name}, scroll down".')
        time.sleep(SECONDS)
        receiving = listener.receiving
    finally:
        listener.close()
    if not receiving:
        print('No sound came from this microphone. Choose another: "uv run groundjump mic"')
    elif not meter.heard:
        print("Sound arrived, but no voice in it. Is the microphone muted or the wrong one?")
    elif not meter.named:
        print('It hears you, but not the name. Say or type "can I call you", and then a name that is easier to hear.')
    elif compare:
        print('Keep the best one with model = "..." under [voice] in the settings. Empty picks by itself.')
    return 0 if meter.named else 1
