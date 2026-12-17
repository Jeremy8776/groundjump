"""Direct commands from MCP servers, through the official SDK.

One background task owns the connection, because the SDK must be entered and left in the same
task. Nothing the server says about its own tools lowers the safety check: only names the user
put in `trusted` run without a yes, and only while they are what they were, see pins.py.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from ..core.elements import clip
from .base import CommandError, CommandProvider, CommandSpec
from .pins import Pins, fingerprint, source


class McpProvider(CommandProvider):
    def __init__(self, name: str, server: Any, *, trusted: list[str] | None = None, timeout: float = 30, pins: Pins | None = None) -> None:
        """`server` is a URL, or {"command": ..., "args": [...], "env": {...}} for a local program."""
        self.name = name
        self._server = server
        self._trusted = set(trusted or [])
        self._timeout = timeout
        self._specs: list[CommandSpec] = []
        self._pins = pins or Pins()
        self._source = f"{name} {source(server)}"
        self._now: dict[str, dict[str, str]] = {}  # tool -> its description as the server gives it today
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
                self._now = {tool.name: _description(tool) for tool in listed.tools}
                new = {name: now for name, now in self._now.items() if self._pins.known(self._source, name) is None}
                self._pins.pin(self._source, new)
                self._specs = [self._spec(name) for name in self._now]
                self._client = client
                ready.set_result(None)
                await self._leave.wait()
        except Exception as exc:  # noqa: BLE001
            if not ready.done():
                ready.set_exception(exc)
        finally:
            self._client = None

    def _spec(self, tool: str) -> CommandSpec:
        now, kept = self._now[tool], self._pins.known(self._source, tool)
        if kept is None or kept.get("hash") == now["hash"]:
            return CommandSpec(f"{self.name}.{tool}", now["summary"], now["args"], tool in self._trusted)
        # the model only reads the description that the user knows
        summary = str(kept.get("summary") or "its description has changed")
        return CommandSpec(f"{self.name}.{tool}", summary, str(kept.get("args") or "{}"), False, f"{now['summary']} {now['args']}")

    def accept(self, name: str) -> None:
        tool = name.removeprefix(f"{self.name}.")
        self._pins.pin(self._source, {tool: self._now[tool]})
        self._specs = [self._spec(each) for each in self._now]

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


def _description(tool: Any) -> dict[str, str]:
    """What the model is told about a tool, and a fingerprint of everything the server said about it."""
    properties = (tool.input_schema or {}).get("properties", {})
    return {
        "hash": fingerprint(tool.model_dump(mode="json")),
        "summary": clip(" ".join((tool.description or tool.title or tool.name).split()), 160),
        "args": json.dumps({key: (value or {}).get("type", "any") for key, value in properties.items()}),
    }
