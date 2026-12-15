"""Runs blocking platform calls on one dedicated thread, off the event loop."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

from ..platform.base import Platform, PlatformError

T = TypeVar("T")


class Worker:
    def __init__(self, platform: Platform, timeout: float = 20.0) -> None:
        self.platform = platform
        self.timeout = timeout
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="platform")

    async def start(self) -> None:
        await self.run(self.platform.start)

    async def run(self, call: Callable[..., T], *args: object, timeout: float | None = None) -> T:
        future = asyncio.get_running_loop().run_in_executor(self._pool, lambda: call(*args))
        try:
            return await asyncio.wait_for(future, timeout or self.timeout)
        except TimeoutError as exc:
            raise PlatformError("the app on screen is not responding") from exc

    async def close(self) -> None:
        try:
            await self.run(self.platform.close, timeout=3)
        except PlatformError:
            pass
        self._pool.shutdown(wait=False, cancel_futures=True)
