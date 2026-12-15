"""Direct commands from MCP servers, through the official SDK.

One background task owns the connection, because the SDK must be entered and left in the same
task. Nothing the server says about its own tools lowers the safety check: only names the user
put in `trusted` run without a yes.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from ..core.elements import clip
from .base import CommandError, CommandProvider, CommandSpec


class McpProvider(CommandProvider):
    def __init__(self, name: str, server: Any, *, trusted: list[str] | None = None, timeout: float = 30) -> None:
        """`server` is a URL, or {"command": ..., "args": [...], "env": {...}} for a local program."""
        self.name = name
        self._server = server
        self._trusted = set(trusted or [])
        self._timeout = timeout
        self._specs: list[CommandSpec] = []
        self._client: Any = None
        self._task: asyncio.Task[None] | None = None
        self._leave = asyncio.Event()

    async def start(self) -> None:
        ready: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._hold(ready), name=f"mcp-{self.name}")
        try:
            await asyncio.wait_for(asyncio.shield(ready), self._timeout)
        except Exception as exc:
            self._task.cancel()
            raise CommandError(f"the MCP server {self.name} did not start: {exc or type(exc).__name__}") from exc

    async def _hold(self, ready: asyncio.Future[None]) -> None:
        try:
            try:
                from mcp import Client, StdioServerParameters
            except ImportError as exc:
                raise CommandError("MCP support is not installed. Run: uv sync --extra mcp") from exc
            server = StdioServerParameters(**self._server) if isinstance(self._server, dict) else self._server
            async with Client(server, read_timeout_seconds=self._timeout) as client:
                listed = await client.list_tools()
                self._specs = [self._spec(tool) for tool in listed.tools]
                self._client = client
                ready.set_result(None)
                await self._leave.wait()
        except Exception as exc:  # noqa: BLE001
            if not ready.done():
                ready.set_exception(exc)
        finally:
            self._client = None

    def _spec(self, tool: Any) -> CommandSpec:
        properties = (tool.input_schema or {}).get("properties", {})
        args = json.dumps({key: (value or {}).get("type", "any") for key, value in properties.items()})
        summary = clip(" ".join((tool.description or tool.title or tool.name).split()), 160)
        return CommandSpec(f"{self.name}.{tool.name}", summary, args, tool.name in self._trusted)

    def specs(self) -> list[CommandSpec]:
        return self._specs

    async def call(self, name: str, args: dict[str, Any]) -> str:
        if self._client is None:
            raise CommandError(f"the MCP server {self.name} is not connected")
        try:
            result = await self._client.call_tool(name.removeprefix(f"{self.name}."), args)
        except Exception as exc:
            raise CommandError(f"{name} failed: {clip(str(exc), 200)}") from exc
        text = "\n".join(part.text for part in result.content if getattr(part, "text", None))
        if result.is_error:
            raise CommandError(f"{name} failed: {clip(text, 200)}")
        return text or json.dumps(result.structured_content or "ok")

    async def close(self) -> None:
        self._leave.set()
        if self._task:
            await asyncio.wait({self._task}, timeout=5)
            self._task.cancel()
