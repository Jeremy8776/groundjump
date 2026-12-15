"""Cuts a live sound stream into orders at short pauses.

This is what lets an order run while the user keeps talking: each piece is handed on as soon
as it is followed by a pause, without waiting for the talk key to be released.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from .base import SAMPLE_RATE

FRAME = SAMPLE_RATE * 30 // 1000
QUIETEST = 0.0015  # about -56 dB. Sensitive on purpose: is_speech() sorts out what is not a voice


class Segmenter:
    def __init__(self, *, pause_ms: int = 450, min_speech_ms: int = 150, lead_ms: int = 450, max_s: float = 20) -> None:
        self._pause = pause_ms // 30
        self._min_speech = min_speech_ms // 30
        self._lead = lead_ms // 30
        self._max = int(max_s * 1000) // 30
        # The quietest moment of the last 3 seconds is the room itself. Even fast speech has gaps, but
        # a fan does not, so a noisy room stops counting as speech.
        self._levels = deque([0.0005] * 100, maxlen=100)
        self._rest = np.zeros(0, np.float32)
        self._reset()

    def _reset(self) -> None:
        self._frames: list[np.ndarray] = []
        self._voiced = 0
        self._silent = 0
        self._peak = 0.0

    @property
    def hearing(self) -> bool:
        """Something that may be speech has begun and has not been cut off yet."""
        return self._voiced > 0

    def feed(self, audio: np.ndarray) -> list[np.ndarray]:
        data = np.concatenate([self._rest, audio])
        whole = len(data) // FRAME * FRAME
        self._rest = data[whole:]
        done = []
        for start in range(0, whole, FRAME):
            if (segment := self._frame(data[start : start + FRAME])) is not None:
                done.append(segment)
        return done

    def flush(self) -> np.ndarray | None:
        """The talk key was released: whatever was said is complete."""
        frames, voiced = self._frames, self._voiced
        if len(self._rest):
            frames = [*frames, self._rest]
        self._rest = np.zeros(0, np.float32)
        self._reset()
        return np.concatenate(frames) if voiced >= self._min_speech else None

    def _frame(self, frame: np.ndarray) -> np.ndarray | None:
        level = float(np.sqrt(np.mean(frame * frame)))
        # Relative to the voice as well, so that an echo does not hide the pause after loud speech.
        loud = level > max(min(self._levels) * 3, self._peak * 0.06, QUIETEST)
        self._peak = max(self._peak, level)
        self._levels.append(level)
        self._frames.append(frame)
        if loud:
            self._voiced += 1
            self._silent = 0
        else:
            self._silent += 1
        if self._voiced < self._min_speech:
            if self._silent > self._lead:  # still waiting: keep only a short run-up
                self._frames = self._frames[-self._lead :]
                self._voiced = 0
                self._peak = 0.0
            return None
        if self._silent >= self._pause or len(self._frames) >= self._max:
            segment = np.concatenate(self._frames)
            self._reset()
            return segment
        return None
