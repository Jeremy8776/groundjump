"""Runs blocking platform calls on one dedicated thread, off the event loop.

Invariant: a stop always gets through. So here, and wherever else a task waits, it is `asyncio.timeout` and never
`asyncio.wait_for`: in Python 3.11 that one drops a cancel that comes just as the call ends, and the task goes on.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TypeVar

from ..platform.base import Platform, PlatformError

T = TypeVar("T")


class Worker:
    def __init__(self, platform: Platform, timeout: float = 20.0) -> None:
        self.platform = platform
        self.timeout = timeout
        self._stuck: Future[object] | None = None  # a call that did not come back in time
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="platform")

    async def start(self) -> None:
        await self.run(self.platform.start)

    async def run(self, call: Callable[..., T], *args: object, timeout: float | None = None) -> T:
        if self._stuck and not self._stuck.done():  # there is one thread, so this would only wait behind it
            raise PlatformError("the app on screen is still not responding")
        future = self._pool.submit(call, *args)
        try:
            async with asyncio.timeout(timeout or self.timeout):
                return await asyncio.wrap_future(future)
        except TimeoutError as exc:
            self._stuck = future
            raise PlatformError("the app on screen is not responding") from exc

    async def close(self) -> None:
        try:
            await self.run(self.platform.close, timeout=3)
        except PlatformError:
            pass
        self._pool.shutdown(wait=False, cancel_futures=True)
