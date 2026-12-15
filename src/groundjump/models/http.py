"""Shared plumbing for the adapters that speak plain HTTP with server-sent events."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx

from .base import ModelError

# Connecting is quick or broken. Reading may wait on a local model that is still loading.
TIMEOUT = httpx.Timeout(connect=5, read=180, write=30, pool=5)


# httpx drops an idle connection after 5 seconds by default (python-httpx.org, resource limits), so the
# next order after a short pause paid for a new TCP and TLS handshake. Orders can come minutes apart.
# shortcut: the server may close an idle connection sooner than this, and then that order pays the handshake, upgrade if measured.
KEEP_ALIVE_SECONDS = 60.0
LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=KEEP_ALIVE_SECONDS)


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT, limits=LIMITS)


async def read_sse(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """Yield each `data:` payload as a dict. Stops at [DONE]."""
    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        if not data:
            continue
        try:
            event = json.loads(data)
        except ValueError as exc:
            raise ModelError("the model server sent a reply I could not read") from exc
        if isinstance(event, dict):
            yield event


class BadRequest(ModelError):
    """HTTP 400 or 422. Carries the body so the adapter can drop a field and retry."""


@asynccontextmanager
async def post_stream(client: httpx.AsyncClient, url: str, headers: dict[str, str], body: dict[str, Any], who: str):
    try:
        async with client.stream("POST", url, headers=headers, json=body) as response:
            if response.status_code >= 400:
                text = (await response.aread()).decode(errors="replace")
                raise explain(response.status_code, text, who)
            yield response
    except httpx.ConnectError as exc:
        raise ModelError(f"could not connect to {who} at {httpx.URL(url).host}. Is it running?") from exc
    except httpx.TimeoutException as exc:
        raise ModelError(f"{who} took too long to answer") from exc
    except httpx.HTTPError as exc:
        raise ModelError(f"the connection to {who} broke: {type(exc).__name__}") from exc


def explain(status: int, body: str, who: str) -> ModelError:
    detail = body[:300]
    try:
        parsed = json.loads(body)
        error = (parsed[0] if isinstance(parsed, list) else parsed).get("error", {})
        detail = error.get("message", detail) if isinstance(error, dict) else str(error)
    except (ValueError, AttributeError, IndexError, KeyError):
        pass
    if status in (401, 403):
        return ModelError(f"{who} rejected the API key (HTTP {status})")
    if status == 404:
        return ModelError(f"{who} does not know that model: {detail[:200]}")
    if status == 429:
        return ModelError(f"{who} says too many requests or no credit: {detail[:200]}")
    if status in (400, 422):
        return BadRequest(f"{who} refused the request: {detail[:300]}")
    return ModelError(f"{who} failed with HTTP {status}: {detail[:200]}")
