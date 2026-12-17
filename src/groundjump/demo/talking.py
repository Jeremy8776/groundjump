"""How long after the last word does the first action come? Measured the way a user meets it.

A computer voice, kept in memory, is fed to the real listener at the speed of speech. The real speech model
and engine then work on the test window. No microphone is opened and nothing is heard. The clock starts at the
last loud moment of the sentence, so an action that comes while the sentence is still going on gives a
negative time.

Scrolling is only noted, never done: a real wheel turn borrows the user's mouse, and this gives many of them.
"""

from __future__ import annotations

import asyncio
import statistics
import time
from typing import Any

import numpy as np

from ..config import Config
from ..core.engine import Engine
from ..core.events import Events
from ..models.base import Model
from ..platform.windows.backend import WindowsPlatform
from ..voice.base import Transcriber
from ..voice.control import VoiceControl
from .window import DemoWindow

FRAME = 480  # samples, 30 ms
PAUSE_S = 4.0  # quiet after a sentence, the longest that an order may take to begin
ORDERS = (
    "press new game",
    "scroll down and then press new game",
    "scroll down and then press top left and then press centre",
    "scroll down and then set subject to lunch on Friday",
)
FOR_MODEL = ("scroll down and then write a short note about lunch in the message body",)


class _Timed(WindowsPlatform):
    """Notes when the first thing that touches the window was done, and what it was."""

    first: tuple[float, str] | None = None

    def _note(self, what: str) -> None:
        self.first = self.first or (time.perf_counter(), what)

    def click(self, *args: Any) -> None:
        super().click(*args)
        self._note("click")

    def scroll(self, *args: Any) -> None:
        self._note("scroll")  # see the header

    def set_text(self, *args: Any) -> None:
        super().set_text(*args)
        self._note("set")

    def type_text(self, *args: Any) -> None:
        super().type_text(*args)
        self._note("type")


async def measure(window: DemoWindow, speech: Transcriber, model: Model | None, runs: int) -> dict[str, list[float]]:
    """Milliseconds from the last word to the first action, for every sentence. `speech` is ready to use."""
    from .bench import computer_voice  # here, because bench needs this module too

    platform = _Timed(pin=window.hwnd)
    engine = Engine(platform, model, Events())
    await engine.start()
    if model:
        await engine.warm_up()
    voice = VoiceControl(Config(), engine, engine.events, asyncio.get_running_loop().call_soon_threadsafe, speech)
    await asyncio.to_thread(voice.listener.start)
    found: dict[str, list[float]] = {}
    try:
        for text in ORDERS + (FOR_MODEL if model else ()):
            sound = _trimmed(await asyncio.to_thread(computer_voice, text))
            for _ in range(runs):
                platform.first = None
                voice.attention.wake()  # as if the name had just been said
                ended = await _say(voice, platform, engine, sound)
                if platform.first:
                    found.setdefault(text, []).append((platform.first[0] - ended) * 1000)
    finally:
        voice.close()
        await engine.close()
    return found


async def _say(voice: VoiceControl, platform: _Timed, engine: Engine, sound: np.ndarray) -> float:
    """Feeds the sentence and then quiet, in real time. Returns when its last loud moment was fed."""
    quiet = np.zeros(int(16000 * PAUSE_S), np.float32)
    started, ended = time.perf_counter(), 0.0
    for at, frame in enumerate(np.array_split(np.concatenate([sound, quiet]), (len(sound) + len(quiet)) // FRAME)):
        if (wait := started + at * FRAME / 16000 - time.perf_counter()) > 0:
            await asyncio.sleep(wait)
        voice.listener.feed(frame)
        if not ended and (at + 1) * FRAME >= len(sound):
            ended = time.perf_counter()
        if ended and platform.first and not engine.busy and time.perf_counter() - ended > 1.5:
            break
    await engine.wait()
    return ended


def _trimmed(sound: np.ndarray) -> np.ndarray:
    loud = np.flatnonzero(np.abs(sound) > 0.02)
    return sound[loud[0] : loud[-1] + 1]


def show(found: dict[str, list[float]]) -> None:
    for text, times in found.items():
        print(f"  {text[:58]:<58} median {statistics.median(times):6.0f} ms   {min(times):6.0f} to {max(times):6.0f}   n={len(times)}")
