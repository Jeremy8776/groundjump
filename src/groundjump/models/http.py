"""Shared plumbing for the adapters that speak plain HTTP with server-sent events.

A busy server gets another try, but only while nothing of the reply has arrived, so nothing is done twice, and never
when the credit or the quota of the day is used up. Waiting is an ordinary sleep, so a stop ends it at once.

Docs checked 27/12/2026: developers.openai.com/api/docs/guides/error-codes, aistudio.google.com/docs/api-errors.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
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


RETRIES = 2
LONGEST_WAIT = 10.0  # seconds. Asked to wait longer than this, it is better to tell the user
_BUSY = {429, 500, 502, 503, 504, "server_error", "rate_limit_exceeded"}  # an error inside a stream has words instead
# OpenAI's codes for used-up credit and limits, and Gemini's for the quota of the day
_USED_UP = re.compile(
    r"insufficient_quota|credit_balance_exhausted|spend_limit_exceeded|usage_limit_exceeded|\bquota_exceeded|PerDay"
)

# OpenAI's words for one request above the limit of a minute, which other servers use as well
_OVER = re.compile(r"request too large|must be reduced", re.I)


async def events(
    client: httpx.AsyncClient, url: str, headers: dict[str, str], body: dict[str, Any], who: str, *, retries: int = 0, hint: str = ""
) -> AsyncIterator[dict[str, Any]]:
    """Each event of the reply. `hint`: what to check when the address does not seem to be a model server.
    Use it with `aclosing`, so that leaving early ends the request."""
    for attempt in range(retries + 1):
        begun = False
        try:
            async with post_stream(client, url, headers, body, who, hint) as response, aclosing(read_sse(response, who, hint)) as reply:
                async for event in reply:
                    if not begun and (error := event.get("error")):
                        code = error.get("code") or error.get("type") if isinstance(error, dict) else ""
                        raise explain(code, json.dumps(event), who, hint=hint)
                    begun = True
                    yield event
            return
        except Busy as exc:
            if begun or attempt == retries or (exc.wait or 0) > LONGEST_WAIT:
                raise
            wait = 2**attempt * random.uniform(1, 1.25) if exc.wait is None else exc.wait
        await asyncio.sleep(wait)


async def read_sse(response: httpx.Response, who: str = "the model server", hint: str = "") -> AsyncIterator[dict[str, Any]]:
    """Yield each `data:` payload as a dict. Stops at [DONE]. A reply without any is an error, for example a web page."""
    empty, other = True, ""
    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            other += line if empty and len(other) < 2000 else ""
            continue
        empty = False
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
    if empty:
        said = _reason(other)
        raise ModelError(_with(f"{who} said: {said[:200]}" if said else f"{who} sent no reply that I can read", hint))


class BadRequest(ModelError):
    """HTTP 400 or 422. Carries the body so the adapter can drop a field and retry."""


class TooLarge(ModelError):
    """More than this account or server allows for one request. With a lower token limit it may pass."""


def lower_limit_may_pass(exc: ModelError) -> bool:
    """Was it the token limit in the request that was refused? Some count it as if all of it were used."""
    return isinstance(exc, TooLarge) or re.search(r"max\w*tokens|context", str(exc), re.I) is not None


class Busy(ModelError):
    """This may pass by itself. `wait`: how many seconds the server asked for."""

    wait: float | None = None


@asynccontextmanager
async def post_stream(client: httpx.AsyncClient, url: str, headers: dict[str, str], body: dict[str, Any], who: str, hint: str = ""):
    try:
        async with client.stream("POST", url, headers=headers, json=body) as response:
            if response.status_code >= 300:  # also a redirect, which is not followed because it would get the key
                text = (await response.aread()).decode(errors="replace")
                for secret in (value.removeprefix("Bearer ") for value in headers.values()):
                    text = text.replace(secret, "[key]") if len(secret) >= 8 else text
                raise explain(response.status_code, text, who, response.headers, hint)
            yield response
    except httpx.ConnectError as exc:
        raise ModelError(f"could not connect to {who} at {httpx.URL(url).host}. Is it running?") from exc
    except httpx.TimeoutException as exc:
        raise ModelError(f"{who} took too long to answer") from exc
    except httpx.HTTPError as exc:
        raise ModelError(f"the connection to {who} broke: {type(exc).__name__}") from exc


def explain(status: int | str, body: str, who: str, headers: httpx.Headers | None = None, hint: str = "") -> ModelError:
    """`status`: of the answer, or the code of an error that came inside a stream."""
    reason = _reason(body)
    detail = reason or body[:300]
    failed = f"failed with HTTP {status}" if isinstance(status, int) else "failed"
    if status == 413 or (status == 429 and _OVER.search(reason)):  # waiting would not help
        return TooLarge(f"{who} says the request is too large: {detail[:200]}")
    if status in _BUSY and not _USED_UP.search(body) and (headers or {}).get("x-should-retry") != "false":
        busy = Busy(f"{who} says too many requests: {detail[:200]}" if status == 429 else f"{who} {failed}: {detail[:200]}")
        busy.wait = _asked(body, headers)
        return busy
    if status == 401 or (status == 403 and not reason):
        return ModelError(f"{who} rejected the API key (HTTP {status})")
    if status == 403:
        return ModelError(f"{who} refused this request (HTTP 403): {detail[:200]}")
    if status == 404 and reason:
        return ModelError(f"{who} does not know that model: {detail[:200]}")
    if status == 404 or (isinstance(status, int) and status < 400):
        return ModelError(_with(f"{who} is not at this address (HTTP {status})", hint))
    if status == 402:
        return TooLarge(f"{who} says there is not enough credit: {detail[:200]}")
    if status == 429:
        return ModelError(f"{who} says too many requests or no credit: {detail[:200]}")
    if status in (400, 422):
        return BadRequest(f"{who} refused the request: {detail[:300]}")
    return ModelError(f"{who} {failed}: {detail[:200]}")


def _reason(body: str) -> str:
    """The server's own words, from the forms of error that are in use, or ""."""
    try:
        parsed = json.loads(body)
        parsed = parsed[0] if isinstance(parsed, list) else parsed
        error = parsed.get("error") or (parsed if parsed.get("object") == "error" else {})  # the second is an older vLLM
        return str(error.get("message") or "") if isinstance(error, dict) else str(error)
    except (ValueError, AttributeError, IndexError, KeyError):
        return ""


def _asked(body: str, headers: httpx.Headers | None) -> float | None:
    """How long the server says to wait: OpenAI in a header, Gemini in the body. A date is not read."""
    told = headers or {}
    delay = re.search(r'"retryDelay":\s*"([\d.]+)s"', body)
    for value, unit in ((told.get("retry-after-ms"), 1000), (told.get("retry-after"), 1), (delay and delay[1], 1)):
        try:
            return max(0.0, float(value) / unit)
        except (TypeError, ValueError):
            continue
    return None


def _with(text: str, hint: str) -> str:
    return f"{text.rstrip('.')}. {hint}" if hint else text
