"""Local speech recognition with faster-whisper (MIT). Nothing leaves this computer.

The model is only ever read from the local cache. Downloading one is a separate command that
the user runs, so starting Groundjump never downloads anything.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import shutil
import sys
from pathlib import Path

import numpy as np

from .base import SAMPLE_RATE, Transcriber, VoiceError

log = logging.getLogger("groundjump")
BEAM = 3  # how many readings it keeps in mind. More is better with accents, and slower
SIZES_MB = {"tiny": 75, "base": 145, "small": 485, "medium": 1530, "large-v3-turbo": 1620}


# Best first. The large one is only quick enough on a graphics card.
_ON_CARD = ("large-v3-turbo", "small", "medium", "base", "tiny")
_ON_PROCESSOR = ("small", "base", "tiny")


class WhisperTranscriber(Transcriber):
    """Without a size, the best installed model that this computer runs quickly."""

    def __init__(self, size: str = "", *, language: str = "en", device: str = "auto") -> None:
        self.size, self.language, self.device = size, language, device
        self.name = f"Whisper {size or 'automatic'}"
        self._model = None
        self._running: tuple[str, str] | None = None  # size and device
        self._left: list[tuple[str, str]] = []  # what to try after that

    def prepare(self) -> None:
        self._left = candidates(self.size, self.device, installed(), graphics_card())
        loaded, trouble = self._next()
        if loaded:
            return
        size = self.size or "small"
        if size in installed():
            raise VoiceError(f"the speech model Whisper {size} would not start: {trouble}")
        detail = f" (about {SIZES_MB[size]} MB from huggingface.co)" if size in SIZES_MB else ""
        raise VoiceError(
            f"the speech model Whisper {size} is not ready. To download it{detail}, run: "
            f"uv run groundjump voice-setup --size {size}"
        )

    def _next(self) -> tuple[bool, Exception | None]:
        """Load the first of those left that starts, and say what was wrong with the last one that did not."""
        trouble: Exception | None = None
        while self._left:
            size, device = self._left.pop(0)
            try:
                self._load(size, device)
                self._running = size, device
                return True, None
            except Exception as exc:  # noqa: BLE001  (a card without its libraries or memory: try the next)
                log.info("Whisper %s on %s: %s", size, device, exc)
                trouble, self._model = exc, None
        return False, trouble

    def fall_back(self) -> bool:
        if not self._left:
            return False  # the one that fails stays, because it may work again later
        failed, self._model = self._running, None  # first, to make room on the card
        loaded, _ = self._next()
        if not loaded and failed:
            self._left = [failed]  # nothing else starts, so the next sentence tries that one again
        return loaded

    def _load(self, size: str, device: str) -> None:
        from faster_whisper import WhisperModel

        self._model = WhisperModel(
            size, device=device, compute_type="int8" if device == "cpu" else "int8_float16",
            cpu_threads=8, local_files_only=True,
        )  # fmt: skip
        self.transcribe(np.zeros(SAMPLE_RATE, np.float32), [])  # the first run is slow, so do it now
        self.size = size
        self.name = f"Whisper {size} ({'graphics card' if device == 'cuda' else 'processor'})"

    @property
    def knows_names(self) -> bool:
        """The smallest models leave the name out once they have been told it."""
        return self.size not in {"tiny", "base"}

    def is_speech(self, audio: np.ndarray) -> bool:
        """With the small Silero model that comes inside faster-whisper. Takes a few milliseconds."""
        from faster_whisper.vad import get_speech_timestamps

        return bool(get_speech_timestamps(louder(audio), min_speech_duration_ms=100))

    def transcribe(self, audio: np.ndarray, hints: list[str]) -> str:
        assert self._model, "call prepare() first"
        segments, _ = self._model.transcribe(
            louder(audio),
            language=self.language or None,
            beam_size=BEAM,
            without_timestamps=True,
            condition_on_previous_text=False,
            hotwords=", ".join(hints[:40]) or None,
        )
        kept = [s.text for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.7)]
        text = " ".join(" ".join(kept).split())
        return "" if is_echo(text, hints) else text


def louder(audio: np.ndarray) -> np.ndarray:
    """Bring quiet speech up to a normal level."""
    peak = float(np.abs(audio).max(initial=0))
    return audio if peak < 1e-5 else audio * min(0.5 / peak, 100)


def is_echo(text: str, hints: list[str]) -> bool:
    """Noise can make Whisper write out the hints instead of nothing. Nobody said that."""
    said, given = (re.sub(r"\W+", " ", t).casefold().strip() for t in (text, " ".join(hints)))
    return len(hints) > 1 and given.startswith(said) and len(said) > len(re.sub(r"\W+", " ", hints[0]).strip())


def candidates(size: str, device: str, have: set[str], card: bool) -> list[tuple[str, str]]:
    """What to try, best first. A size or device the user chose is kept to."""
    devices = [device] if device != "auto" else ["cuda", "cpu"] if card else ["cpu"]
    if size:
        return [(size, where) for where in devices if size in have or size not in SIZES_MB]
    return [(s, where) for where in devices for s in (_ON_CARD if where == "cuda" else _ON_PROCESSOR) if s in have]


def installed() -> set[str]:
    from faster_whisper.utils import download_model

    found = set()
    for size in SIZES_MB:
        try:
            download_model(size, local_files_only=True)
            found.add(size)
        except Exception:  # noqa: BLE001  (not there, or only half of it)
            continue
    return found


def graphics_card() -> bool:
    """An NVIDIA card, with the library that speech recognition needs for it."""
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0 and _card_library()
    except Exception:  # noqa: BLE001
        return False


def _card_library() -> bool:
    """CUDA 12's cuBLAS: from the system, or else the copy that comes with Ollama on Windows.
    Once loaded here by its full path, ctranslate2 finds it by name."""
    if sys.platform != "win32":
        return _loads("libcublas.so.12")
    if _loads("cublas64_12.dll"):
        return True
    program = shutil.which("ollama")
    homes = [Path(program).parent] if program else []
    if local := os.environ.get("LOCALAPPDATA"):
        homes.append(Path(local) / "Programs" / "Ollama")
    folders = [home / "lib" / "ollama" / "cuda_v12" for home in homes]
    return any(all(_loads(str(f / name)) for name in ("cublasLt64_12.dll", "cublas64_12.dll")) for f in folders)


def _loads(library: str) -> bool:
    try:
        ctypes.CDLL(library)
        return True
    except OSError:
        return False


def download(size: str) -> str:
    """Fetch a model on the user's explicit request. Returns where it was saved."""
    from faster_whisper.utils import download_model

    return download_model(size)
