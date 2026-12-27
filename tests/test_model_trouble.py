"""Servers that are busy, wrong, late or strict, and what the user gets to hear. No network and no key is used."""

import asyncio
import json
import time

import httpx
import pytest
from helpers import Rig, say
from test_models import ASK, Server, chunk, claude, claude_events, collect, lines, sse

from groundjump.models import http, registry
from groundjump.models.base import ModelCaps, ModelError, ReplyCut, Request
from groundjump.models.gemini import Gemini
from groundjump.models.ollama import Ollama
from groundjump.models.openai_compat import PRESETS, OpenAICompatible

BUSY = (503, {"error": {"message": "The model is overloaded"}})
GOOD_GEMINI = sse({"candidates": [{"content": {"parts": [{"text": "a"}]}}]})


def openai(server, preset="openai", **more):
    return OpenAICompatible(PRESETS[preset], "m", key="k", client=server.client, **more)


@pytest.fixture
def waits(monkeypatch):
    """The waits between tries, without waiting."""
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(http.asyncio, "sleep", sleep)
    return slept


# ---------------------------------------------------------------- busy servers


async def test_a_busy_server_is_asked_again_up_to_twice(waits):
    server = Server(BUSY, BUSY, sse(chunk("a")))
    assert await collect(openai(server)) == "a" and len(server.calls) == 3
    assert 1 <= waits[0] <= 1.25 and 2 <= waits[1] <= 2.5
    server = Server(BUSY, BUSY, BUSY, BUSY)
    with pytest.raises(ModelError, match="overloaded"):
        await collect(openai(server))
    assert len(server.calls) == 3
    in_stream = sse({"error": {"code": 503, "message": "The model is overloaded", "status": "UNAVAILABLE"}})
    server = Server(BUSY, in_stream, GOOD_GEMINI)
    assert await collect(Gemini("m", key="k", client=server.client)) == "a" and len(server.calls) == 3


async def test_nothing_is_asked_again_once_text_has_arrived(waits):
    server = Server(sse(chunk("a"), {"error": {"code": 503, "message": "overloaded"}}), sse(chunk("b")))
    got = []
    with pytest.raises(ModelError, match="overloaded"):
        async for text in openai(server).stream(ASK):
            got.append(text)
    assert got == ["a"] and len(server.calls) == 1 and waits == []


@pytest.mark.parametrize(("status", "error"), [
    (429, {"message": "You exceeded your current quota", "type": "insufficient_quota"}),
    (429, {"message": "Limit reached", "code": "project_spend_limit_exceeded"}),
    (429, {"message": "Daily quota", "details": [{"violations": [{"quotaId": "GenerateRequestsPerDayPerProject"}]}]}),
    (400, {"message": "bad"}), (401, {"message": "bad"}),
])  # fmt: skip
async def test_used_up_credit_and_real_mistakes_are_not_asked_again(waits, status, error):
    server = Server((status, {"error": error}))
    with pytest.raises(ModelError):
        await collect(openai(server))
    assert len(server.calls) == 1 and waits == []


async def test_a_local_server_is_not_asked_again(waits):
    server = Server(BUSY)
    with pytest.raises(ModelError):
        await collect(openai(server, "lmstudio"))
    assert waits == []


async def test_the_wait_that_a_server_asks_for_is_kept_unless_it_is_long(waits):
    def model(headers, body=""):
        replies = [httpx.Response(429, headers=headers, text=body), httpx.Response(200, text=sse(chunk("a"))[1])]
        client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: replies.pop(0)))
        return OpenAICompatible(PRESETS["openai"], "m", key="k", client=client)

    assert await collect(model({"retry-after": "3"})) == "a"
    assert await collect(model({"retry-after-ms": "250"})) == "a"
    assert await collect(model({}, '{"error": {"message": "x", "details": [{"retryDelay": "4.5s"}]}}')) == "a"
    assert waits == [3, 0.25, 4.5]
    for headers in ({"retry-after": "60"}, {"x-should-retry": "false"}):
        with pytest.raises(ModelError, match="too many"):
            await collect(model(headers))


async def test_a_stop_ends_the_wait_at_once():
    server = Server(BUSY, sse(chunk("a")))
    task = asyncio.create_task(collect(openai(server)))
    while not server.calls:
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    started = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert time.monotonic() - started < 0.5 and len(server.calls) == 1


# --------------------------------------------------------- wrong addresses, errors


