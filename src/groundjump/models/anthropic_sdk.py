"""Claude through the official Anthropic SDK.

Claude points at pictures in absolute pixels of the image it receives, so pictures are sent
small enough that the API never resizes them. How far thinking can be turned down depends on
the model. The larger models use the server-side fallback, so a false-positive refusal is
retried on another Claude model instead of ending the task.
"""

from __future__ import annotations

import base64
import contextlib
from collections.abc import AsyncIterator
from typing import Any

import anthropic

from .base import Model, ModelCaps, ModelError, ReplyCut, Request

DEFAULT_MODEL = "claude-opus-5-5"
_NO_THINKING = {"claude-haiku-5-5": "disabled", "claude-sonnet-5-5": "between_tools"}
_FALLBACK = ("claude-opus-5", "claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2")
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class Claude(Model):
    def __init__(self, model: str, *, key: str = "", base_url: str = "", effort: str = "low") -> None:
        self.model = model
        self.name = f"Claude {model}"
        self.caps = ModelCaps(vision=True, tools=True, paid=True, remote=True, coordinates="pixels", points=True, max_image_edge=1568, max_image_tokens=1568)
        self.effort = effort
        options: dict[str, Any] = {"max_retries": 1}
        if key:
            options["api_key"] = key
        if base_url:
            options["base_url"] = base_url
        self._client = anthropic.AsyncAnthropic(**options)

    def _arguments(self, request: Request) -> dict[str, Any]:
        content: list[dict[str, Any]] = []
        if request.picture:
            data = base64.b64encode(request.picture.data).decode()
            source = {"type": "base64", "media_type": request.picture.media_type, "data": data}
            content.append({"type": "image", "source": source})
        content.append({"type": "text", "text": request.user})
        arguments: dict[str, Any] = {
            "model": self.model,
            # Thinking counts towards the limit on models where it cannot be turned off.
            "max_tokens": request.max_tokens if self.model in _NO_THINKING else request.max_tokens + 6000,
            "system": [{"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": content}],
            "output_config": {"effort": self.effort},
        }
        if mode := _NO_THINKING.get(self.model):
            arguments["thinking"] = {"type": mode}
        return arguments

    async def stream(self, request: Request) -> AsyncIterator[str]:
        arguments = self._arguments(request)
        if self.model in _FALLBACK:
            opened = self._client.beta.messages.stream(**arguments, betas=[_FALLBACK_BETA], fallbacks="default")
        else:
            opened = self._client.messages.stream(**arguments)
        try:
            async with opened as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
            if final.stop_reason == "refusal":
                raise ModelError("Claude declined this request")
            if final.stop_reason == "max_tokens":
                raise ReplyCut
        except anthropic.AuthenticationError as exc:
            raise ModelError("Anthropic rejected the API key or sign-in") from exc
        except anthropic.NotFoundError as exc:
            raise ModelError(f"Anthropic does not know the model {self.model}") from exc
        except anthropic.RateLimitError as exc:
            raise ModelError("Anthropic says too many requests. Wait a moment and try again") from exc
        except anthropic.APIStatusError as exc:
            raise ModelError(f"Anthropic failed with HTTP {exc.status_code}: {exc.message[:200]}") from exc
        except anthropic.APIConnectionError as exc:
            raise ModelError("could not connect to Anthropic") from exc
        except anthropic.AnthropicError as exc:  # for example, no key and no sign-in
            raise ModelError(f"Anthropic is not set up: {str(exc)[:200]}") from exc

    async def expect(self, system: str) -> None:
        """Open the connection before the first order. Counting tokens is free and writes nothing to
        the cache (token-counting docs), so this costs nothing. A failure waits for the first order to report it."""
        with contextlib.suppress(anthropic.AnthropicError):
            await self._client.messages.count_tokens(
                model=self.model, system=system, messages=[{"role": "user", "content": "wait"}]
            )

    async def close(self) -> None:
        await self._client.close()
