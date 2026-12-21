"""The click benchmark: clicks per minute, time per click, and right, wrong and missed presses.

`run` measures the real test window (Windows only), and `groundjump bench` prints it after the
other parts. `simulated` runs the same three measurements on the pretend window, on any OS.
Parts 1 and 2 need a model. Part 3 uses no model: if the engine needs one, it says so.
"""

from __future__ import annotations

import time
from typing import Any

from ..models.base import Model
from .clicks_models import PolicyModel, TargetReader
from .clicks_models import known_order as known_policy
from .clicks_runs import KNOWN_LABEL, NEXT_LABEL, TARGET_LABEL, known_order, next_button, targets
from .clicks_score import Result
from .clicks_sim import PretendBoard
from .window import DemoWindow


def rounds_for(runs: int, rounds: int | None = None) -> int:
    """`runs` is the bench's sample count. Each round is nine clicks or thirty targets. `rounds` asks for a number
    of its own: results differ a lot between rounds, so a figure from two of them says little."""
    return max(1, rounds if rounds is not None else runs // 10)


class RealBoard:
    """The Groundjump test window, pinned, shown without taking the keyboard focus."""

    # shortcut: a fixed wait for the window to stand still after "done", since the engine does not wait
    # for its last press. Upgrade: have the engine finish its own actions before it reports done.
    quiet_s = 0.4

    def __init__(self) -> None:
        from ..platform.windows.backend import WindowsPlatform

        self.window = DemoWindow(background=True)
        self.platform = WindowsPlatform(pin=self.window.hwnd)

    def state(self) -> dict[str, Any]:
        return self.window.state()

    def now_ms(self) -> float:
        return time.time() * 1000  # the window stamps with UTC milliseconds too

    def close(self) -> None:
        self.window.close()

    def __enter__(self) -> RealBoard:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


async def run(model: Model | None, runs: int, rounds: int | None = None) -> list[Result | str]:
    """Each part gets its own test window, so one part cannot leave state behind for the next."""
    rounds = rounds_for(runs, rounds)
    print("\nClicks in the test window, judged from what the window recorded:")
    results: list[Result | str] = []
    with RealBoard() as board:
        results.append(await known_order(board, model, rounds))
    with RealBoard() as board:
        results.append(await targets(board, model, rounds))
    with RealBoard() as board:
        results.append(await next_button(board, rounds))
    if model:
        await model.close()
    _show_all(results)
    return results


async def simulated(
    *, snapshot_ms: float = 100.0, press_ms: float = 5.0, runs: int = 20, rounds: int | None = None
) -> list[Result | str]:
    """The same three parts on the pretend window, with scripted models. Times are on its clock."""
    rounds = rounds_for(runs, rounds)
    timing = {"snapshot_ms": snapshot_ms, "press_ms": press_ms}
    results: list[Result | str] = [
        await known_order(PretendBoard(**timing), PolicyModel(known_policy()), rounds),
        await targets(PretendBoard(**timing), PolicyModel(TargetReader()), rounds),
        await next_button(PretendBoard(**timing), rounds),
    ]
    return results


def _show_all(results: list[Result | str]) -> None:
    for label, result in zip((KNOWN_LABEL, TARGET_LABEL, NEXT_LABEL), results, strict=True):
        if isinstance(result, str):
            print(f"{label}\n  {result}")
        else:
            print("\n".join(f"  {line}" if i else line for i, line in enumerate(result.lines())))
