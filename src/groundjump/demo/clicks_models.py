"""Scripted models for the click benchmark's checks.

Each one reads the screen from the request, as a real model would, and answers with the same
JSON actions. It never sees the window's state or the expected results. A policy that cannot
find what it needs says "done", so a warm-up request or a changed screen cannot crash the run.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable

from ..models.base import Model, ModelCaps, Request

BOARD = ["Top left", "Top centre", "Top right", "Middle left", "Centre", "Middle right", "Bottom left", "Bottom centre", "Bottom right"]
DONE = '{"do":"done","text":"Done"}'

_LINE = re.compile(r'^(\d+) (\S+) ("(?:[^"\\]|\\.)*")(.*)$', re.M)
_VALUE = re.compile(r' value=("(?:[^"\\]|\\.)*")')


def read_screen(user: str) -> dict[str, tuple[int, str, str]]:
    """Element name -> (id, role, value), from the lines the engine writes for the screen."""
    found: dict[str, tuple[int, str, str]] = {}
    for line in _LINE.finditer(user):
        value = _VALUE.search(line[4])
        found[json.loads(line[3])] = (int(line[1]), line[2], json.loads(value[1]) if value else "")
    return found


def _clicks(*ids: int, finish: bool = True) -> str:
    """Clicks, then done, unless the order goes on: a model that says done after one press stops there."""
    lines = [json.dumps({"do": "click", "id": i}) for i in ids]
    return "\n".join(lines + [DONE]) if finish else "\n".join(lines)


def known_order(*, slip: bool = False) -> Callable[[Request], str]:
    """Clicks the nine cells in the order given. `slip` swaps two, so one press is out of turn."""

    def reply(request: Request) -> str:
        screen = read_screen(request.user)
        order = list(BOARD)
        if slip:
            order[0], order[4] = order[4], order[0]
        if not all(name in screen for name in order):
            return DONE
        return _clicks(*(screen[name][0] for name in order))

    return reply


class TargetReader:
    """Reads the Target box after every press and clicks that cell. `wrong_every` makes every
    n-th turn press a different cell instead. `quit_after` says done early, which leaves targets missed."""

    def __init__(self, *, wrong_every: int = 0, quit_after: int | None = None) -> None:
        self.wrong_every = wrong_every
        self.quit_after = quit_after
        self.turns = 0

    def __call__(self, request: Request) -> str:
        screen = read_screen(request.user)  # a request without the screen (the warm-up) is not a turn
        if "Target" not in screen or screen["Target"][2] in {"", "Finished"}:
            return DONE
        self.turns += 1
        if self.quit_after is not None and self.turns > self.quit_after:
            return DONE
        target = screen["Target"][2]
        cell = target
        if self.wrong_every and self.turns % self.wrong_every == 0:
            cell = next(name for name in BOARD if name != target)
        return _clicks(screen[cell][0], finish=False) if cell in screen else DONE


class NextPresser:
    """Presses whatever the one button says: Next until it reads Finish, then Finish once."""

    def __init__(self) -> None:
        self.finished = False

    def __call__(self, request: Request) -> str:
        if self.finished:
            return DONE
        screen = read_screen(request.user)
        for name in ("Finish", "Next"):
            if name in screen:
                self.finished = name == "Finish"
                return _clicks(screen[name][0], finish=name == "Finish")
        return DONE


class PolicyModel(Model):
    """A model that answers each request with what its policy returns, as one chunk."""

    def __init__(self, policy: Callable[[Request], str]) -> None:
        self.name = "scripted"
        self.caps = ModelCaps()
        self.policy = policy
        self.requests: list[Request] = []

    async def stream(self, request: Request) -> AsyncIterator[str]:
        self.requests.append(request)
        yield self.policy(request)
