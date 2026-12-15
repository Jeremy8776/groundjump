"""A small rig: a mock mail window, a scripted model and the real engine."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from groundjump.core.elements import Element
from groundjump.core.engine import Engine, EngineConfig
from groundjump.core.events import Events
from groundjump.core.eyes import Eyes
from groundjump.models.base import ModelCaps
from groundjump.models.mock import ScriptedModel
from groundjump.platform.mock import MockPlatform, button, field

QUICK = {"settle_change_ms": 5, "settle_limit_ms": 30, "settle_step_ms": 2}


def say(*actions: dict[str, Any]) -> str:
    return "\n".join(json.dumps(a) for a in actions)


def mail() -> MockPlatform:
    return MockPlatform([
        field("To"), field("Subject"), field("Message body"),
        Element(0, "checkbox", "Urgent", checked=False, actions=frozenset({"toggle"})),
        button("Send"), button("Attach"), button("Bold"),
        field("Password", password=True),
    ])  # fmt: skip


class Rig:
    def __init__(self, replies=(), *, platform=None, caps=None, delay=0.0, chunk=7, commands=None, eyes=None, **config) -> None:
        self.platform = platform or mail()
        self.model = ScriptedModel(list(replies), caps=caps or ModelCaps(), delay=delay, chunk=chunk)
        self.events: list[dict[str, Any]] = []
        self.engine = Engine(
            self.platform, self.model, Events(self.events.append),
            commands=commands, config=EngineConfig(**{**QUICK, **config}),
            eyes=eyes or Eyes(learn=False, closer=False),  # each asks the model on its own, see test_eyes.py
        )  # fmt: skip

    async def __aenter__(self) -> Rig:
        assert await self.engine.start() == []
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.engine.close()

    async def order(self, text: str) -> dict[str, Any]:
        self.engine.submit(text)
        return await self.finish()

    async def finish(self) -> dict[str, Any]:
        await asyncio.wait_for(self.engine.wait(), 5)
        return self.of("finished")[-1]

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["type"] == kind]

    async def until(self, test, seconds: float = 3) -> None:
        async with asyncio.timeout(seconds):
            while not test():
                await asyncio.sleep(0.002)

    async def until_asked(self) -> str:
        await self.until(lambda: self.engine.waiting_for)
        return next(e["text"] for e in reversed(self.events) if e["type"] in {"confirm", "question"})

    @property
    def done(self) -> list[str]:
        return self.platform.done
