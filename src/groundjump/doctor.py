"""Checks what works on this computer. Reads settings and devices, changes nothing."""

from __future__ import annotations

import statistics
import time
from pathlib import Path

from .config import PLACE, Config, ConfigError, load
from .models import choice, registry
from .models.base import ModelError
from .models.ollama import list_models, online
from .overlay import problems
from .platform.factory import create_platform
from .secrets import ENV_NAMES, get_key


async def run(path: Path | None = None) -> int:
    """1 when something here stops Groundjump from starting."""
    config, broken = _settings(path)
    platform = create_platform()
    caps = platform.caps
    print(f"System: {caps.name}, backend {'tested' if caps.tested else 'NEVER TESTED'}")
    print("".join(f"  To do: {what}\n" for what in getattr(platform, "missing_permissions", list)()), end="")

    models = await list_models()
    print(f"Ollama: {len(models)} models" if models else "Ollama: not running, or no models")
    for entry in models:
        abilities = [a for a in entry.get("capabilities") or [] if a in {"vision", "tools", "thinking", "audio"}]
        print(f"  ollama:{entry['name']:<26} {entry.get('size', 0) / 1e9:5.1f} GB  {', '.join(abilities)}{'  ONLINE, in the cloud of Ollama' * online(entry)}")

    broken |= not await _model(config)

    print("API keys:")
    for provider in ENV_NAMES:
        key, source = get_key(provider)
        print(f"  {provider:<10} {'found in ' + source if key else 'none'}")

    print("Speech:")
    from .voice.base import VoiceError
    from .voice.microphones import listing, microphones, remembered
    from .voice.whisper import WhisperTranscriber

    try:
        print(listing(microphones(), remembered() or config.voice.microphone))
    except VoiceError as exc:
        print(f"  {exc}")

    try:
        whisper = WhisperTranscriber(config.voice.model, language=config.voice.language, device=config.voice.device)
        whisper.prepare()
        print(f"  {whisper.name} works{'' if config.voice.enabled else ', but voice is off in the settings'}")
    except VoiceError as exc:
        print(f"  {exc}")

    if last := problems.latest():
        print(f"Last problem of the bubble: {last}\n  All of them: {problems.PLACE}")
    return int(broken)


def _settings(path: Path | None) -> tuple[Config, bool]:
    """The settings, and whether they are wrong. The rest is then checked with the defaults."""
    place = path or PLACE
    try:
        config = load(path)
    except ConfigError as exc:
        print(f"Settings: WRONG, so Groundjump does not start. {exc}")
        return Config(), True
    print(f"Settings: {place}" if place.is_file() else f"Settings: the defaults. There is no {place}")
    return config, False


async def _model(config: Config) -> bool:
    """Which model an order would go to, and who chose it. False when Groundjump cannot start with it."""
    if spec := choice.remembered():
        source = 'picked with "uv run groundjump model"'
        if config.model and config.model != spec:
            source += f", which wins over {config.model} in the settings"
    elif spec := config.model:
        source = "from the settings"
    elif spec := await registry.pick_local_model():
        source = "the largest on this computer that fits"
    else:
        print("Model: none, so only simple orders work. Choose one with: uv run groundjump model")
        return True
    print(f"Model: {spec}, {source}")
    try:
        model = registry.create_model(
            spec, base_url=config.base_url, vision=config.vision, effort=config.effort, subscription=config.claude_subscription
        )
    except ModelError as exc:
        print(f"  WRONG, so Groundjump does not start: {exc}")
        return False
    await model.close()
    return True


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


