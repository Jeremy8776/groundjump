"""Checks what works on this computer. Reads settings and devices, changes nothing."""

from __future__ import annotations

import statistics
import time

from .models.ollama import list_models, online
from .platform.factory import create_platform
from .secrets import ENV_NAMES, get_key


async def run() -> int:
    platform = create_platform()
    caps = platform.caps
    print(f"System: {caps.name}, backend {'tested' if caps.tested else 'NEVER TESTED'}")
    print("".join(f"  To do: {what}\n" for what in getattr(platform, "missing_permissions", list)()), end="")

    models = await list_models()
    print(f"Ollama: {len(models)} models" if models else "Ollama: not running, or no models")
    for entry in models:
        abilities = [a for a in entry.get("capabilities") or [] if a in {"vision", "tools", "thinking", "audio"}]
        print(f"  ollama:{entry['name']:<26} {entry.get('size', 0) / 1e9:5.1f} GB  {', '.join(abilities)}{'  ONLINE, in the cloud of Ollama' * online(entry)}")

    print("API keys:")
    for provider in ENV_NAMES:
        key, source = get_key(provider)
        print(f"  {provider:<10} {'found in ' + source if key else 'none'}")

    print("Speech:")
    from .voice.base import VoiceError
    from .voice.microphones import listing, microphones, remembered
    from .voice.whisper import WhisperTranscriber

    try:
        print(listing(microphones(), remembered()))
    except VoiceError as exc:
        print(f"  {exc}")

    try:
        whisper = WhisperTranscriber()
        whisper.prepare()
        print(f"  {whisper.name} works")
    except VoiceError as exc:
        print(f"  {exc}")
    return 0


def inspect(*, show_text: bool) -> int:
    """How well can Groundjump read the app behind this terminal, and how fast?"""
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
            print("This app shows very little. Groundjump will use pictures here if the model can see.")
        if show_text:
            print(snap.render())
        return 0
    finally:
        platform.close()


