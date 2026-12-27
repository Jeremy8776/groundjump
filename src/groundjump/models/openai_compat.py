"""OpenAI-compatible chat completions: OpenAI itself, LM Studio, vLLM and others.

Docs checked 15/12/2026: developers.openai.com/api/docs (chat completions, reasoning).
`max_tokens` is deprecated at OpenAI but is still the only name the local servers list, so the field depends on the preset. Servers differ
in which optional fields they accept: a refused optional field is dropped once and remembered.
"""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any

import httpx

from ..addresses import HERE, ONLINE, place
from .base import LARGE, Model, ModelCaps, ModelError, ReplyCut, Request, with_thinking
from .http import RETRIES, BadRequest, TooLarge, events, lower_limit_may_pass, new_client

_OPTIONAL = ("reasoning_effort", "stream_options", "temperature")
_ADDRESS = "Is the address right? It usually ends in /v1"


@dataclass(frozen=True)
class Preset:
    label: str
    base_url: str
    key_name: str = ""  # name of the secret; empty means no key is needed
    default_model: str = ""
    paid: bool = False
    effort: str = ""
    token_field: str = "max_tokens"
    vision: bool = False


PRESETS = {
    "openai": Preset(
        "OpenAI", "https://api.openai.com/v1", "openai", "gpt-6-luna",
        paid=True, effort="low", token_field="max_completion_tokens", vision=True,
    ),
    "lmstudio": Preset("LM Studio", "http://localhost:1234/v1"),
    "vllm": Preset("vLLM", "http://localhost:8000/v1"),
    "custom": Preset("the model server", "", "custom"),
}  # fmt: skip


class OpenAICompatible(Model):
    def __init__(
        self,
        preset: Preset,
        model: str,
        *,
        key: str = "",
        base_url: str = "",
        vision: bool | None = None,
        effort: str = "",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.preset = preset
        self.model = model
        self.name = f"{preset.label} {model}"
        self.base = (base_url or preset.base_url).rstrip("/")
        self.effort = effort or preset.effort
        where = place(self.base)
        self.caps = ModelCaps(
            vision=preset.vision if vision is None else vision, tools=True, paid=preset.paid or where == ONLINE, remote=where != HERE, coordinates="norm1000",
            **({"points": True, **LARGE} if preset.paid else {}),
        )  # fmt: skip
        self._key = key
        self._client = client or new_client()
        self._refused: set[str] = set()
        self._room = True  # may the limit be raised for thinking? Not above what the server or the account allows

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._key}"} if self._key else {}

    def _body(self, request: Request) -> dict[str, Any]:
        content: Any = request.user
        if request.picture:
            encoded = base64.b64encode(request.picture.data).decode()
            url = f"data:{request.picture.media_type};base64,{encoded}"
            content = [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": request.user}]
        body: dict[str, Any] = {
            "model": self.model,
            "messages": [{"role": "system", "content": request.system}, {"role": "user", "content": content}],
            "stream": True,
            self.preset.token_field: request.max_tokens,
        }
        if self.effort:
            body["reasoning_effort"] = self.effort
            if self._room and "reasoning_effort" not in self._refused:
                body[self.preset.token_field] = with_thinking(request, self.effort)
        if not self.preset.paid:
            body["temperature"] = 0  # reasoning models at OpenAI do not take it
        return {k: v for k, v in body.items() if k not in self._refused}

    async def stream(self, request: Request) -> AsyncIterator[str]:
        lowered = False
        while True:
            body = self._body(request)
            try:
                async with aclosing(events(
                    self._client, f"{self.base}/chat/completions", self._headers(), body, self.preset.label,
                    retries=RETRIES if self.caps.remote else 0, hint="" if self.preset.paid else _ADDRESS,
                )) as reply:  # fmt: skip
                    async for event in reply:
                        if text := _text_of(event):
                            yield text
                        if (event.get("choices") or [{}])[0].get("finish_reason") == "length":
                            raise ReplyCut
                return
            except (BadRequest, TooLarge) as exc:
                culprit = next((f for f in _OPTIONAL if f in body and f in str(exc)), None)
                if culprit:
                    self._refused.add(culprit)
                elif body[self.preset.token_field] > request.max_tokens and lower_limit_may_pass(exc):
                    self._room, lowered = False, isinstance(exc, TooLarge)
                else:
                    self._room = self._room or lowered  # the lower limit did not help, so it was not that
                    raise

    async def close(self) -> None:
        await self._client.aclose()


def _text_of(event: dict[str, Any]) -> str:
    if error := event.get("error"):
        raise ModelError(str(error.get("message") if isinstance(error, dict) else error))
    choices = event.get("choices") or []
    if not choices:
        return ""
    if choices[0].get("finish_reason") == "content_filter":
        raise ModelError("the model provider declined this request")
    return (choices[0].get("delta") or {}).get("content") or ""
