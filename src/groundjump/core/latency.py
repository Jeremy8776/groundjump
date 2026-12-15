"""Per-stage timing. One Trace per instruction. It keeps timings, the kinds of steps and where an error
came from, never what was said, written or shown."""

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
        self.end = self.error = ""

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

    def step(self, name: str) -> None:
        self.steps.append(name)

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
            **({"error": self.error} if self.error else {}),
        }

    def line(self) -> str:
        first = self.marks.get("first_action")
        parts = [f"first action {first:.0f} ms" if first is not None else "no action"]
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
