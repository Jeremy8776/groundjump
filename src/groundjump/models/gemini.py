"""Gemini through streamGenerateContent.

Docs checked 15/12/2026: aistudio.google.com/api-reference/generate-content and /docs/thinking.
The key goes in a header, never in the URL, because URLs end up in logs. Thinking can only be
lowered, and the lowest level depends on the model, so a refused level is dropped once.
"""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from contextlib import aclosing
from typing import Any

import httpx

from .base import LARGE, Model, ModelCaps, ModelError, ReplyCut, Request, with_thinking
from .http import RETRIES, BadRequest, events, new_client

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3.5-flash-lite"


class Gemini(Model):
    def __init__(
        self,
        model: str,
        *,
        key: str,
        base_url: str = BASE_URL,
        thinking: str = "",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.model = model
        self.name = f"Gemini {model}"
        self.caps = ModelCaps(vision=True, tools=True, paid=True, remote=True, coordinates="norm1000", points=True, **LARGE)
        self.base = base_url.rstrip("/")
        self._key = key
        self._client = client or new_client()
        self._levels = [thinking] if thinking else ["minimal", "low"]

    def _body(self, request: Request) -> dict[str, Any]:
        parts: list[dict[str, Any]] = []
        if request.picture:
            data = base64.b64encode(request.picture.data).decode()
            parts.append({"inlineData": {"mimeType": request.picture.media_type, "data": data}})
        parts.append({"text": request.user})
        config: dict[str, Any] = {"maxOutputTokens": with_thinking(request, self._levels[0] if self._levels else "")}
        if self._levels:
            config["thinkingConfig"] = {"thinkingLevel": self._levels[0].upper()}
        return {
            "systemInstruction": {"parts": [{"text": request.system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": config,
        }

    async def stream(self, request: Request) -> AsyncIterator[str]:
        url = f"{self.base}/models/{self.model}:streamGenerateContent?alt=sse"
        while True:
            try:
                async with aclosing(events(
                    self._client, url, {"x-goog-api-key": self._key}, self._body(request), "Gemini", retries=RETRIES
                )) as reply:  # fmt: skip
                    async for event in reply:
                        for text in _texts(event):
                            yield text
                        if (event.get("candidates") or [{}])[0].get("finishReason") == "MAX_TOKENS":
                            raise ReplyCut
                return
            except BadRequest as exc:
                if not self._levels or "think" not in str(exc).casefold():
                    raise
                self._levels.pop(0)

    async def close(self) -> None:
        await self._client.aclose()


def _texts(event: dict[str, Any]) -> list[str]:
    if error := event.get("error"):
        raise ModelError(f"Gemini: {error.get('message') if isinstance(error, dict) else error}")
    if reason := (event.get("promptFeedback") or {}).get("blockReason"):
        raise ModelError(f"Gemini declined this request ({reason})")
    candidates = event.get("candidates") or []
    if not candidates:
        return []
    if candidates[0].get("finishReason") in {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"}:
        raise ModelError("Gemini declined this request")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return [p["text"] for p in parts if p.get("text") and not p.get("thought")]
