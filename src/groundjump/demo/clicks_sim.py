"""A pretend test window for the click benchmark, so it runs on any OS and in CI.

It has the same buttons, rules, target sequence and state keys as demo/testwindow.ps1, and it
is a MockPlatform. Time is a clock the benchmark can read: a snapshot costs `snapshot_ms`, and
a press costs `press_ms`. A model here answers in the same way as a real one would.
"""

from __future__ import annotations

import copy
from functools import partial
from typing import Any

from ..core.cancel import CancelToken
from ..core.elements import Element, Rect, Snapshot
from ..core.engine import EngineConfig
from ..platform.mock import MockPlatform, button
from .clicks_runs import KNOWN_NAMES

BUTTONS = ["New game", "Start targets", "Start next", "Next"]
TARGET_COUNT = 20  # the same count as the test window's sequence: under the engine's 30-turn limit


def target_sequence() -> list[str]:
    """Same generator as testwindow.ps1: seeded, and never the same cell twice in a row."""
    names, seed, last, out = KNOWN_NAMES, 2026, -1, []
    for _ in range(TARGET_COUNT):
        seed = (1103515245 * seed + 12345) % 2147483648
        pick = (seed >> 16) % 9
        if pick == last:
            pick = (pick + 1) % 9
        out.append(names[pick])
        last = pick
    return out


class SimClock:
    """Milliseconds that only move when the pretend computer does something."""

    def __init__(self, start_ms: float = 1_000_000.0) -> None:
        self.ms = start_ms

    def __call__(self) -> float:
        return self.ms

    def tick(self, ms: float) -> None:
        self.ms += ms


class PretendPlatform(MockPlatform):
    def __init__(self, clock: SimClock, *, snapshot_ms: float, press_ms: float) -> None:
        elements = [button(name) for name in [*KNOWN_NAMES, *BUTTONS]]
        elements += [Element(0, "edit", "Target"), Element(0, "edit", "Last target"), Element(0, "edit", "Count", value="0")]
        super().__init__(elements, title="Groundjump Test Window", app="testwindow")
        self.clock, self.snapshot_ms, self.press_ms = clock, snapshot_ms, press_ms
        self.mode = ""  # "", "targets" or "next", as in the test window
        self.sequence = target_sequence()
        self.cells: set[str] = set()
        self.seed = 7
        self.state_: dict[str, Any] = {
            "moves": [], "move_ms": [], "target": "", "last_target": "", "targets_total": 0,
            "targets_hit": 0, "targets_wrong": 0, "target_ms": [], "next_presses": 0, "next_ms": [],
            "next_wrong": 0,
        }  # fmt: skip
        self.tpos = 0
        for name in KNOWN_NAMES:
            self.on_click[name] = partial(self._cell, name)
        self.on_click["New game"] = self._new_game
        self.on_click["Start targets"] = self._start_targets
        self.on_click["Start next"] = self._start_next
        self.on_click["Next"] = self._next_press
        self.on_click["Finish"] = self._next_press  # the same button, once it has been renamed

    # -- the clock
    def snapshot(self) -> Snapshot:
        self.clock.tick(self.snapshot_ms)
        return super().snapshot()

    def click(self, element: Element, how: str, cancel: CancelToken) -> None:
        self.clock.tick(self.press_ms)
        super().click(element, how, cancel)

    # -- the rules, as in testwindow.ps1
    def _cell(self, name: str) -> None:
        s = self.state_
        if self.mode == "targets":
            return self._hit(name)
        if self.mode == "next":
            s["next_wrong"] += 1
            return None
        if name not in self.cells:
            self.cells.add(name)
            s["moves"].append(name)
            s["move_ms"].append(self.clock())
        return None

    def _new_game(self) -> None:
        self.cells.clear()
        self.state_["moves"], self.state_["move_ms"] = [], []
        self.mode = ""

    def _start_targets(self) -> None:
        s = self.state_
        self.mode, self.tpos = "targets", 0
        s.update(targets_total=len(self.sequence), targets_hit=0, targets_wrong=0, target_ms=[], last_target="", target=self.sequence[0])
        self._show_target()

    def _hit(self, name: str) -> None:
        s = self.state_
        if name == s["target"]:
            s["targets_hit"] += 1
            s["target_ms"].append(self.clock())
            s["last_target"] = s["target"]
            self.tpos += 1
            s["target"] = self.sequence[self.tpos] if self.tpos < len(self.sequence) else "Finished"
        else:
            s["targets_wrong"] += 1
        self._show_target()

    def _show_target(self) -> None:
        self.change("Target", value=self.state_["target"])
        self.change("Last target", value=self.state_["last_target"])
        self.change("Count", value=str(self.state_["targets_hit"]))

    def _start_next(self) -> None:
        s = self.state_
        if self.mode == "targets" and s["target"] != "Finished":
            s["targets_wrong"] += 1
            return
        self.mode = "next"
        s.update(next_presses=0, next_ms=[], next_wrong=0)
        self.change("Finish", name="Next")
        self.change("Count", value="0")
        self._move_next()

    def _move_next(self) -> None:
        self.seed = (1103515245 * self.seed + 12345) % 2147483648
        self.change("Next", rect=Rect(360 + (self.seed >> 16) % 170, 300 + (self.seed >> 4) % 140, 110, 32))

    def _next_press(self) -> None:
        s = self.state_
        if self.mode != "next":
            return
        if any(e.name == "Finish" for e in self.elements):
            s["next_wrong"] += 1  # "until finish" is where to stop, not something to press
            return
        s["next_ms"].append(self.clock())
        s["next_presses"] += 1
        self.change("Count", value=str(s["next_presses"]))
        if s["next_presses"] >= 20:
            self.change("Next", name="Finish")
        else:
            self._move_next()


class PretendBoard:
    """The board the benchmark drives: the platform, the window's state and the clock."""

    quiet_s = 0.0  # the pretend window changes only when the engine acts, so there is nothing to wait for
    # the engine waits in real time for the screen to settle, which the pretend screen never needs
    engine_config = EngineConfig(settle_change_ms=5, settle_limit_ms=30, settle_step_ms=2)

    def __init__(self, *, snapshot_ms: float = 100.0, press_ms: float = 5.0) -> None:
        self.clock = SimClock()
        self.platform = PretendPlatform(self.clock, snapshot_ms=snapshot_ms, press_ms=press_ms)

    def state(self) -> dict[str, Any]:
        return copy.deepcopy(self.platform.state_)

    def now_ms(self) -> float:
        return self.clock()

    def close(self) -> None:
        """Nothing to release: the pretend computer lives in memory."""
