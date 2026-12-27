"""Every adapter against a local pretend server. No network and no key is used."""

import base64
import json

import anthropic
import httpx
import httpx2
import pytest

from groundjump.models import ollama, registry
from groundjump.models.anthropic_sdk import Claude
from groundjump.models.base import ModelError, Picture, ReplyCut, Request
from groundjump.models.gemini import Gemini
from groundjump.models.http import KEEP_ALIVE_SECONDS, new_client
from groundjump.models.ollama import Ollama
from groundjump.models.openai_compat import PRESETS, OpenAICompatible

ASK = Request("SYSTEM", "USER", Picture(b"jpeg", 100, 50))
PIXELS = base64.b64encode(b"jpeg").decode()


class Server:
    """Answers with each reply in turn and remembers what it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, request):
        self.calls.append((request, json.loads(request.content or b"{}")))
        status, body = self.replies.pop(0)
        return httpx.Response(status, text=body if isinstance(body, str) else json.dumps(body))

    @property
    def client(self):
        return httpx.AsyncClient(transport=httpx.MockTransport(self))


def sse(*events):
    return 200, "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"


async def collect(model, request=ASK):
    return "".join([text async for text in model.stream(request)])


# ------------------------------------------------------------------- OpenAI


def chunk(text):
    return {"choices": [{"delta": {"content": text}}]}


async def test_a_reply_cut_at_the_limit_is_not_taken_for_a_whole_one():
    last = {"choices": [{"delta": {}, "finish_reason": "length"}]}
    gemini = {"candidates": [{"content": {"parts": [{"text": "a"}]}, "finishReason": "MAX_TOKENS"}]}
    ollama = json.dumps({"message": {"content": "a"}}) + "\n" + json.dumps({"done": True, "done_reason": "length"})
    for model in (
        OpenAICompatible(PRESETS["openai"], "m", key="k", client=Server(sse(chunk("a"), last)).client),
        Gemini("m", key="k", client=Server(sse(gemini)).client),
        Ollama("m", client=Server((200, ollama)).client),
    ):
        got = []
        with pytest.raises(ReplyCut):
            async for text in model.stream(ASK):
                got.append(text)
        assert got == ["a"], model


async def test_openai_request_and_reply():
    server = Server(sse(chunk("a"), {"choices": []}, chunk("b")))
    model = OpenAICompatible(PRESETS["openai"], "m", key="k", client=server.client)
    assert await collect(model) == "ab"
    request, body = server.calls[0]
    assert request.headers["authorization"] == "Bearer k"
    assert body["max_completion_tokens"] == 2048 + 6000 and "max_tokens" not in body and "temperature" not in body
    assert body["messages"][1]["content"][0]["image_url"]["url"] == f"data:image/jpeg;base64,{PIXELS}"


async def test_a_refused_optional_field_is_dropped_and_remembered():
    no = (400, {"error": {"message": "Unsupported parameter: reasoning_effort"}})
    server = Server(no, sse(chunk("a")), sse(chunk("b")))
    model = OpenAICompatible(PRESETS["openai"], "m", key="k", client=server.client)
    assert await collect(model) + await collect(model) == "ab"
    assert ["reasoning_effort" in body for _, body in server.calls] == [True, False, False]


@pytest.mark.parametrize(
    ("status", "words"), [(401, "rejected the API key"), (404, "does not know"), (429, "too many"), (500, "HTTP 500")]
)
async def test_errors_are_explained(status, words):
    server = Server((status, {"error": {"message": "nope"}}))
    with pytest.raises(ModelError, match=words):
        await collect(OpenAICompatible(PRESETS["lmstudio"], "m", client=server.client))


async def test_a_server_that_is_not_running():
    def refuse(request):
        raise httpx.ConnectError("no")

    client = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    with pytest.raises(ModelError, match="Is it running"):
        await collect(OpenAICompatible(PRESETS["vllm"], "m", client=client))


# ------------------------------------------------------------------- Ollama


def lines(*texts):
    return 200, "\n".join(json.dumps({"message": {"content": t}}) for t in texts) + "\n" + json.dumps({"done": True})


async def test_ollama_small_context_no_thinking_and_declared_abilities():
    server = Server((200, {"capabilities": ["completion", "tools", "vision", "thinking"]}), lines("a", "b"))
    model = Ollama("m", client=server.client)
    await model.prepare()
    assert model.caps.vision and not model.caps.paid
    assert await collect(model) == "ab"
    body = server.calls[1][1]
    assert body["options"]["num_ctx"] == ollama.CONTEXT and body["think"] is False
    assert body["messages"][1]["images"] == [PIXELS]


async def test_ollama_says_whether_the_model_is_in_memory():
    running = (200, {"models": [{"name": "gemma4:latest", "model": "gemma4:latest"}]})
    assert await Ollama("gemma4", client=Server(running).client).loaded() is True
    assert await Ollama("gemma4:26b", client=Server(running).client).loaded() is False
    assert await Ollama("gemma4", client=Server((500, {})).client).loaded() is None


async def test_ollama_missing_model():
    with pytest.raises(ModelError, match="ollama list"):
        await Ollama("m", client=Server((404, {})).client).prepare()


def entry(name, size, *abilities):
    return {"name": name, "size": size * 1e9, "capabilities": ["completion", *abilities]}


def test_choosing_a_local_model():
    models = [
        entry("small", 9, "tools", "vision"), entry("good", 17, "tools", "vision"), entry("huge", 60, "tools", "vision"),
        entry("blind", 18, "tools"), entry("embed", 1),
    ]  # fmt: skip
    assert ollama.choose(models, int(24e9)) == "good"
    assert ollama.choose(models, 0) == "small"
    assert ollama.choose([models[3]], int(24e9)) == "blind"
    assert ollama.choose([models[4]], int(24e9)) == ""


async def test_a_paid_model_is_never_chosen_by_itself(monkeypatch):
    async def none():
        return []

    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setattr(registry, "list_models", none)
    assert await registry.pick_local_model() == ""


# ------------------------------------------------------------------- Gemini


async def test_gemini_request_reply_and_thinking_level():
    refused = (400, {"error": {"message": "Thinking level MINIMAL is not supported"}})
    good = sse(
        {"candidates": [{"content": {"parts": [{"text": "hidden", "thought": True}, {"text": "a"}]}}]},
        {"candidates": [{"content": {"parts": [{"text": "b"}]}, "finishReason": "STOP"}]},
    )
    server = Server(refused, good)
    assert await collect(Gemini("m", key="secret", client=server.client)) == "ab"
    request, body = server.calls[1]
    assert "secret" not in str(request.url) and request.headers["x-goog-api-key"] == "secret"
    assert body["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}
    assert body["contents"][0]["parts"][0]["inlineData"]["data"] == PIXELS


async def test_gemini_refusal():
    server = Server(sse({"promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(ModelError, match="declined"):
        await collect(Gemini("m", key="k", client=server.client))


# ------------------------------------------------------------------- Claude


def claude_events(stop="end_turn"):
    usage = {"input_tokens": 1, "output_tokens": 1}
    message = {
        "id": "x", "type": "message", "role": "assistant", "model": "m", "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": usage,
    }  # fmt: skip
    events = [
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ab"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": usage},
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


def claude(model, body, status=200):
    calls = []

    def answer(request):
        calls.append((request, json.loads(request.content)))
        return httpx2.Response(status, text=body, headers={"content-type": "text/event-stream"})

    made = Claude(model, key="k")
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    made._client = anthropic.AsyncAnthropic(api_key="k", http_client=client, max_retries=0)
    return made, calls


async def test_claude_opus_uses_the_fallback_and_leaves_thinking_alone():
    model, calls = claude("claude-opus-5-5", claude_events())
    assert await collect(model) == "ab"
    request, body = calls[0]
    assert body["fallbacks"] == "default" and "server-side-fallback" in request.headers["anthropic-beta"]
    assert "thinking" not in body and body["output_config"] == {"effort": "low"}
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}


async def test_claude_haiku_turns_thinking_off():
    model, calls = claude("claude-haiku-5-5", claude_events())
    assert await collect(model) == "ab"
    assert calls[0][1]["thinking"] == {"type": "disabled"} and "fallbacks" not in calls[0][1]


async def test_claude_refusal_and_bad_key():
    with pytest.raises(ModelError, match="declined"):
        await collect(claude("claude-haiku-5-5", claude_events("refusal"))[0])
    with pytest.raises(ModelError, match="rejected"):
        await collect(claude("claude-haiku-5-5", "{}", 401)[0])


# ----------------------------------------------------------------- registry


def test_specs(monkeypatch):
    monkeypatch.setattr(registry, "get_key", lambda name: ("", ""))
    assert registry.create_model("ollama:gemma4:26b").model == "gemma4:26b"
    assert registry.create_model("custom:m", base_url="http://x/v1/").base == "http://x/v1"
    for bad, words in [("nope:m", "unknown"), ("ollama", "which model"), ("custom:m", "base-url"), ("openai", "no API key")]:
        with pytest.raises(ModelError, match=words):
            registry.create_model(bad)


# ------------------------------------------------------------ connections


def test_connections_stay_open_between_orders():
    client = new_client()
    assert client._transport._pool._keepalive_expiry == KEEP_ALIVE_SECONDS > 5  # httpx's own default is 5 seconds


async def test_claude_expect_warms_the_connection_with_a_free_count_and_no_order():
    sent = []

    def answer(request):
        sent.append((request.url.path, json.loads(request.content)))
        return httpx2.Response(200, text=json.dumps({"input_tokens": 5}), headers={"content-type": "application/json"})

    def claude_with(handler):
        made = Claude("claude-haiku-5-5", key="k")
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
        made._client = anthropic.AsyncAnthropic(api_key="k", http_client=http, max_retries=0)
        return made

    await claude_with(answer).expect("SYSTEM")
    assert [path for path, _ in sent] == ["/v1/messages/count_tokens"]
    assert sent[0][1]["system"] == "SYSTEM" and sent[0][1]["model"] == "claude-haiku-5-5"
    # A refused key must not stop Groundjump here: the first order reports it.
    await claude_with(lambda request: httpx2.Response(401, text="{}")).expect("SYSTEM")


class Endless(httpx.AsyncByteStream):
    """A reply that is still arriving. Records whether the client closed it."""

    def __init__(self, first: bytes):
        self.first, self.closed = first, False

    async def __aiter__(self):
        yield self.first

    async def aclose(self):
        self.closed = True


async def test_closing_a_reply_early_closes_its_response():
    cases = [
        (OpenAICompatible(PRESETS["openai"], "m", key="k"), f"data: {json.dumps(chunk('a'))}\n\n".encode()),
        (Gemini("m", key="k"), f"data: {json.dumps({'candidates': [{'content': {'parts': [{'text': 'a'}]}}]})}\n\n".encode()),
        (Ollama("m"), (json.dumps({"message": {"content": "a"}}) + "\n").encode()),
    ]
    for model, first in cases:
        body = Endless(first)
        model._client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request, body=body: httpx.Response(200, stream=body)))
        stream = model.stream(ASK)
        assert await anext(stream) == "a"
        await stream.aclose()
        assert body.closed, model.name
        await model.close()
