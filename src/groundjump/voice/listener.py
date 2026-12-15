"""From the microphone to orders.

In open mode the microphone stays open until it is muted, and `accept` decides what was meant
for us. In push mode it is only open while the talk key is held. Audio stays in memory and is
dropped after recognition.

A pause ends a piece, not always a sentence. `patience` says how long to wait for more after the
words so far. When more comes, the sound of both is recognised again as one, because a speech model
hears a whole sentence better than its halves. Waiting is counted in sound, not on a clock, so that
slow recognition cannot use up the time the user has to go on.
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

from ..core.fastpath import is_stop
from .attention import is_chatter
from .base import SAMPLE_RATE, Transcriber, VoiceError
from .endings import unfinished
from .segmenter import Segmenter

LONGEST = 25.0  # seconds. Whisper hears 30 at a time

log = logging.getLogger("groundjump")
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
        patience: Callable[[str], float] = lambda order: 0.0,
        starts_over: Callable[[str], bool] = lambda text: False,
        on_waiting: Callable[[str], None] = lambda order: None,
        device: int | None = None,
    ) -> None:
        self.transcriber = transcriber
        self._on_order, self._on_state, self._hints = on_order, on_state, hints
        self._accept, self._on_speech = accept, on_speech
        self._patience, self._starts_over, self._on_waiting = patience, starts_over, on_waiting
        self._held: np.ndarray | None = None  # the sound of a sentence that may go on
        self._order = ""  # what it says so far
        self._took = 0.0
        self._wait = 0.0  # seconds of sound still to wait
        self._device = device
        self._stream: Any = None
        self.receiving = False  # has any sound arrived since the microphone was opened?
        self.heard_at = 0.0  # when sound last came in. An open microphone also sends silence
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

    def cut_off(self) -> None:
        """The microphone went away: what was said so far is all there will be."""
        self._sound.put(_FLUSH)

    def close(self) -> None:
        self._shut()
        self._sound.put(None)
        if self._thread.is_alive():
            self._thread.join(2)

    def feed(self, audio: np.ndarray) -> None:
        """Sound in, from the microphone callback or from a test."""
        self.receiving, self.heard_at = True, time.monotonic()
        self._sound.put(audio)

    def _open(self) -> None:
        if self._stream:
            return
        import sounddevice as sd

        self.receiving, self.heard_at = False, time.monotonic()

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
            if self._held is None:
                continue
            if isinstance(item, str):
                self._let_go(item != _DROP)  # the key was released, or the microphone turned off
            elif not pieces:
                self._wait -= len(item) / SAMPLE_RATE
                if self._wait <= 0 and not self._segmenter.hearing:
                    self._let_go()

    def _let_go(self, give: bool = True) -> None:
        """The sentence is complete, or the user has had time enough."""
        order, self._held, self._order = self._order, None, ""
        if give:
            self._on_order(order, self._took)

    def _recognise(self, piece: np.ndarray) -> None:
        started = time.perf_counter()
        if not self.transcriber.is_speech(piece):
            return
        self._on_speech()
        text = self.transcriber.transcribe(piece, self._hints())
        if not re.search(r"\w", text):
            return
        if self._held is not None and is_chatter(text):
            return  # breathing while they think is not the rest of the sentence
        if self._held is not None and (is_stop(text) or self._starts_over(text)):
            self._let_go(give=not is_stop(text) and not unfinished(self._order))
        before = self._order
        if self._held is not None:
            piece = np.concatenate([self._held, piece])
            whole = self.transcriber.transcribe(piece, self._hints())
            order = self._accept(whole) if re.search(r"\w", whole) else None
            order = order or f"{before.rstrip(' .,!?…-')} {text}"  # the name was lost, so keep what was heard
        else:
            order = self._accept(text)
        self._took = (time.perf_counter() - started) * 1000
        if not order or not re.search(r"\w", order):
            return
        self._wait = self._patience(order)
        if self._wait <= 0 or len(piece) > LONGEST * SAMPLE_RATE:
            self._held, self._order = None, ""
            self._on_order(order, self._took)
            return
        self._held, self._order = piece, order
        self._on_waiting(order)
