"""The recognise thread: every call to the speech model, one at a time, so that model calls never overlap.

When recognition fails
----------------------
The same sound gets one more try, because a graphics card is often full for a moment only. Then `fall_back` loads the
next model down, for that sound too, so the order is not lost. When nothing works, `on_trouble` says so once, until
recognition works again.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

import numpy as np

from .base import Transcriber

log = logging.getLogger("groundjump")


class Recogniser:
    """Everything here is called from the voice thread. `on_trouble`: words for the user, from any thread."""

    def __init__(self, transcriber: Transcriber, on_trouble: Callable[[str], None]) -> None:
        self.transcriber = transcriber
        self.last_ms = 0.0  # how long the last recognition took
        self._on_trouble = on_trouble
        self._told = self._closed = False
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="recognise")

    def is_speech(self, sound: np.ndarray) -> bool:
        return self._worker.submit(self.transcriber.is_speech, sound).result()

    def words(self, sound: np.ndarray, hints: list[str]) -> str:
        """The words in it, also when that takes another try or another model."""
        return self._worker.submit(self._surely, sound, hints).result()

    def soon(self, sound: np.ndarray, hints: list[str]) -> Future[tuple[bool, str]]:
        """(is speech, words), for a guess that may fail."""
        return self._worker.submit(self._hear, sound, hints)

    def lost(self) -> None:
        """Words could not be recognised at all."""
        if not self._told and not self._closed:
            self._told = True
            self._on_trouble("I could not turn your speech into text, because the speech model failed. Type your order, or start Groundjump again.")

    def closing(self) -> None:
        """Nothing is said to the user from here on."""
        self._closed = True

    def close(self) -> None:
        self._worker.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------ recognise thread

    def _hear(self, sound: np.ndarray, hints: list[str]) -> tuple[bool, str]:
        if not self.transcriber.is_speech(sound):
            return False, ""
        return True, self._transcribe(sound, hints)

    def _transcribe(self, sound: np.ndarray, hints: list[str]) -> str:
        started = time.perf_counter()
        try:
            text = self.transcriber.transcribe(sound, hints)
        finally:
            self.last_ms = (time.perf_counter() - started) * 1000
        self._told = False  # it works, so the next failure is news again
        return text

    def _surely(self, sound: np.ndarray, hints: list[str]) -> str:
        again, fell = False, False
        while True:
            try:
                text = self._transcribe(sound, hints)
            except Exception:
                log.warning("speech recognition failed", exc_info=True)
                if again:
                    if not self.transcriber.fall_back():
                        raise
                    fell = True
                again = True
                continue
            if fell:
                self._on_trouble(f"Speech recognition failed, so I now use another model: {self.transcriber.name}.")
            return text
