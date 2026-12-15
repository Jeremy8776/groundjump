"""Judges a click benchmark from what the test window recorded, and turns that into numbers.

Pure functions only: no window, no engine, no clock. Right, wrong and missed come from the
presses the window really received. The engine's own "ok" is never used here, so a fast
wrong answer cannot score. Speed counts right clicks only, and the time includes any wrong
presses that came before them.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass


@dataclass(frozen=True)
class Round:
    started: float  # ms, when the order went in
    ended: float  # ms, when the engine said it had finished (or gave up)
    right_stamps: list[float]  # ms, when each right click happened, in order
    wrong: int  # presses that were not the next thing wanted
    missed: int  # things wanted that never happened


@dataclass(frozen=True)
class Result:
    name: str
    rounds: int
    right: int
    wrong: int
    missed: int
    clicks_per_minute: float
    median_ms: float | None
    p90_ms: float | None

    def lines(self) -> list[str]:
        if self.median_ms is None:
            speed = "no right clicks, so no speed"
        else:
            speed = (
                f"{self.clicks_per_minute:5.0f} clicks per minute, median {self.median_ms:5.0f} ms per click, "
                f"90% under {self.p90_ms:5.0f} ms"
            )
        return [f"{self.name}", f"  {speed}", f"  right {self.right}, wrong {self.wrong}, missed {self.missed} ({self.rounds} rounds)"]


def judge_order(expected: list[str], pressed: list[str]) -> list[bool]:
    """One flag per press: True if the press is part of the longest run that matches the
    expected order. Any other press is wrong, and any expected item not matched is missed.
    One press out of turn therefore costs one wrong and one missed, and nothing more."""
    n, m = len(expected), len(pressed)
    # best[i][j]: most matches using expected[i:] and pressed[j:]
    best = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if expected[i] == pressed[j]:
                best[i][j] = best[i + 1][j + 1] + 1
            else:
                best[i][j] = max(best[i + 1][j], best[i][j + 1])
    flags = [False] * m
    i = j = 0
    while i < n and j < m:
        if expected[i] == pressed[j] and best[i][j] == best[i + 1][j + 1] + 1:
            flags[j] = True
            i += 1
            j += 1
        elif best[i + 1][j] >= best[i][j + 1]:
            i += 1
        else:
            j += 1
    return flags


def gaps(started: float, stamps: list[float]) -> list[float]:
    """Time before each right click, counted from the one before it."""
    return [later - earlier for earlier, later in zip([started, *stamps], stamps, strict=False)]


def summarise(name: str, rounds: list[Round]) -> Result:
    right = sum(len(r.right_stamps) for r in rounds)
    wrong = sum(r.wrong for r in rounds)
    missed = sum(r.missed for r in rounds)
    times = [g for r in rounds for g in gaps(r.started, r.right_stamps)]
    elapsed = sum(_span(r) for r in rounds)
    per_minute = right * 60_000 / elapsed if elapsed > 0 else 0.0
    if not times:
        return Result(name, len(rounds), right, wrong, missed, 0.0, None, None)
    return Result(name, len(rounds), right, wrong, missed, per_minute, statistics.median(times), _p90(times))


def _span(round_: Round) -> float:
    """Until the last right click when everything was done, else until the engine stopped."""
    if round_.missed == 0 and round_.right_stamps:
        return round_.right_stamps[-1] - round_.started
    return round_.ended - round_.started


def _p90(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.floor(len(ordered) * 0.9 + 0.5))]
