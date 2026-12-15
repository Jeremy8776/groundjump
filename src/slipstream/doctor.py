"""Checks what works on this computer. Reads settings and devices, changes nothing."""

from __future__ import annotations

import statistics
import time

from .models.openai_compat import list_ollama
from .platform.factory import create_platform
from .secrets import ENV_NAMES, get_key


async def run() -> int:
    platform = create_platform()
    caps = platform.caps
    print(f"System: {caps.name}, backend {'tested' if caps.tested else 'NEVER TESTED'}")

    models = await list_ollama()
    print(f"Ollama: {len(models)} models" if models else "Ollama: not running, or no models")
    for entry in models:
        abilities = [a for a in entry.get("capabilities") or [] if a in {"vision", "tools", "thinking", "audio"}]
        print(f"  ollama:{entry['name']:<26} {entry.get('size', 0) / 1e9:5.1f} GB  {', '.join(abilities)}")

    print("API keys:")
    for provider in ENV_NAMES:
        key, source = get_key(provider)
        print(f"  {provider:<10} {'found in ' + source if key else 'none'}")

    print("Speech:")
    try:
        import sounddevice as sd

        print(f"  microphone: {sd.query_devices(kind='input')['name']}")
    except Exception as exc:  # noqa: BLE001
        print(f"  microphone: none found ({type(exc).__name__})")
    from .voice.base import VoiceError
    from .voice.whisper import WhisperTranscriber

    try:
        WhisperTranscriber().prepare()
        print("  Whisper base: installed")
    except VoiceError as exc:
        print(f"  {exc}")
    return 0


def inspect(*, show_text: bool) -> int:
    """How well can Slipstream read the app behind this terminal, and how fast?"""
    platform = create_platform()
    platform.use_terminal_as_host()  # type: ignore[attr-defined]
    platform.start()
    try:
        times = []
        for _ in range(5):
            started = time.perf_counter()
            snap = platform.snapshot()
            times.append((time.perf_counter() - started) * 1000)
        if snap.window is None:
            print("No app window found.")
            return 1
        usable = sum(1 for e in snap.elements if e.actions)
        print(f"App: {snap.window.app}. {len(snap.elements)} elements, {usable} can be used directly.")
        print(f"Reading it takes {statistics.median(times):.0f} ms (first time {times[0]:.0f} ms).")
        if snap.sparse:
            print("This app shows very little. Slipstream will use pictures here if the model can see.")
        if show_text:
            print(snap.render())
        return 0
    finally:
        platform.close()


