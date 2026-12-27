"""Claude through the user's own subscription, against a pretend `claude` program."""

import asyncio
import json
import os
import sys
import time

import pytest

from groundjump.models import choice
from groundjump.models.base import ModelError, Picture, ReplyCut, Request
from groundjump.models.claude_code import HURRY, ClaudeCode, clean_environment

PRETEND = r"""
import json, os, pathlib, sys, time
here = pathlib.Path(__file__).parent
mode = (here / "mode").read_text()
if sys.argv[1] == "auth":
    print({"key": '{"loggedIn":true,"authMethod":"api_key"}', "out": '{"loggedIn":false}', "broken": "?"}.get(
        mode, '{"loggedIn":true,"authMethod":"claude.ai"}'))
    sys.exit()
args = sys.argv[1:]
system = pathlib.Path(args[args.index("--system-prompt-file") + 1]).read_text(encoding="utf-8")
def out(**data): print(json.dumps(data), flush=True)
def text(t): out(type="stream_event", event={"type": "content_block_delta", "delta": {"type": "text_delta", "text": t}})
for line in sys.stdin:
  if json.loads(line)["message"]["content"][0].get("text") == "/clear":
    if mode != "noclear":
        out(type="conversation_reset")
    out(type="result", subtype="success", is_error=False, result="")
    continue
  seen = {"args": args, "system": system, "message": json.loads(line), "pid": os.getpid(),
        "keys": [k for k in os.environ if k.startswith("ANTHROPIC")]}
  with (here / "seen").open("a") as f:
    f.write(json.dumps(seen) + "\n")
  out(type="system", subtype="init")
  if mode == "limit":
    out(type="result", subtype="success", is_error=True, result="You have reached your limit")
    sys.exit()
  if mode == "long":
    text('{"do":"paint","path":"M0 0')
    out(type="stream_event", event={"type": "message_delta", "delta": {"stop_reason": "max_tokens"}})
    text("a second reply behind the first")
  if mode == "once" and not (here / "died").exists():
    (here / "died").write_text("")
    sys.exit(1)
  if mode == "dies":
    sys.exit(1)
  text("a")
  if mode == "pause":
    time.sleep(0.2)  # a short gap: the rest of the reply arrives while the order is being stopped
  if mode == "slow":
    time.sleep(30)
  text("b")
  out(type="result", subtype="success", is_error=False, result="ab")
"""


@pytest.fixture
def claude(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "must-not-be-used")
    (tmp_path / "claude.py").write_text(PRETEND)

    def make(mode="fine"):
        (tmp_path / "mode").write_text(mode)
        return ClaudeCode(program=[sys.executable, str(tmp_path / "claude.py")])

    make.seen = lambda: [json.loads(line) for line in (tmp_path / "seen").read_text().splitlines()]
    return make


async def collect(model, system="SYSTEM £"):
    return "".join([t async for t in model.stream(Request(system, "USER", Picture(b"jpeg", 10, 10)))])


async def test_the_process_is_kept_and_has_no_tools_or_keys(claude):
    model = claude()
    await model.expect("SYSTEM £")
    assert await collect(model) == "ab" and await collect(model) == "ab"
    assert await collect(model, "OTHER") == "ab"
    await model.close()
    first, second, third = claude.seen()
    assert first["system"] == "SYSTEM £" + HURRY and third["system"] == "OTHER" + HURRY and first["pid"] == second["pid"] != third["pid"]
    assert first["keys"] == []
    assert first["args"][first["args"].index("--tools") + 1] == "" and "--safe-mode" in first["args"]
    picture, text = first["message"]["message"]["content"]
    assert picture["source"]["media_type"] == "image/jpeg" and text["text"] == "USER"


async def test_a_conversation_that_cannot_be_cleared_is_never_used_again(claude):
    model = claude("noclear")
    assert await collect(model) == "ab" and await collect(model) == "ab"
    await model.close()
    first, second = claude.seen()
    assert first["pid"] != second["pid"]


