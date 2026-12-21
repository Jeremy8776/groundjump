"""Per-stage timing. One Trace per instruction. It keeps timings, the model, the kinds of steps, why one did
not work and where an error came from, never what was said, written or shown."""

from __future__ import annotations

import json
import statistics
import time
import traceback
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Trace:
    def __init__(self, route: str = "") -> None:
        self.route = route  # "fast", "model" or "mixed"
        self.started = time.perf_counter()
        self.stages: dict[str, list[float]] = defaultdict(list)
        self.marks: dict[str, float] = {}
        self.steps: list[str] = []  # such as "turn+picture", "click", "paint!" for one that did not work
        self.reasons: list[str] = []  # why a step did not work, such as "click:gone". Fixed words only
        self.end = self.error = self.model = ""
        self._seen: float | None = None  # when a change on screen was noticed, not yet answered by an action
        self._acted: float | None = None  # when the last action was done, not yet followed by a model request

    def now_ms(self) -> float:
        return (time.perf_counter() - self.started) * 1000

    @contextmanager
    def span(self, stage: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            self.add(stage, (time.perf_counter() - start) * 1000)

    def add(self, stage: str, ms: float) -> None:
        self.stages[stage].append(ms)

    def mark(self, name: str) -> None:
        """Record the first time something happened, measured from the instruction."""
        self.marks.setdefault(name, self.now_ms())

    def seen(self, at: float | None = None) -> None:
        """A change on screen was noticed, at `at` or now. Unless one is already waiting for an action."""
        if self._seen is None:
            self._seen = self.now_ms() if at is None else at

    def acted(self) -> None:
        """An action that touches the computer is done. "seen_to_action" is the time per click that a rate of
        clicks per minute is worked out from."""
        now = self.now_ms()
        if self._seen is not None:
            self.add("seen_to_action", now - self._seen)
        self._seen, self._acted = None, now

    def requested(self) -> None:
        """A model request is going out. "action_to_request" is the time from the last action to it."""
        if self._acted is not None:
            self.add("action_to_request", self.now_ms() - self._acted)
            self._acted = None

    def step(self, name: str) -> None:
        self.steps.append(name)

    def failed(self, step: str, why: str) -> None:
        self.reasons.append(f"{step}:{why}")

    def used(self, route: str) -> None:
        self.route = route if self.route in {"", route} else "mixed"

    def summary(self) -> dict[str, object]:
        return {
            "route": self.route,
            "total_ms": round(self.marks.get("finished", self.now_ms()), 1),
            "marks": {k: round(v, 1) for k, v in self.marks.items()},
            "stages": {
                k: {"n": len(v), "median_ms": round(statistics.median(v), 1), "sum_ms": round(sum(v), 1)}
                for k, v in self.stages.items()
            },
            "end": self.end,
            "steps": " ".join(self.steps[:200]),
            **({"model": self.model} if self.model else {}),
            **({"why": " ".join(self.reasons[:200])} if self.reasons else {}),
            **({"error": self.error} if self.error else {}),
        }

    def line(self) -> str:
        first = self.marks.get("first_action")
        parts = [f"first action {first:.0f} ms" if first is not None else "no action"]
        heard = self.marks.get("sentence_heard")  # a step may run before the sentence is complete
        if first is not None and heard is not None and first < heard:
            parts = [f"first action {heard - first:.0f} ms before the sentence was complete"]
        parts.append(f"total {self.marks.get('finished', self.now_ms()):.0f} ms")
        for stage, values in self.stages.items():
            count = f" x{len(values)}" if len(values) > 1 else ""
            parts.append(f"{stage} {statistics.median(values):.0f} ms{count}")
        return f"[{self.route or 'none'}] " + ", ".join(parts)


def whereabouts(exc: BaseException) -> str:
    """The kind of an error and the place in this program. Its text could quote the screen, so that stays out."""
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if "groundjump" in f.filename]
    return type(exc).__name__ + (f" at {Path(frames[-1].filename).name}:{frames[-1].lineno}" if frames else "")


class TraceLog:
    """Appends summaries to a JSONL file. A full disk or a locked file never breaks a task."""

    def __init__(self, path: Path | None) -> None:
        self.path = path

    def write(self, trace: Trace) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"at": round(time.time()), **trace.summary()}) + "\n")
        except OSError:
            self.path = None
