"""`slipstream mic test`: shows what the chosen microphone picks up and what is made of it.

Nothing is stored or sent, and no order is carried out.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np

from ..config import load
from .attention import addressed
from .base import Transcriber
from .listener import Listener
from .microphones import microphones, pick, remembered
from .whisper import WhisperTranscriber

SECONDS = 20


def decibels(audio: np.ndarray) -> float:
    return 20 * math.log10(max(float(np.sqrt(np.mean(audio * audio))), 1e-6)) if len(audio) else -120.0


class Meter(Transcriber):
    """Prints how loud each piece was and why it was or was not an order."""

    def __init__(self, inner: Transcriber, name: str) -> None:
        self.inner, self.word, self.name = inner, name, inner.name
        self.heard = self.named = 0

    def prepare(self) -> None:
        self.inner.prepare()

    def transcribe(self, audio: np.ndarray, hints: list[str]) -> str:
        level = f"{decibels(audio):4.0f} dB"
        if not self.inner.is_speech(audio):
            print(f"  {level}  a sound, but not a voice")
            return ""
        text = self.inner.transcribe(audio, hints)
        self.heard += 1
        order = addressed(text, self.word)
        self.named += order is not None
        result = "no name" if order is None else f'NAME HEARD, order: "{order}"' if order else "NAME HEARD"
        print(f'  {level}  heard "{text}"  {result}')
        return ""


def run(path: Path | None) -> int:
    voice = load(path).voice
    wanted = remembered() or voice.microphone
    chosen = pick(wanted, microphones()) if wanted else None
    meter = Meter(WhisperTranscriber(voice.model, language=voice.language, device=voice.device), voice.name)
    listener = Listener(meter, lambda text, ms: None, lambda on: None, device=chosen.device if chosen else None)
    print("Loading the speech model ...")
    listener.start()
    try:
        listener.listen(True)
        print(f'Microphone: {chosen.name if chosen else "the system default"}')
        print(f'For {SECONDS} seconds, say things like "{voice.name}, scroll down".')
        time.sleep(SECONDS)
        receiving = listener.receiving
    finally:
        listener.close()
    if not receiving:
        print('No sound came from this microphone. Choose another: "uv run slipstream mic"')
    elif not meter.heard:
        print("Sound arrived, but no voice in it. Is the microphone muted or the wrong one?")
    elif not meter.named:
        print('It hears you, but not the name. Set another with name = "..." under [voice] in slipstream.toml')
    return 0 if meter.named else 1
