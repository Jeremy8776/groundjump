"""Claude on the user's own subscription, through the Claude Code program they installed.

Groundjump starts the official `claude` command and never sees, reads or stores the sign-in.
Taking the subscription's token and calling the API with it is not allowed by Anthropic, and is
deliberately not offered here. Docs checked 15/12/2026: code.claude.com/docs (headless, cli-reference).

One process is started ahead and kept, because a kept connection answers about 0.4 seconds sooner.
After each reply "/clear" empties its conversation, so requests know nothing of each other.
Stopping a reply ends the process and starts a new one.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from .base import Model, ModelCaps, ModelError, ReplyCut, Request

DEFAULT_MODEL = "haiku"
SIGN_IN = "Run: claude auth login"
_KEEP = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_GIT_BASH_PATH"}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LONGEST_LINE = 8 * 1024 * 1024
# Haiku 5.5 thinks before most replies here, and no setting stops it. Measured on 17/12/2026 while making slides, 16 replies
# each: the first action came after 2.1 instead of 2.5 seconds with this, and at worst after 2.7 instead of 3.5.
HURRY = "\n\nAnswer at once, without reasoning first. If you must think, at most one short sentence."
END_SECONDS = 3.0  # for a program to be gone after it was ended
REST_SECONDS = 1.5  # for the end of a reply that nobody reads any more. A new process costs more than that


def clean_environment(source: dict[str, str]) -> dict[str, str]:
    """Without API keys, because Claude Code would use one before the subscription, and that costs
    money separately. Also without settings left by a Claude session Groundjump was started from."""
    kept = {k: v for k, v in source.items() if k in _KEEP or not k.upper().startswith(("ANTHROPIC", "CLAUDE"))}
    return kept | {
        "CLAUDE_CODE_DISABLE_THINKING": "1",  # costs time at every step. Haiku 5.5 still thinks, see HURRY
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(Request.max_tokens),
        "CLAUDE_CODE_MAX_RETRIES": "3",  # it waits longer each time, and nobody sees that
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }


class _Gone(ModelError):
    """The program ended by itself."""


class ClaudeCode(Model):
    def __init__(self, model: str = DEFAULT_MODEL, *, effort: str = "low", program: list[str] | None = None) -> None:
        self.model, self.effort = model, effort
        self.name = f"Claude {model} (your subscription)"
        self.caps = ModelCaps(vision=True, tools=True, paid=True, remote=True, coordinates="pixels", points=True, max_image_edge=1568, max_image_tokens=1568)
        self._program = program
        self._environment = clean_environment(dict(os.environ))
        self._signed_in = False
        self._folder = tempfile.TemporaryDirectory(prefix="groundjump-claude-", ignore_cleanup_errors=True)
        self._spare: asyncio.subprocess.Process | None = None
        self._tidying: asyncio.Future[None] | None = None
        self._spare_system = ""
        self._opening = asyncio.Lock()  # an order may come while the first process is still being started

    async def prepare(self) -> None:
        if self._signed_in:
            return
        if self._program is None:
            found = shutil.which("claude")
            if not found:
                raise ModelError("Claude Code is not installed. Get it from claude.com/claude-code, then run: claude auth login")
            self._program = [found]
        process = await self._start(["auth", "status"])
        try:
            out, _ = await asyncio.wait_for(process.communicate(), 20)
            status = json.loads(out)
        except (TimeoutError, ValueError) as exc:
            await self._end(process)
            raise ModelError(f"could not check the Claude sign-in. {SIGN_IN}") from exc
        if not status.get("loggedIn"):
            raise ModelError(f"Claude Code is not signed in. {SIGN_IN}")
        if "key" in str(status.get("authMethod", "")).casefold():
            raise ModelError(
                f"Claude Code is signed in with an API key, which is billed separately, not with your subscription. {SIGN_IN}"
            )
        self._signed_in = True

    async def expect(self, system: str) -> None:
        async with self._opening:
            await self._ready(system)

    async def _ready(self, system: str) -> None:
        await self.prepare()
        await self._tidied()
        if self._spare and self._spare.returncode is None and self._spare_system == system:
            return
        await self._end(self._spare)
        self._spare, self._spare_system = await self._open(system), system

    async def stream(self, request: Request) -> AsyncIterator[str]:
        """A process that died while it was waiting is replaced once, as long as nothing has been said."""
        for last in (False, True):
            said = False
            try:
                async with contextlib.aclosing(self._reply(request)) as reply:
                    async for text in reply:
                        said = True
                        yield text
                return
            except _Gone:
                if said or last:
                    raise

    async def _reply(self, request: Request) -> AsyncIterator[str]:
        async with self._opening:
            await self._ready(request.system)
            process, self._spare = self._spare, None
        assert process
        finished = False
        try:
            try:
                process.stdin.write(_message(request))
                await process.stdin.drain()
                async with contextlib.aclosing(_read(process)) as reply:
                    async for text in reply:
                        yield text
                finished = True
            except OSError as exc:
                raise _Gone("Claude Code stopped unexpectedly") from exc
        finally:
            # A task of its own: nobody waits for it, and stopping an order cannot interrupt it.
            self._tidying = asyncio.ensure_future(self._tidy(process, finished, request.system))

    async def _tidy(self, process: asyncio.subprocess.Process, finished: bool, system: str) -> None:
        """Make a process ready for the next request: this one if it is at rest, or a new one."""
        if await _clear(process, finished):
            self._spare = process
            return
        await self._end(process)
        with contextlib.suppress(ModelError):  # the next request will say what is wrong
            self._spare = await self._open(system)

    async def _tidied(self) -> None:
        if self._tidying:
            await asyncio.shield(self._tidying)
            self._tidying = None

    async def close(self) -> None:
        await self._tidied()
        await self._end(self._spare)
        self._spare = None
        self._folder.cleanup()

    async def _open(self, system: str) -> asyncio.subprocess.Process:
        instructions = Path(self._folder.name) / "instructions.txt"
        instructions.write_text(system + HURRY, encoding="utf-8")
        return await self._start([
            "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
            "--include-partial-messages", "--model", self.model, "--effort", self.effort,
            "--system-prompt-file", str(instructions),
            # Claude may only write text here: no tools, and nothing from the user's own setup.
            # Safe mode also turns off skills. "/clear" needs the built-in commands to stay on.
            "--safe-mode", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
        ])  # fmt: skip

    async def _start(self, arguments: list[str]) -> asyncio.subprocess.Process:
        assert self._program
        try:
            return await asyncio.create_subprocess_exec(
                *self._program, *arguments,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                env=self._environment, cwd=self._folder.name, limit=_LONGEST_LINE, creationflags=_NO_WINDOW,
            )  # fmt: skip
        except OSError as exc:
            raise ModelError(f"could not start Claude Code: {exc}") from exc

    async def _end(self, process: asyncio.subprocess.Process | None) -> None:
        """npm installs a .cmd file on Windows. Killing that leaves the real program running below it, with the pipes
        open, and then `wait` never returns. So the whole tree goes, and nothing here waits for ever."""
        if process is None or process.returncode is not None:
            return
        if os.name == "nt" and self._program and self._program[0].casefold().endswith((".cmd", ".bat")):
            await _end_tree(process.pid)
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(END_SECONDS):
                await process.wait()


async def _end_tree(pid: int) -> None:
    tool = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
    with contextlib.suppress(OSError, TimeoutError):
        killer = await asyncio.create_subprocess_exec(
            str(tool), "/T", "/F", "/PID", str(pid),
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL, creationflags=_NO_WINDOW,
        )  # fmt: skip
        async with asyncio.timeout(END_SECONDS):
            await killer.wait()


async def _clear(process: asyncio.subprocess.Process, finished: bool) -> bool:
    """Empty the conversation. False when that is not certain, and then the process must go.

    The caller may have left in the middle of a reply. Usually only its last bytes are missing,
    so wait a moment for them. A reply that goes on longer was stopped, and is ended.
    """
    cleared = False
    try:
        if not finished:
            async with asyncio.timeout(REST_SECONDS), contextlib.aclosing(_read(process)) as rest:
                async for _ in rest:
                    pass
        async with asyncio.timeout(2):
            process.stdin.write(_message(Request("", "/clear")))
            await process.stdin.drain()
            async for line in process.stdout:
                data = json.loads(line)
                cleared |= "conversation_reset" in (data.get("type"), data.get("subtype"))
                if data.get("type") == "result":
                    return cleared
    except (OSError, ValueError, TimeoutError, ModelError):
        pass
    return False


def _message(request: Request) -> bytes:
    content: list[dict[str, Any]] = []
    if request.picture:
        data = base64.b64encode(request.picture.data).decode()
        source = {"type": "base64", "media_type": request.picture.media_type, "data": data}
        content.append({"type": "image", "source": source})
    content.append({"type": "text", "text": request.user})
    message = {"type": "user", "message": {"role": "user", "content": content}, "parent_tool_use_id": None}
    return json.dumps(message).encode() + b"\n"


async def _read(process: asyncio.subprocess.Process) -> AsyncIterator[str]:
    async for line in process.stdout:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        kind, event = data.get("type"), data.get("event") or {}
        if kind == "stream_event" and event.get("type") == "content_block_delta":
            if text := event["delta"].get("text"):
                yield text
        elif kind == "stream_event" and (event.get("delta") or {}).get("stop_reason") == "refusal":
            raise ModelError("Claude declined this request")
        elif kind == "stream_event" and (event.get("delta") or {}).get("stop_reason") == "max_tokens":
            raise ReplyCut  # left alone, the program goes on with a second reply behind this one
        elif kind == "result":
            if data.get("is_error") or data.get("subtype") != "success":
                detail = data.get("result") or "; ".join(map(str, data.get("errors") or [])) or data.get("subtype")
                raise ModelError(f"Claude: {str(detail)[:300]}")
            return
    raise _Gone(f"Claude Code stopped without an answer. Check the sign-in: {SIGN_IN.removeprefix('Run: ')}")
