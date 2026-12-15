"""Local speech recognition with faster-whisper (MIT). Nothing leaves this computer.

The model is only ever read from the local cache. Downloading one is a separate command that
the user runs, so starting Slipstream never downloads anything.
"""

from __future__ import annotations

import re

import numpy as np

from .base import SAMPLE_RATE, Transcriber, VoiceError

SIZES_MB = {"tiny": 75, "base": 145, "small": 485, "medium": 1530, "large-v3-turbo": 1620}


class WhisperTranscriber(Transcriber):
    def __init__(self, size: str = "base", *, language: str = "en", device: str = "cpu") -> None:
        self.size = size
        self.language = language
        self.device = device
        self.name = f"Whisper {size} ({device})"
        self._model = None

    def prepare(self) -> None:
        from faster_whisper import WhisperModel

        try:
            self._model = WhisperModel(
                self.size, device=self.device, compute_type="int8" if self.device == "cpu" else "float16",
                cpu_threads=8, local_files_only=True,
            )  # fmt: skip
        except Exception as exc:
            size = SIZES_MB.get(self.size)
            detail = f" (about {size} MB from huggingface.co/Systran)" if size else ""
            raise VoiceError(
                f"the speech model Whisper {self.size} is not ready. To download it{detail}, run: "
                f"uv run slipstream voice-setup --size {self.size}"
            ) from exc
        self.transcribe(np.zeros(SAMPLE_RATE, np.float32), [])  # the first run is slow, so do it now

    def is_speech(self, audio: np.ndarray) -> bool:
        """With the small Silero model that comes inside faster-whisper. Takes a few milliseconds."""
        from faster_whisper.vad import get_speech_timestamps

        return bool(get_speech_timestamps(louder(audio), min_speech_duration_ms=100))

    def transcribe(self, audio: np.ndarray, hints: list[str]) -> str:
        assert self._model, "call prepare() first"
        segments, _ = self._model.transcribe(
            louder(audio),
            language=self.language or None,
            beam_size=1,
            without_timestamps=True,
            condition_on_previous_text=False,
            hotwords=", ".join(hints[:40]) or None,
        )
        kept = [s.text for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.7)]
        text = " ".join(" ".join(kept).split())
        return "" if is_echo(text, hints) else text


def louder(audio: np.ndarray) -> np.ndarray:
    """Bring quiet speech up to a normal level."""
    peak = float(np.abs(audio).max(initial=0))
    return audio if peak < 1e-5 else audio * min(0.5 / peak, 100)


def is_echo(text: str, hints: list[str]) -> bool:
    """Noise can make Whisper write out the hints instead of nothing. Nobody said that."""
    said, given = (re.sub(r"\W+", " ", t).casefold().strip() for t in (text, " ".join(hints)))
    return len(hints) > 1 and given.startswith(said) and len(said) > len(re.sub(r"\W+", " ", hints[0]).strip())


def download(size: str) -> str:
    """Fetch a model on the user's explicit request. Returns where it was saved."""
    from faster_whisper.utils import download_model

    return download_model(size)
