"""A scripted model, for tests and for measuring the engine without a real model."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable

from .base import Model, ModelCaps, Request

Reply = str | Callable[[Request], str]


class ScriptedModel(Model):
    """Plays back one reply per turn, a few characters at a time, then says done."""

    def __init__(self, replies: list[Reply], *, caps: ModelCaps | None = None, delay: float = 0.0, chunk: int = 7):
        self.name = "scripted"
        self.caps = caps or ModelCaps()
        self.replies = list(replies)
        self.requests: list[Request] = []
        self.delay = delay
        self.chunk = chunk
        self.closed_early = 0

    async def stream(self, request: Request) -> AsyncIterator[str]:
        self.requests.append(request)
        reply = self.replies.pop(0) if self.replies else '{"do":"done"}'
        text = reply(request) if callable(reply) else reply
        finished = False
        try:
            for start in range(0, len(text), self.chunk):
                await asyncio.sleep(self.delay)
                yield text[start : start + self.chunk]
            finished = True
        finally:
            self.closed_early += not finished
