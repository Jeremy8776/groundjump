"""The three click measurements, run on any board: the real test window or the pretend one.

A board has `platform` (for the engine), `state()` (what the window recorded) and `now_ms()`
(the clock the window's own time stamps use). Every number is judged from `state()`. The
engine's reply is only read to tell "needs a model" apart from the rest.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Protocol

from ..core.engine import Engine
from ..core.events import Events
from ..models.base import Model
from .clicks_score import Result, Round, judge_order, summarise

KNOWN_NAMES = ["Top left", "Top centre", "Top right", "Middle left", "Centre", "Middle right", "Bottom left", "Bottom centre", "Bottom right"]
KNOWN_ORDER = "click these in this order: " + ", ".join(name.lower() for name in KNOWN_NAMES)
TARGET_ORDER = "read the Target box, press that cell, and keep going until the Target box says Finished"
NEXT_ORDER = "keep pressing next until finish"
NEXT_CLICKS = 20  # then the button says Finish, and pressing that is wrong: the order says where to stop
KNOWN_LABEL = "1. Known in advance, with a model"
TARGET_LABEL = "2. See, then click, with a model"
NEXT_LABEL = "3. See, then click, no model"
NOT_SUPPORTED = "not supported: the engine needs a model for this order, and no model is set up for it"
NEEDS_MODEL = "needs a model, and none is set up. Run: uv run groundjump model"


class Board(Protocol):
    platform: Any
    quiet_s: float  # seconds the window must stand still before its state counts

    def state(self) -> dict[str, Any]: ...

    def now_ms(self) -> float: ...


@dataclass(frozen=True)
class _Outcome:
    ok: bool
    text: str
    ended: float


class _Runner:
    """An engine on a board. It says yes to its own safety questions, so it is only ever pointed
    at a pinned test window or the pretend one."""

    def __init__(self, board: Board, model: Model | None) -> None:
        self.board, self.model = board, model
        self.result: dict[str, Any] = {}
        self.engine = Engine(board.platform, model, Events(self._on), config=getattr(board, "engine_config", None))

    def _on(self, event: dict[str, Any]) -> None:
        if event["type"] == "confirm":
            asyncio.get_running_loop().call_soon(self.engine.decide, True)
        elif event["type"] == "finished":
            self.result = event

    async def open(self) -> None:
        await self.engine.start()
        if self.model:
            await self.engine.warm_up()

    async def order(self, text: str) -> _Outcome:
        self.result = {}
        self.engine.submit(text)
        await self.engine.wait()
        await self._until_still()
        return _Outcome(bool(self.result.get("ok")), str(self.result.get("text", "")), self.board.now_ms())

    async def _until_still(self) -> None:
        """The engine can say done while its last press is still on its way to the window. Measured
        on Windows: the ninth press of a nine-click reply landed up to about 300 ms after "done".
        So wait until the window has stood still for `quiet_s`, and count what it recorded then."""
        quiet, deadline = self.board.quiet_s, time.monotonic() + 2.0  # at most two seconds, then judge what there is
        last, since = self.board.state(), time.monotonic()
        while time.monotonic() < deadline:
            await asyncio.sleep(0.05)
            now = self.board.state()
            if now != last:
                last, since = now, time.monotonic()
            elif time.monotonic() - since >= quiet:
                return

    async def close(self) -> None:
        self.engine.model = None  # the next part uses it too. Whoever made it closes it
        await self.engine.close()


def _list(value: Any) -> list[Any]:
    """PowerShell writes a one-item list as a bare value, so accept either form."""
    if value is None:
        return []
    return [value] if isinstance(value, (str, int, float)) else list(value)


async def known_order(board: Board, model: Model | None, rounds: int) -> Result | str:
    """Nine cells in one order, with a model. Right and wrong come from the window's move list."""
    if model is None:
        return NEEDS_MODEL
    runner = _Runner(board, model)
    await runner.open()
    done: list[Round] = []
    try:
        for _ in range(rounds):
            await runner.order("press new game")
            started = board.now_ms()
            outcome = await runner.order(KNOWN_ORDER)
            state = board.state()
            # shortcut: the window records only presses on empty cells, so a press on a filled cell
            # counts as neither right nor wrong. Upgrade: record every press in testwindow.ps1.
            pressed, stamps = _list(state.get("moves")), _list(state.get("move_ms"))
            flags = judge_order(KNOWN_NAMES, pressed)
            right = [t for t, ok in zip(stamps, flags, strict=False) if ok]
            done.append(Round(started, outcome.ended, right, flags.count(False), len(KNOWN_NAMES) - flags.count(True)))
    finally:
        await runner.close()
    return summarise(KNOWN_LABEL, done)


async def targets(board: Board, model: Model | None, rounds: int) -> Result | str:
    """The next cell is only on the screen after the last press, so a model must read it each time."""
    if model is None:
        return NEEDS_MODEL
    runner = _Runner(board, model)
    await runner.open()
    done: list[Round] = []
    try:
        for _ in range(rounds):
            await runner.order("press start targets")
            started = board.now_ms()
            outcome = await runner.order(TARGET_ORDER)
            state = board.state()
            total = int(state.get("targets_total", 0))
            hits = int(state.get("targets_hit", 0))
            done.append(Round(started, outcome.ended, _list(state.get("target_ms")), int(state.get("targets_wrong", 0)), max(0, total - hits)))
    finally:
        await runner.close()
    return summarise(TARGET_LABEL, done)


async def next_button(board: Board, rounds: int, model: Model | None = None) -> Result | str:
    """The Next button moves on every press, so the order is "keep pressing next until finish".
    With no model this is the plain engine: if it needs a model, the answer is not supported."""
    runner = _Runner(board, model)
    await runner.open()
    done: list[Round] = []
    try:
        for _ in range(rounds):
            await runner.order("press start next")
            started = board.now_ms()
            outcome = await runner.order(NEXT_ORDER)
            if model is None and "needs a model" in outcome.text:
                return NOT_SUPPORTED
            state = board.state()
            stamps = _list(state.get("next_ms"))
            done.append(Round(started, outcome.ended, stamps, int(state.get("next_wrong", 0)), max(0, NEXT_CLICKS - len(stamps))))
    finally:
        await runner.close()
    return summarise(NEXT_LABEL, done)
