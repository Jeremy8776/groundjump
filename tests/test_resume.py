""""Continue" after a stop, and waiting for the user's own hands."""

import time

import pytest
from helpers import Rig, say

from groundjump.core import quiet
from groundjump.core.fastpath import is_resume

DONE = {"do": "done"}


async def stopped(rig: Rig) -> None:
    """An order that is stopped while it types, after it has filled in a field."""
    rig.platform.key_delay = 0.01
    rig.engine.submit("write to Andrew")
    await rig.until(lambda: len(rig.platform.typed) > 3)
    rig.engine.stop()
    assert (await rig.finish())["state"] == "stopped"
    rig.platform.key_delay = 0


WORK = say({"do": "set", "id": 1, "text": "Andrew"}, {"do": "type", "text": "x" * 500})


async def test_continue_goes_on_with_the_stopped_order():
    async with Rig([WORK, say({"do": "click", "id": 7}, DONE)]) as rig:
        await stopped(rig)
        assert rig.engine.knows("continue") and not rig.engine.knows("write a poem")
        assert (await rig.order("Continue, please."))["ok"]
        told = rig.model.requests[-1].user
        assert "The user said: write to Andrew" in told and "Older orders" not in told
        assert 'set", "id": 1' in told and "skip what is already done" in told
        assert rig.done[-1] == "click Bold" and not rig.engine.knows("continue")


async def test_other_orders_may_come_in_between():
    async with Rig([WORK, say(DONE)]) as rig:
        await stopped(rig)
        await rig.order("press bold")
        await rig.order("carry on")
        assert "The user said: write to Andrew" in rig.model.requests[-1].user


async def test_the_newest_stopped_order_is_the_one_that_goes_on():
    async with Rig([WORK]) as rig:
        await stopped(rig)
        rig.platform.key_delay = 0.01
        rig.engine.submit("press send then press bold")
        await rig.until_asked()
        rig.engine.stop()
        await rig.finish()
        rig.engine.submit("continue")
        assert "Send" in await rig.until_asked()  # asked anew
        rig.engine.decide(True)
        assert (await rig.finish())["ok"]
        assert rig.done[-2:] == ["click Send", "click Bold"] and len(rig.model.requests) == 1


async def test_try_again_after_a_failure_goes_on_with_that_order():
    async with Rig([say({"do": "wait", "ms": 1})] * 9 + [say(DONE)] * 9) as rig:
        assert not (await rig.order("fill in the form for Andrew"))["ok"]
        assert rig.engine.knows("try again")
        rig.model.requests.clear()
        await rig.order("try again")
        told = rig.model.requests[0].user
        assert "The user said: fill in the form for Andrew" in told and "Older orders" not in told
        assert "then it failed" in told and "Now the user says: try again" in told


@pytest.mark.parametrize("again", ["again", "Do that again.", "once more", "try again"])
async def test_again_repeats_a_simple_order(again):
    async with Rig() as rig:
        await rig.order("press bold")
        assert rig.engine.knows(again) and (await rig.order(again))["ok"]
        assert rig.done == ["click Bold"] * 2 and not rig.model.requests


async def test_again_repeats_an_order_for_the_model():
    async with Rig([say(DONE)] * 2) as rig:
        await rig.order("write a poem")
        await rig.order("again")
        told = rig.model.requests[1].user
        assert "The user said: write a poem" in told and "Older orders" not in told


async def test_again_asks_again():
    async with Rig() as rig:
        for order in ("press send", "again"):
            rig.engine.submit(order)
            await rig.until_asked()
            rig.engine.decide(True)
            await rig.finish()
        assert len(rig.of("confirm")) == 2 and rig.done == ["click Send"] * 2


async def test_again_with_nothing_before_is_an_ordinary_order():
    async with Rig([say(DONE)]) as rig:
        assert not rig.engine.knows("again")
        await rig.order("again")
        assert "The user said: again" in rig.model.requests[0].user


async def test_an_older_order_is_shown_with_how_it_ended():
    async with Rig([say({"do": "wait", "ms": 1})] * 9 + [say(DONE)] * 9) as rig:
        await rig.order("fill in the form")
        rig.model.requests.clear()
        await rig.order("write a poem")
        told = rig.model.requests[0].user
        assert "'fill in the form' (error" in told and "all finished" not in told


async def test_continue_with_nothing_to_continue_is_an_ordinary_order():
    async with Rig([say(DONE), say(DONE)]) as rig:
        await rig.order("write to Andrew")
        await rig.order("continue")
        assert "The user said: continue" in rig.model.requests[-1].user


async def test_a_yes_from_before_the_stop_does_not_count_again():
    send = say({"do": "click", "id": 5}, {"do": "type", "text": "x" * 500})
    async with Rig([send, send]) as rig:
        rig.platform.key_delay = 0.01
        for order in ("send it to Andrew", "continue"):
            rig.engine.submit(order)
            await rig.until_asked()
            rig.engine.decide(True)
            await rig.until(lambda: rig.platform.typed)
            rig.engine.stop()
            await rig.finish()
            rig.platform.typed = ""
        assert len(rig.of("confirm")) == 2 and "already said yes" in rig.of("confirm")[1]["text"]


@pytest.mark.parametrize("text", ["continue", "Carry on, please", "keep going", "resume", "okay go on", "finish the job", "continue where you left off"])
def test_words_for_going_on(text):
    assert is_resume(text)


@pytest.mark.parametrize("text", ["continue shopping", "press continue", "resume the video", "go on holiday", "finish", "carry on luggage"])
def test_words_for_something_else(text):
    assert not is_resume(text)


async def test_typing_waits_until_the_user_has_stopped_typing(monkeypatch):
    monkeypatch.setattr(quiet, "GRACE_S", 0.0)
    async with Rig([say({"do": "type", "text": "hello"}, DONE)]) as rig:
        rig.engine.submit("say hello")
        rig.platform.user_input = busy_until = time.monotonic() + 0.1
        await rig.finish()
        assert rig.platform.typed == "hello" and time.monotonic() >= busy_until + quiet.STILL_S


async def test_giving_the_order_is_not_a_reason_to_wait():
    async with Rig([say({"do": "type", "text": "hello"}, DONE)]) as rig:
        rig.platform.user_input = time.monotonic() + 0.05  # Enter is let go
        started = time.monotonic()
        await rig.order("say hello")
        assert rig.platform.typed == "hello" and time.monotonic() - started < quiet.STILL_S


async def test_clicks_through_accessibility_do_not_wait_and_endless_typing_is_reported(monkeypatch):
    monkeypatch.setattr(quiet, "PATIENCE_S", 0.05)
    async with Rig([say({"do": "click", "id": 7}), say({"do": "type", "text": "hello"}), say(DONE)]) as rig:
        rig.platform.last_input = lambda: time.monotonic() + 1
        await rig.order("bold, then hello")
        assert rig.done == ["click Bold"] and "using the keyboard" in rig.model.requests[-1].user


async def test_try_again_is_about_the_last_order_and_not_an_older_one_that_failed():
    async with Rig([WORK, say(DONE)]) as rig:
        await stopped(rig)
        await rig.order("press bold")
        for number in (2, 3):
            await rig.order("try again")
            assert rig.done.count("click Bold") == number and len(rig.model.requests) == 1
        await rig.order("continue")
        assert "The user said: write to Andrew" in rig.model.requests[-1].user
