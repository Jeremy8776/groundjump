"""From the microphone to orders.

In open mode the microphone stays open until it is muted, and `accept` decides what was meant
for us. In push mode it is only open while the talk key is held. Audio stays in memory and is
dropped after recognition.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np

from .base import SAMPLE_RATE, Transcriber, VoiceError
from .segmenter import Segmenter

log = logging.getLogger("slipstream")
_FLUSH, _DROP = "flush", "drop"


class Listener:
    """`on_order(text, recognition_ms)` and `on_state(listening)` run on the voice thread."""

    def __init__(
        self,
        transcriber: Transcriber,
        on_order: Callable[[str, float], None],
        on_state: Callable[[bool], None],
        *,
        hints: Callable[[], list[str]] = list,
        accept: Callable[[str], str | None] = lambda text: text,
        on_speech: Callable[[], None] = lambda: None,
        device: int | None = None,
    ) -> None:
        self.transcriber = transcriber
        self._on_order, self._on_state, self._hints = on_order, on_state, hints
        self._accept, self._on_speech = accept, on_speech
        self._device = device
        self._stream: Any = None
        self.receiving = False  # has any sound arrived since the microphone was opened?
        self._sound: queue.Queue[np.ndarray | str | None] = queue.Queue()
        self._segmenter = Segmenter()
        self._thread = threading.Thread(target=self._run, name="voice", daemon=True)

    def start(self) -> None:
        """Load the speech model. The microphone stays closed until `listen` or `talk`."""
        self.transcriber.prepare()
        self._thread.start()

    def listen(self, on: bool) -> None:
        """Open mode: start listening, or mute."""
        if on:
            self._open()
        else:
            self._shut()
            self._sound.put(_DROP)

    def use(self, device: Callable[[], int | None]) -> None:
        """Change microphone. `device` runs while nothing is open, so it may look for new ones."""
        was_open = self._stream is not None
        self._shut()
        try:
            self._device = device()
        finally:
            if was_open:
                self._open()

    def talk(self, down: bool) -> None:
        """The talk key went down or up."""
        try:
            if down:
                self._open()
            elif self._stream:
                self._shut()
                self._sound.put(_FLUSH)
            self._on_state(down)
        except VoiceError as exc:
            log.warning("%s", exc)
            self._on_state(False)

    def close(self) -> None:
        self._shut()
        self._sound.put(None)
        if self._thread.is_alive():
            self._thread.join(2)

    def feed(self, audio: np.ndarray) -> None:
        """Sound in, from the microphone callback or from a test."""
        self.receiving = True
        self._sound.put(audio)

    def _open(self) -> None:
        if self._stream:
            return
        import sounddevice as sd

        self.receiving = False

        try:
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=480, device=self._device,
                callback=lambda data, *_: self.feed(data[:, 0].copy()),
            )  # fmt: skip
            self._stream.start()
        except Exception as exc:
            self._stream = None
            raise VoiceError(f"could not open the microphone: {exc}") from exc

    def _shut(self) -> None:
        stream, self._stream = self._stream, None
        if stream:
            stream.stop()
            stream.close()

    def _run(self) -> None:
        while (item := self._sound.get()) is not None:
            if isinstance(item, str):
                tail = self._segmenter.flush()
                pieces = [] if tail is None or item == _DROP else [tail]
            else:
                pieces = self._segmenter.feed(item)
            for piece in pieces:
                try:
                    self._recognise(piece)
                except Exception:  # noqa: BLE001  (one bad piece must not end listening)
                    log.exception("speech recognition failed")

    def _recognise(self, piece: np.ndarray) -> None:
        started = time.perf_counter()
        if not self.transcriber.is_speech(piece):
            return
        self._on_speech()
        text = self.transcriber.transcribe(piece, self._hints())
        took = (time.perf_counter() - started) * 1000
        order = self._accept(text) if re.search(r"\w", text) else None
        if order and re.search(r"\w", order):
            self._on_order(order, took)
