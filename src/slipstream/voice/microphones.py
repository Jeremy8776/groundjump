"""Finds microphones and remembers which one the user picked.

Windows lists every microphone once per sound system. Only DirectSound gives full names and
accepts 16 kHz from any device, so that is the list shown there.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from ..config import HOME
from .base import VoiceError

CHOICE = HOME / "microphone.txt"
_NOT_REAL = ("primary sound", "sound mapper")


@dataclass(frozen=True)
class Microphone:
    device: int
    name: str


def microphones(*, refresh: bool = False) -> list[Microphone]:
    """`refresh` also finds newly plugged-in ones. Only use it while no stream is open."""
    try:
        import sounddevice as sd

        if refresh:
            sd._terminate()
            sd._initialize()
        systems = sd.query_hostapis()
        wanted = "Windows DirectSound" if sys.platform == "win32" else systems[sd.default.hostapi]["name"]
        numbers = next(s["devices"] for s in systems if s["name"] == wanted)
        found = [(n, sd.query_devices(n)) for n in numbers]
    except Exception as exc:
        raise VoiceError(f"could not list the microphones: {exc}") from exc
    return [
        Microphone(n, " ".join(d["name"].split()))
        for n, d in found
        if d["max_input_channels"] > 0 and not d["name"].casefold().startswith(_NOT_REAL)
    ]


def pick(wanted: str, found: list[Microphone]) -> Microphone:
    """By number in the list (from 1), or by name or part of it."""
    wanted = wanted.strip()
    if wanted.isdigit() and 1 <= int(wanted) <= len(found):
        return found[int(wanted) - 1]
    plain = wanted.casefold()
    exact = [m for m in found if m.name.casefold() == plain]
    matches = exact or [m for m in found if plain and not plain.isdigit() and plain in m.name.casefold()]
    if not matches:
        raise VoiceError(f'there is no microphone "{wanted}"')
    if len(matches) > 1 and not exact:
        raise VoiceError(f'"{wanted}" fits more than one microphone: ' + "; ".join(m.name for m in matches))
    return matches[0]


def listing(found: list[Microphone], current: str) -> str:
    """Numbered lines for the user. `current` is "" for the system default."""
    lines = [f"{'*' if m.name == current else ' '} {n}. {m.name}" for n, m in enumerate(found, 1)]
    return "\n".join([*lines, f"{' ' if current else '*'} default: whatever the system uses"])


def remembered(path: Path = CHOICE) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


def remember(name: str, path: Path = CHOICE) -> None:
    """An empty name goes back to the system default."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
    except OSError as exc:
        raise VoiceError(f"could not remember the microphone: {exc}") from exc
