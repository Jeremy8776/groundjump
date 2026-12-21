"""Measures each stage in the test window. Nothing outside that window is read or touched.

Model orders are checked against what really happened in the window, so a fast wrong answer
does not count. Speech uses a Windows voice saved to memory, never the microphone.
"""

from __future__ import annotations

import asyncio
import statistics
import subprocess
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

from ..core.engine import Engine
from ..core.events import Events
from ..models.base import Model
from ..models.registry import create_model, pick_local_model
from ..platform.base import PlatformError
from ..platform.windows.backend import WindowsPlatform
from ..voice.base import VoiceError
from .clicks import rounds_for
from .clicks import run as run_clicks
from .clicks_sim import TARGET_COUNT
from .talking import measure, show
from .window import DemoWindow

EMAIL = "write Andrew an email about lunch on Friday, his address is andrew@example.test, mark it urgent and send it"
SPOKEN = ("press new game", "press top left", "scroll down", "set subject to lunch on Friday")


async def run(spec: str, runs: int, click_rounds: int | None = None) -> int:
    spec = spec or await pick_local_model()
    model = create_model(spec) if spec else None
    if model and model.caps.paid:
        requests = _rounds(runs) + 1 + rounds_for(runs, click_rounds) * (TARGET_COUNT + 1)  # the click parts make the most
        print(f"{model.name} is a paid service. This makes about {requests} requests to it.")
        if (await asyncio.to_thread(input, "Go on? (yes/no) ")).strip().casefold() != "yes":
            return 1
    with DemoWindow(background=True) as window:
        await _fast(window, runs)
        if model:
            await _with_model(window, model, _rounds(runs))
        else:
            print("No model: skipped the model part.")
    await _speech(runs)
    await run_clicks(create_model(spec) if spec else None, runs, click_rounds)  # a model is closed after use, so make a new one
    return 0


def _rounds(runs: int) -> int:
    return max(3, runs // 4)


def _show(name: str, values: list[float]) -> None:
    ordered = sorted(values)
    worst = ordered[min(len(ordered) - 1, round(len(ordered) * 0.9))]
    print(f"  {name:<46} median {statistics.median(values):6.0f} ms   90% under {worst:6.0f} ms   n={len(values)}")


class _Bench:
    """An engine on the test window that says yes by itself. Safe only because it is pinned."""

    def __init__(self, window: DemoWindow, model: Model | None) -> None:
        self.engine = Engine(WindowsPlatform(pin=window.hwnd), model, Events(self._on))
        self.result: dict = {}

    def _on(self, event: dict) -> None:
        if event["type"] == "confirm":
            asyncio.get_running_loop().call_soon(self.engine.decide, True)
        elif event["type"] == "finished":
            self.result = event

    async def order(self, text: str) -> dict[str, float]:
        self.engine.submit(text)
        await self.engine.wait()
        trace = self.engine.last_trace
        assert trace
        first = {stage: values[0] for stage, values in trace.stages.items()}
        return {**first, **trace.marks}


async def _fast(window: DemoWindow, runs: int) -> None:
    bench = _Bench(window, None)
    await bench.engine.start()
    print("\nSimple orders, no model:")
    cold, warm = [], []
    for turn in range(runs):
        cold.append(await bench.order("press new game" if turn % 2 else "press centre"))
        if not bench.result["ok"]:
            raise PlatformError(bench.result["text"])
        bench.engine.prewarm()  # what happens when the talk key goes down
        await asyncio.sleep(0.4)
        warm.append(await bench.order("press top left"))
    _show("read the window", [m["snapshot"] for m in cold])
    _show("match the words", [m["fast_match"] for m in cold])
    _show("safety check, with a live look at the target", [m["check"] for m in cold])
    _show("press", [m["act"] for m in cold])
    _show("order to first action", [m["first_action"] for m in cold])
    _show("same, when the screen was read while talking", [m["first_action"] for m in warm])
    await bench.engine.close()


async def _with_model(window: DemoWindow, model: Model, rounds: int) -> None:
    bench = _Bench(window, model)
    await bench.engine.start()
    started = time.perf_counter()
    await bench.engine.warm_up()
    print(f"\n{model.name}, loaded and ready in {time.perf_counter() - started:.1f} s.")
    print("A five-step task: fill in three fields, tick a box, press Send:")
    marks, right = [], 0
    for _ in range(rounds):
        await bench.order("press delete draft then untick urgent")
        bench.engine._earlier.clear()  # every round is a first order
        before = len(window.state().get("sent", []))
        marks.append(await bench.order(EMAIL))
        sent = window.wait_for(lambda s: "sent" in s)["sent"][before:]
        right += len(sent) == 1 and _is_right(sent[0])
    _show("model: first words", [m["model_first_token"] for m in marks if "model_first_token" in m])
    _show("model: first complete action", [m["model_first_action"] for m in marks if "model_first_action" in m])
    _show("order to first action", [m["first_action"] for m in marks if "first_action" in m])
    _show("order to finished", [m["finished"] for m in marks])
    print(f"  completed correctly: {right} of {rounds}")
    await bench.engine.close()


def _is_right(mail: dict) -> bool:
    body = mail["body"].casefold()
    return mail["to"] == "andrew@example.test" and mail["urgent"] and "lunch" in body and "friday" in body


async def _speech(runs: int) -> None:
    from ..voice.whisper import WhisperTranscriber

    print("\nSpeech, with a computer voice:")
    whisper = WhisperTranscriber()
    try:
        await asyncio.to_thread(whisper.prepare)
    except VoiceError as exc:
        print(f"  skipped: {exc}")
        return
    times, right = [], 0
    for text in SPOKEN:
        sound = await asyncio.to_thread(computer_voice, text)
        for _ in range(3):
            started = time.perf_counter()
            heard = await asyncio.to_thread(whisper.transcribe, sound, [])
            times.append((time.perf_counter() - started) * 1000)
        right += "".join(c for c in heard.casefold() if c.isalnum() or c == " ").strip() == text.casefold()
    _show(f"{whisper.name}: end of sound to text", times)
    print(f"  heard word for word: {right} of {len(SPOKEN)}")
    print("\nLast word to first action, spoken to the test window. Negative: before the sentence had ended:")
    with DemoWindow(background=True) as window:
        show(await measure(window, whisper, None, _rounds(runs)))


def computer_voice(text: str) -> np.ndarray:
    """`text` must be our own constant: it goes into a PowerShell command."""
    assert all(c.isalnum() or c == " " for c in text)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "voice.wav"
        script = (
            "Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo 16000, 'Sixteen', 'Mono'; "
            f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak('{text}'); $s.Dispose()"
        )
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", script],
            check=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
        )  # fmt: skip
        with wave.open(str(path)) as sound:
            data = np.frombuffer(sound.readframes(sound.getnframes()), np.int16)
    return data.astype(np.float32) / 32768
