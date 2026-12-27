"""Ollama through its own API instead of its OpenAI-compatible one.

The reason is `num_ctx`. The compatible API cannot set it, so Ollama reserves the model's full
context (262,144 tokens for gemma4:26b), which pushed part of that model off a 24 GB graphics
card. Groundjump sends about 2,000 tokens, so a small context is enough and everything fits.

Docs checked 15/12/2026: docs.ollama.com/api (chat, show, tags, ps).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import shutil
import subprocess
from collections.abc import AsyncIterator
from typing import Any

import httpx

from ..addresses import HERE, NETWORK, place
from .base import Model, ModelCaps, ModelError, ReplyCut, Request
from .http import BadRequest, new_client, post_stream

BASE_URL = "http://localhost:11434"
CONTEXT = 16_384
KEEP_ALIVE = "30m"
ASK_SECONDS = 5  # to learn what a model can do, when an order waits for that


class Ollama(Model):
    def __init__(
        self,
        model: str,
        *,
        base_url: str = "",
        vision: bool | None = None,
        effort: str = "",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.model = model
        self.name = f"Ollama {model}"
        self.base = (base_url or BASE_URL).rstrip("/").removesuffix("/v1")
        self.effort = effort
        self._where, self._cloud = place(self.base), online({"name": model})
        self.caps = self._caps(bool(vision), True, None if self._where == HERE and not self._cloud else True)
        self._vision = vision
        self._can_think = False
        self._known = False  # has Ollama said what this model can do? Until then `remote` is None, so private text stays hidden
        self._version = ""
        self._client = client or new_client()

    def _caps(self, vision: bool, tools: bool, remote: bool | None) -> ModelCaps:
        """A model in Ollama's cloud is used through this computer, but what it is sent goes there."""
        return ModelCaps(vision=vision, tools=tools, remote=remote, paid=bool(remote) and (self._where != NETWORK or self._cloud))

    @property
    def identity(self) -> str:
        return f"{self.base} {self.model} {self._version}"

    def _body(self, request: Request) -> dict[str, Any]:
        message: dict[str, Any] = {"role": "user", "content": request.user}
        if request.picture:
            message["images"] = [base64.b64encode(request.picture.data).decode()]
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": request.system}, message],
            "stream": True,
            "keep_alive": KEEP_ALIVE,
            "options": {"num_ctx": CONTEXT, "num_predict": request.max_tokens, "temperature": 0},
        }
        if self._can_think:
            # Thinking out loud first would cost seconds per step, so it is off unless asked for.
            body["think"] = self.effort if self.effort and self.effort != "none" else False
        return body

    async def stream(self, request: Request) -> AsyncIterator[str]:
        while True:
            body = self._body(request)
            try:
                async with post_stream(self._client, f"{self.base}/api/chat", {}, body, "Ollama") as response:
                    async for line in response.aiter_lines():
                        if text := _text_of(line):
                            yield text
                        if '"length"' in line and json.loads(line).get("done_reason") == "length":
                            raise ReplyCut
                return
            except BadRequest as exc:
                if "think" not in body or "think" not in str(exc):
                    raise
                self._can_think = False

    async def prepare(self) -> None:
        try:
            shown = await self._client.post(f"{self.base}/api/show", json={"model": self.model})
            if shown.status_code == 404:
                raise ModelError(f"Ollama does not have {self.model}. See: ollama list")
            shown.raise_for_status()
            about = shown.json()
            abilities = about.get("capabilities") or []
            self._version = str(about.get("modified_at") or "")  # a newer download may point differently
        except httpx.ConnectError as exc:
            raise ModelError("Ollama is not running. Start it, or choose another model.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelError(f"Ollama could not describe {self.model}: {type(exc).__name__}") from exc
        vision = "vision" in abilities if self._vision is None else self._vision
        self._cloud = online({**about, "name": self.model})
        self.caps = self._caps(vision, "tools" in abilities, self._cloud or self._where != HERE)
        self._can_think = "thinking" in abilities
        self._known = True

    async def ready(self) -> None:
        if not self._known:
            with contextlib.suppress(ModelError, TimeoutError):
                async with asyncio.timeout(ASK_SECONDS):
                    await self.prepare()

    async def loaded(self) -> bool | None:
        try:
            running = (await self._client.get(f"{self.base}/api/ps", timeout=0.5)).raise_for_status().json().get("models") or []
            names = {str(entry.get(key)) for entry in running for key in ("name", "model")}
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        return bool(names & {self.model, f"{self.model}:latest"})

    async def close(self) -> None:
        await self._client.aclose()


def _text_of(line: str) -> str:
    if not line.strip():
        return ""
    try:
        event = json.loads(line)
    except ValueError as exc:
        raise ModelError("Ollama sent a reply I could not read") from exc
    if error := event.get("error"):
        raise ModelError(f"Ollama: {error}")
    return (event.get("message") or {}).get("content") or ""


def online(entry: dict[str, Any]) -> bool:
    """Does this model run in Ollama's cloud? `entry` is from /api/tags or /api/show, with its "name".

    The fields come from api/types.go in Ollama's source, the endings from docs.ollama.com/cloud/models. Checked 17/12/2026."""
    tag = str(entry.get("name", "")).rpartition(":")[2].casefold()
    return bool(entry.get("remote_host") or entry.get("remote_model")) or tag == "cloud" or tag.endswith("-cloud")


async def list_models(client: httpx.AsyncClient | None = None) -> list[dict[str, Any]]:
    """Models on this machine, or [] when Ollama is not running."""
    own = client or httpx.AsyncClient(timeout=2)
    try:
        response = await own.get(f"{BASE_URL}/api/tags")
        response.raise_for_status()
        return response.json().get("models") or []
    except (httpx.HTTPError, ValueError):
        return []
    finally:
        if client is None:
            await own.aclose()


def choose(models: list[dict[str, Any]], gpu_bytes: int) -> str:
    """The best model on this computer to start with, never one in the cloud: the largest that fits the graphics card with room to
    spare, because the smallest ones lose track of longer tasks. Without a known card, the
    smallest. Models that can see come first."""
    usable = [
        (("vision" in abilities), entry.get("size", 0), entry["name"])
        for entry in models
        if {"completion", "tools"} <= set(abilities := entry.get("capabilities") or []) and not online(entry)
    ]
    if not usable:
        return ""
    fitting = [m for m in usable if m[1] <= gpu_bytes * 0.75]
    if fitting:
        return max(fitting)[2]
    return min(usable, key=lambda m: (not m[0], m[1]))[2]


def gpu_bytes() -> int:
    """Memory of the largest NVIDIA card, or 0.

    shortcut: NVIDIA only, add AMD and Apple when someone can test on them."""
    tool = shutil.which("nvidia-smi")
    if not tool:
        return 0
    try:
        out = subprocess.run(
            [tool, "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout  # fmt: skip
        return max((int(line) for line in out.split()), default=0) * 1024 * 1024
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0
