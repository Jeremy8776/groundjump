"""Claude through the official Anthropic SDK.

Claude points at pictures in absolute pixels of the image it receives, so pictures are sent
small enough that the API never resizes them. How far thinking can be turned down depends on
the model and on the effort. The larger models use the server-side fallback, so a false-positive refusal is
retried on another Claude model instead of ending the task.

Docs checked 27/12/2026: platform.claude.com/docs (models overview, effort, thinking configuration, server-side fallback, errors).
A setting that a model does not know is refused with HTTP 400, so each is only sent where it is listed.
"""

from __future__ import annotations

import base64
import contextlib
from collections.abc import AsyncIterator
from typing import Any

import anthropic

from .base import Model, ModelCaps, ModelError, ReplyCut, Request, with_thinking

DEFAULT_MODEL = "claude-haiku-5-5"  # the fastest
# Accepted up to effort high. Above that these models always think. Opus and the 5.6 models do so at any effort
_NO_THINKING = {"claude-haiku-5-5": "disabled", "claude-sonnet-5-5": "between_tools"}
_FALLBACK = ("claude-opus-5", "claude-opus-5-5", "claude-sonnet-5-5", "claude-fable-5-1", "claude-fable-5-2", "claude-opus-5-6", "claude-sonnet-5-6")
_NO_EFFORT = "claude-haiku-4-5"  # also with a date behind it. It does not think unless asked to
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
        mode = _NO_THINKING.get(self.model) if self.effort not in {"xhigh", "max"} else None
        no_effort = self.model.startswith(_NO_EFFORT)
        arguments: dict[str, Any] = {
            "model": self.model,
            "max_tokens": request.max_tokens if mode or no_effort else with_thinking(request, self.effort),
            "system": [{"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": content}],
        }
        if not no_effort:
            arguments["output_config"] = {"effort": self.effort}
        if mode:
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
            raise ModelError(_explain(exc)) from exc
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


def _explain(exc: anthropic.APIStatusError) -> str:
    """An error may also come inside a reply that began well, and then its HTTP status is 200."""
    error = exc.body.get("error") if isinstance(exc.body, dict) else None
    error = error if isinstance(error, dict) else {}
    if exc.status_code == 529 or error.get("type") == "overloaded_error":
        return "Claude is overloaded. Try again in a moment"
    said = str(error.get("message") or exc.message)[:200]
    return f"Anthropic failed with HTTP {exc.status_code}: {said}" if exc.status_code >= 400 else f"Anthropic stopped in the middle: {said}"
