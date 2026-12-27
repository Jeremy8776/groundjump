"""Speech interfaces. Replace `Transcriber` to use a cloud service or another local model."""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np

SAMPLE_RATE = 16_000


class VoiceError(RuntimeError):
    pass


class Transcriber(ABC):
    name: str
    knows_names = False  # does it do better when told the name it is called by?

    @abstractmethod
    def prepare(self) -> None:
        """Load the model. Raise VoiceError with instructions when it is not installed."""

    def fall_back(self) -> bool:
        """It keeps failing: load the next model down, and take that from now on. False when there is none."""
        return False

    def is_speech(self, audio: np.ndarray) -> bool:
        """A quick look before the slow part: is there a voice in this at all?"""
        return True

    @abstractmethod
    def transcribe(self, audio: np.ndarray, hints: list[str]) -> str:
        """Mono float32 at 16 kHz -> text, or "" when nobody spoke.

        `hints` are names on screen now. They may help recognition and are never orders.
        """
