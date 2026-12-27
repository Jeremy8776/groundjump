"""Cuts a live sound stream into orders at short pauses.

This is what lets an order run while the user keeps talking: each piece is handed on as soon
as it is followed by a pause, without waiting for the talk key to be released.

Early in each pause it also hands on the sound so far, marked as not final, so that recognition
can start while the pause is still running. Invariants:

- At most one early piece per pause. A voiced frame starts a new pause count.
- Every piece carries `serial`, the stretch of speech it belongs to, and `spoken`, where the last
  voiced frame in it ends. An early piece and the final piece of the same stretch have the same
  serial. If they also have the same `spoken`, nothing voiced came between them: the final piece
  is the early one plus quiet frames only.
- After `forget` in the middle of speech, nothing comes out until a full pause: the end of a sentence without its
  beginning can say the opposite, as in "no, don't scroll down".
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from .base import SAMPLE_RATE

FRAME = SAMPLE_RATE * 30 // 1000
QUIETEST = 0.0015  # about -56 dB. Sensitive on purpose: is_speech() sorts out what is not a voice


@dataclass(frozen=True, eq=False)
class Piece:
    sound: np.ndarray
    serial: int  # which stretch of speech this is
    spoken: int  # samples up to the end of the last voiced frame
    final: bool = True  # False: the pause has only begun, and the user may go on


class Segmenter:
    def __init__(
        self, *, pause_ms: int = 450, min_speech_ms: int = 150, lead_ms: int = 450, max_s: float = 20, early_ms: int = 150
    ) -> None:
        self._pause = pause_ms // 30
        self._min_speech = min_speech_ms // 30
        self._lead = lead_ms // 30
        self._max = int(max_s * 1000) // 30
        self._early = early_ms // 30 if 0 < early_ms < pause_ms else 0
        # The quietest moment of the last 3 seconds is the room itself. Even fast speech has gaps, but
        # a fan does not, so a noisy room stops counting as speech.
        self._levels = deque([0.0005] * 100, maxlen=100)
        self._rest = np.zeros(0, np.float32)
        self._serial = 0
        self._forgetting = False
        self._reset()

    def _reset(self) -> None:
        self._frames: list[np.ndarray] = []
        self._voiced = 0
        self._silent = 0
        self._spoken = 0  # frames up to the last voiced one
        self._peak = 0.0

    @property
    def hearing(self) -> bool:
        """Something that may be speech has begun and has not been cut off yet."""
        return self._voiced > 0 and not self._forgetting

    def forget(self) -> None:
        """Throw away what is being said, also what is still to come of it. An order after a full pause is heard."""
        self._forgetting = self._forgetting or self._voiced > 0

    @property
    def quiet_ms(self) -> int:
        """How long the current pause has lasted so far."""
        return self._silent * 30

    @property
    def serial(self) -> int:
        """The stretch of speech that is going on, or the next one."""
        return self._serial

    @property
    def spoken_ms(self) -> int:
        """How much has been said in this stretch so far, without the quiet in it."""
        return self._voiced * 30

    def so_far(self) -> Piece | None:
        """What has been said up to now, in the middle of speech. Nothing is cut off."""
        if self._voiced < self._min_speech:
            return None
        return Piece(np.concatenate(self._frames), self._serial, self._spoken * FRAME, final=False)

    def still(self, piece: Piece) -> bool:
        """Nothing voiced has come since this early piece, and it has not been cut off yet."""
        return piece.serial == self._serial and piece.spoken == self._spoken * FRAME and self._voiced >= self._min_speech

    def feed(self, audio: np.ndarray) -> list[np.ndarray]:
        """Only the final pieces, as sound."""
        return [piece.sound for piece in self.cut(audio) if piece.final]

    def cut(self, audio: np.ndarray) -> list[Piece]:
        """Early and final pieces, in the order they happened."""
        data = np.concatenate([self._rest, audio])
        whole = len(data) // FRAME * FRAME
        self._rest = data[whole:]
        done = []
        for start in range(0, whole, FRAME):
            if (piece := self._frame(data[start : start + FRAME])) is not None:
                done.append(piece)
        return done

    def cut_now(self) -> Piece | None:
        """End the piece now, in a pause that is shorter than usual. None when nobody has spoken."""
        if self._voiced < self._min_speech or not self._silent:
            return None
        return self._final(np.concatenate(self._frames))

    def flush(self) -> np.ndarray | None:
        """The talk key was released: whatever was said is complete."""
        piece = self.end()
        return piece.sound if piece else None

    def end(self) -> Piece | None:
        """Like `flush`, as a piece."""
        frames, voiced = self._frames, self._voiced
        rest, self._rest = self._rest, np.zeros(0, np.float32)
        forgetting, self._forgetting = self._forgetting, False
        if voiced < self._min_speech or forgetting:
            self._reset()
            return None
        sound = np.concatenate([*frames, rest])
        if len(rest) and self._loud(float(np.sqrt(np.mean(rest * rest)))):
            return Piece(sound, self._next(), len(sound))  # the bit of a frame at the end is voice too
        return self._final(sound)

    def _final(self, sound: np.ndarray) -> Piece:
        spoken = self._spoken * FRAME
        return Piece(sound, self._next(), spoken)

    def _next(self) -> int:
        serial, self._serial = self._serial, self._serial + 1
        self._reset()
        return serial

    def _loud(self, level: float) -> bool:
        # Relative to the voice as well, so that an echo does not hide the pause after loud speech.
        return level > max(min(self._levels) * 3, self._peak * 0.06, QUIETEST)

    def _frame(self, frame: np.ndarray) -> Piece | None:
        level = float(np.sqrt(np.mean(frame * frame)))
        loud = self._loud(level)
        self._peak = max(self._peak, level)
        self._levels.append(level)
        self._frames.append(frame)
        if loud:
            self._voiced += 1
            self._silent = 0
            self._spoken = len(self._frames)
        else:
            self._silent += 1
        if self._voiced < self._min_speech:
            if self._silent > self._lead:  # still waiting: keep only a short run-up
                self._frames = self._frames[-self._lead :]
                self._voiced = 0
                self._peak = 0.0
                self._forgetting = False
            return None
        paused = self._silent >= self._pause
        if paused or len(self._frames) >= self._max:
            piece = self._final(np.concatenate(self._frames))
            if not self._forgetting:
                return piece
            self._forgetting = not paused
            return None
        if self._forgetting:
            return None
        if self._early and self._silent == self._early:
            return Piece(np.concatenate(self._frames), self._serial, self._spoken * FRAME, final=False)
        return None