async def test_a_reply_over_the_limit_ends_there(claude):
    model, got = claude("long"), []
    with pytest.raises(ReplyCut):
        async for text in model.stream(Request("S", "U")):
            got.append(text)
    await model.close()
    assert got == ['{"do":"paint","path":"M0 0']
    assert clean_environment({})["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == str(Request("", "").max_tokens)


async def test_a_process_that_died_while_waiting_is_replaced_once(claude):
    model = claude("once")
    assert await collect(model) == "ab"
    await model.close()
    assert len(claude.seen()) == 2


async def test_an_order_during_the_start_does_not_start_a_second_process(claude):
    model = claude()
    started, start = [], model._open
    model._open = lambda system: started.append(system) or start(system)
    _, text = await asyncio.gather(model.expect("SYSTEM £"), collect(model))
    await model.close()
    assert text == "ab" and len(started) == 1


async def test_stopping_ends_the_process_and_the_next_order_works(claude):
    model = claude("slow")
    stream = model.stream(Request("S", "U"))
    assert await anext(stream) == "a"
    async with asyncio.timeout(0.2):  # the user does not wait for the clean-up
        await stream.aclose()
    await model._tidied()
    assert model._spare and model._spare.returncode is None
    await model.close()
    assert model._spare is None


async def test_a_stopped_order_keeps_the_one_process_for_the_next(claude):
    model = claude("pause")
    stream = model.stream(Request("S", "U"))
    assert await anext(stream) == "a"
    await stream.aclose()  # the rest of this reply is read and cleared, so the process is kept
    await model._tidied()
    assert model._spare and model._spare.returncode is None
    assert await collect(model, "S") == "ab"
    await model.close()
    first, second = claude.seen()
    assert first["pid"] == second["pid"]


@pytest.mark.parametrize(
    ("mode", "words"),
    [("key", "API key"), ("out", "not signed in"), ("broken", "could not check"), ("limit", "reached your limit"), ("dies", "without an answer")],
)  # fmt: skip
async def test_problems_are_explained(claude, mode, words):
    model = claude(mode)
    with pytest.raises(ModelError, match=words):
        await collect(model)
    await model.close()


def test_the_environment_has_no_keys_and_nothing_from_another_session():
    given = {"PATH": "p", "ANTHROPIC_API_KEY": "k", "CLAUDECODE": "1", "CLAUDE_CODE_OAUTH_TOKEN": "t"}
    kept = clean_environment(given)
    assert kept["PATH"] == "p" and kept["CLAUDE_CODE_OAUTH_TOKEN"] == "t"
    assert "ANTHROPIC_API_KEY" not in kept and "CLAUDECODE" not in kept


def test_picking_a_model(tmp_path):
    found = [choice.Offer("ollama:a", "here"), choice.Offer("claude:haiku", "subscription")]
    assert choice.pick("2", found) == "claude:haiku" and choice.pick("vllm:x", found) == "vllm:x"
    with pytest.raises(ModelError, match="not in the list"):
        choice.pick("7", found)
    assert "* 2. claude:haiku" in choice.listing(found, "claude:haiku")
    choice.remember("claude:haiku", tmp_path / "x" / "m.txt")
    assert choice.remembered(tmp_path / "x" / "m.txt") == "claude:haiku"


@pytest.mark.skipif(sys.platform != "win32", reason="npm installs a .cmd file on Windows only")
async def test_stopping_the_program_that_npm_installed_ends_it_and_does_not_hang(claude, tmp_path):
    claude("slow")
    (tmp_path / "claude.cmd").write_text(f'@echo off\r\n"{sys.executable}" "%~dp0claude.py" %*\r\n')
    model = ClaudeCode(program=[str(tmp_path / "claude.cmd")])
    model._signed_in = True
    stream = model.stream(Request("S", "USER"))
    assert await anext(stream) == "a"
    started = time.monotonic()
    await stream.aclose()
    await model._tidied()
    await model.close()
    assert time.monotonic() - started < 8
    with pytest.raises(OSError):  # the program below the .cmd is gone as well
        os.kill(claude.seen()[0]["pid"], 0)