@pytest.mark.parametrize("reply", [
    (200, {"error": "Unexpected endpoint or method. (POST /chat/completions)"}), (200, "<html>Hello</html>"), (200, ""),
    (301, ""), (404, "404 page not found"), (404, {"detail": "Not Found"}),
])  # fmt: skip
async def test_a_wrong_address_is_reported_at_the_start(reply):
    async with Rig() as rig:
        rig.engine.model = openai(Server(reply), "lmstudio")
        with pytest.raises(ModelError, match="It usually ends in /v1"):
            await rig.engine.warm_up()


async def test_a_reply_without_a_word_in_it_is_still_a_reply():
    assert await collect(openai(Server(sse()), "lmstudio")) == ""


async def test_a_refusal_shows_the_reason_and_never_the_key():
    key = "sk-abcdefghijk"
    server = Server((403, {"error": {"message": f"Country not supported for {key}"}}), (403, ""))
    model = OpenAICompatible(PRESETS["openai"], "m", key=key, client=server.client)
    with pytest.raises(ModelError, match="Country not supported") as told:
        await collect(model)
    assert key not in str(told.value) and "rejected" not in str(told.value)
    with pytest.raises(ModelError, match="rejected the API key"):
        await collect(model)


async def test_claude_errors_inside_a_reply_say_what_happened():
    start = claude_events().split("event: content_block_stop")[0]

    def broken(kind, message):
        return start + f'event: error\ndata: {json.dumps({"type": "error", "error": {"type": kind, "message": message}})}\n\n'

    for body, status, words in (
        (broken("overloaded_error", "Overloaded"), 200, "overloaded. Try again"),
        (json.dumps({"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}), 529, "overloaded. Try again"),
        (broken("api_error", "Internal server error"), 200, "in the middle: Internal server error"),
    ):
        with pytest.raises(ModelError, match=words) as told:
            await collect(claude("claude-haiku-5-5", body, status)[0])
        assert "HTTP 200" not in str(told.value)


# -------------------------------------------------------------- room for thinking


async def test_thinking_gets_room_beside_the_reply():
    async def limit(model, server):
        await collect(model)
        body = server.calls[0][1]
        return body.get("max_completion_tokens") or body.get("max_tokens") or body["generationConfig"]["maxOutputTokens"]

    for effort, room in (("", 6000), ("none", 0), ("high", 25_000)):
        server = Server(sse(chunk("a")))
        assert await limit(openai(server, effort=effort), server) == 2048 + room
    for effort, room in (("", 6000), ("high", 25_000)):
        server = Server(GOOD_GEMINI)
        assert await limit(Gemini("m", key="k", thinking=effort, client=server.client), server) == 2048 + room
    server = Server(sse(chunk("a")))
    assert await limit(openai(server, "vllm"), server) == 2048  # no effort asked for
    server = Server(sse(chunk("a")))
    await collect(openai(server, "vllm", effort="low"), Request("S", "U", max_tokens=1))
    assert server.calls[0][1]["max_tokens"] == 1  # the warm-up


async def test_a_server_that_refuses_the_larger_limit_gets_the_old_one():
    no = (400, {"error": {"message": "max_tokens is too large: 8048. This model's maximum context length is 8192"}})
    server = Server(no, sse(chunk("a")), sse(chunk("b")), no)
    model = openai(server, "vllm", effort="low")
    assert await collect(model) + await collect(model) == "ab"
    assert [body["max_tokens"] for _, body in server.calls] == [8048, 2048, 2048]
    with pytest.raises(ModelError, match="too large"):
        await collect(model)


CREDIT = (402, {"error": {"message": "This request requires more credits, or fewer max_tokens. You can only afford 5000", "code": 402}})
SIZE = (413, {"error": {"message": "Request too large on tokens per minute (TPM): Limit 6000, Requested 8048"}})
MINUTE = (429, {"error": {"message": "Request too large for m on tokens per min (TPM): Limit 6000, Requested 8048", "code": "rate_limit_exceeded"}})


@pytest.mark.parametrize("no", [CREDIT, SIZE, MINUTE, sse(CREDIT[1])])
async def test_a_limit_that_the_account_cannot_afford_is_lowered_once(waits, no):
    server = Server(no, sse(chunk("a")), sse(chunk("b")))
    model = openai(server)
    assert await collect(model) + await collect(model) == "ab"
    assert [body["max_completion_tokens"] for _, body in server.calls] == [8048, 2048, 2048] and waits == []
    server = Server(no, GOOD_GEMINI, GOOD_GEMINI)
    model = Gemini("m", key="k", client=server.client)
    assert await collect(model) + await collect(model) == "aa"
    assert [body["generationConfig"]["maxOutputTokens"] for _, body in server.calls] == [8048, 2048, 2048]


@pytest.mark.parametrize("no", [CREDIT, SIZE, MINUTE])
async def test_when_the_lower_limit_does_not_help_the_first_reason_is_told_and_nothing_is_remembered(waits, no):
    server = Server(no, no, sse(chunk("a")))
    model = openai(server)
    with pytest.raises(ModelError, match="credit|too large"):
        await collect(model)
    assert len(server.calls) == 2 and waits == []
    assert await collect(model) == "a" and server.calls[2][1]["max_completion_tokens"] == 8048  # there is credit again
    server = Server(no)
    with pytest.raises(ModelError):
        await collect(openai(server, effort="none"))  # the limit was not raised, so there is nothing to lower
    assert len(server.calls) == 1


async def test_a_limit_used_up_by_thinking_is_one_call_and_a_clear_answer():
    async with Rig() as rig:
        calls = []

        async def only_thinks(request):
            calls.append(request)
            raise ReplyCut
            yield

        rig.model.stream = only_thinks
        ended = await rig.order("tidy my notes")
        assert len(calls) == 1 and not ended["ok"] and "--effort" in ended["text"]


# ---------------------------------------------------------------- Claude's settings


@pytest.mark.parametrize(("name", "effort", "thinking", "limit", "fallback"), [
    ("claude-haiku-5-5", "low", "disabled", 2048, False), ("claude-haiku-5-5", "max", None, 2048 + 25_000, False),
    ("claude-sonnet-5-5", "high", "between_tools", 2048, True), ("claude-sonnet-5-5", "xhigh", None, 2048 + 25_000, True),
    ("claude-opus-5-6", "low", None, 2048 + 6000, True), ("claude-sonnet-5-6", "low", None, 2048 + 6000, True),
    ("claude-haiku-4-5", None, None, 2048, False), ("claude-haiku-4-5-20251001", None, None, 2048, False),
])  # fmt: skip
async def test_each_claude_only_gets_what_it_accepts(name, effort, thinking, limit, fallback):
    model, calls = claude(name, claude_events())
    model.effort = effort or "low"
    assert await collect(model) == "ab"
    body = calls[0][1]
    assert (body.get("thinking") or {}).get("type") == thinking and body["max_tokens"] == limit
    assert (body.get("output_config") or {}).get("effort") == effort and ("fallbacks" in body) == fallback


def test_anthropic_without_a_model_is_the_fastest_and_a_named_one_is_kept(monkeypatch):
    monkeypatch.setattr(registry, "get_key", lambda name: ("k", ""))
    assert registry.create_model("anthropic").model == "claude-haiku-5-5"
    assert registry.create_model("anthropic:claude-opus-5-5").model == "claude-opus-5-5"


# ------------------------------------------------------------------- a late Ollama


class Late(Server):
    """Ollama that is started after Groundjump."""

    running = False

    def __call__(self, request):
        if not self.running:
            raise httpx.ConnectError("refused")
        return super().__call__(request)


ABOUT = (200, {"capabilities": ["completion", "tools", "vision", "thinking"]})


async def test_an_ollama_that_starts_later_is_asked_what_it_can_do():
    server = Late(ABOUT, lines(say({"do": "done", "text": "Ready"})))
    async with Rig() as rig:
        model = rig.engine.model = Ollama("m", client=server.client)
        with pytest.raises(ModelError, match="not running"):
            await rig.engine.warm_up()
        assert model.caps.remote is None and not model.caps.vision
        assert "Is it running" in (await rig.order("tidy my notes"))["text"]
        assert model.caps.remote is None  # private text stays hidden
        server.running = True
        rig.engine.eyes.learns = False
        assert (await rig.order("tidy my papers"))["text"] == "Ready"
        assert model.caps == ModelCaps(vision=True, tools=True, remote=False) and server.calls[1][1]["think"] is False


async def test_while_it_is_unknown_where_it_runs_private_text_stays_hidden():
    model = Ollama("m", client=Server((500, {}), ABOUT).client)
    await model.ready()
    assert model.caps.remote is None
    await model.ready()
    assert model.caps.remote is False
    await model.ready()  # known now, so nothing is asked
