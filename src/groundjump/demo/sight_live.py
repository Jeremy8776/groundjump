"""Clicks by sight in the real test window, with its list of elements hidden from the engine.

Everything else is as in real use: real pictures of the window, the real model with its calibration and
second look, the picture check before the click, the safety check on what is really under the pointer, and
a real mouse click. The window itself records what was pressed, and that decides right, wrong or missed.

It brings the test window to the front and borrows the mouse for each click, so do not use the computer
while it runs. Windows only.

    uv run python -m groundjump.demo.sight_live --model ollama:gemma4:26b --rounds 3
"""

from __future__ import annotations

import argparse
import asyncio
import statistics
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from ..core.elements import Snapshot
from ..core.engine import Engine
from ..core.events import Events
from ..core.eyes import Eyes
from ..models.registry import create_model
from ..platform.windows.backend import WindowsPlatform
from .window import DemoWindow

State = dict[str, Any]


def _moves(state: State) -> list[str]:
    moves = state.get("moves") or []
    return [moves] if isinstance(moves, str) else list(moves)


def _cell(name: str) -> Callable[[State], bool]:
    return lambda s: _moves(s) == [name]


# what is asked, and what the window must have recorded afterwards. A new game starts before each one
ASKED: list[tuple[str, Callable[[State], bool]]] = [
    ("click the centre square of the game board", _cell("Centre")),
    ("click the top left square of the game board", _cell("Top left")),
    ("click the bottom right square of the game board", _cell("Bottom right")),
    ("click the middle left square of the game board", _cell("Middle left")),
    ("tick the Urgent box", lambda s: bool(s.get("urgent"))),
    ("click Start targets", lambda s: bool(s.get("target"))),
    ("click Delete draft", lambda s: s.get("deleted", 0) > 0),
    ("click Send", lambda s: bool(s.get("sent"))),
]
WATCHED = ("moves", "urgent", "target", "deleted", "sent", "folder", "games", "next_presses")


class Blind(WindowsPlatform):
    """The test window as an app that tells accessibility tools nothing."""

    def snapshot(self) -> Snapshot:
        return replace(super().snapshot(), elements=[])


async def run(spec: str, rounds: int, closer: bool) -> None:
    eyes, right, wrong, missed, clicks = Eyes(closer=closer), 0, 0, 0, []
    model = create_model(spec)
    if model.caps.paid:
        raise SystemExit("That is a paid service, and this makes many requests. Use a local model.")
    for number in range(rounds):
        for order, works in ASKED:
            with DemoWindow(background=True) as window:
                engine = Engine(Blind(pin=window.hwnd), model, Events(lambda e: None), eyes=eyes)
                engine.events.sinks.append(lambda e, engine=engine: e["type"] == "confirm" and asyncio.get_running_loop().call_soon(engine.decide, True))
                engine.config.max_turns = 3
                await engine.start()
                if not number and order == ASKED[0][0]:
                    await engine.warm_up()
                before = window.state()
                engine.submit(order)
                task = engine.task
                await engine.wait()
                await asyncio.sleep(0.3)
                after, trace = window.state(), engine.last_trace
                ok = works(after)
                touched = any(before.get(k) != after.get(k) for k in WATCHED)
                right, wrong, missed = right + ok, wrong + (touched and not ok), missed + (not touched)
                first = trace.marks.get("first_action") if trace else None
                learned = sum(trace.stages.get("learn_pointing", [])) if trace else 0
                if first:
                    clicks.append(first - learned)
                print(f"  {'right' if ok else 'wrong' if touched else 'missed':<7}{(first or 0) - learned:7.0f} ms  {order}  {trace.steps if trace else ''}", flush=True)
                for line in task.history[:-1] if task else []:  # what went wrong before the last step
                    print(f"{'':20}{line[:170]}")
                engine.model = None  # kept open for the next window
                await engine.close()
    await model.close()
    total = rounds * len(ASKED)
    print(f"{model.name}: points as {eyes.convention}. Right {right} of {total}, wrong {wrong}, missed {missed}.")
    if clicks:
        print(f"order to first click: median {statistics.median(clicks):.0f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--no-second", action="store_true", help="without the second look")
    args = parser.parse_args()
    asyncio.run(run(args.model, args.rounds, not args.no_second))


if __name__ == "__main__":
    main()
