"""From the talk key (or an open microphone) to orders.

The microphone is only opened while the talk key is held, or all the time in open mode, which
the user has to choose. Audio stays in memory and is dropped after recognition.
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
from .base import SAMPLE_RATE, Transcriber, VoiceError
from .segmenter import Segmenter

log = logging.getLogger("slipstream")
_FLUSH = "flush"


def addressed(text: str, name: str) -> str | None:
    """Open microphone only: the order without the name, or None when it was not for us.

    A plain "stop" always counts, because stopping by mistake is cheap."""
    if is_stop(text):
        return text
    spelled = r"\s*".join(re.escape(part) for part in re.findall(r"slip|stream|\w+", name.casefold()))
    match = re.match(rf"^\W*(?:(?:hey|ok|okay)\W+)?{spelled}\b\W*(?P<order>.*)$", text, re.I | re.S)
    return match["order"].strip() or None if match else None


class Listener:
    """`on_order(text, recognition_ms)` and `on_state(listening)` run on the voice thread."""

    def __init__(
        self,
        transcriber: Transcriber,
        on_order: Callable[[str, float], None],
        on_state: Callable[[bool], None],
        *,
        hints: Callable[[], list[str]] = list,
        open_mic_name: str = "",
        device: int | str | None = None,
    ) -> None:
        self.transcriber = transcriber
        self._on_order, self._on_state, self._hints = on_order, on_state, hints
        self._name = open_mic_name
        self._device = device
        self._stream: Any = None
        self._sound: queue.Queue[np.ndarray | str | None] = queue.Queue()
        self._segmenter = Segmenter()
        self._thread = threading.Thread(target=self._run, name="voice", daemon=True)

    def start(self) -> None:
        self.transcriber.prepare()
        self._thread.start()
        if self._name:
            self._open()
            self._on_state(True)

    def talk(self, down: bool) -> None:
        """The talk key went down or up."""
        if self._name:
            return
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
        self._sound.put(audio)

    def _open(self) -> None:
        if self._stream:
            return
        import sounddevice as sd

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
                pieces = [] if tail is None else [tail]
            else:
                pieces = self._segmenter.feed(item)
            for piece in pieces:
                try:
                    self._recognise(piece)
                except Exception:  # noqa: BLE001  (one bad piece must not end listening)
                    log.exception("speech recognition failed")

    def _recognise(self, piece: np.ndarray) -> None:
        started = time.perf_counter()
        text = self.transcriber.transcribe(piece, self._hints())
        took = (time.perf_counter() - started) * 1000
        order = addressed(text, self._name) if self._name else text
        if order and re.search(r"\w", order):
            self._on_order(order, took)
