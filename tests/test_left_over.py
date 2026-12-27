"""In which order simple orders run, and what is left of one that was stopped or put off."""

import asyncio
import time

import pytest
from helpers import Rig, say

from groundjump.platform.base import PlatformError
from groundjump.platform.mock import MockPlatform, button

DONE = {"do": "done"}


def calculator(*, look_s=0.0):
    platform = MockPlatform([button(name) for name in ("1", "2", "3", "Plus", "Send")], title="Calculator", app="calc")
    look = platform.snapshot

    def slowly():
        time.sleep(look_s)
        return look()

    platform.snapshot = slowly
    return platform


def rig_for(with_model, replies=(), **more):
    rig = Rig([*replies, *[say(DONE)] * 4], platform=calculator(**more), settle_change_ms=200, settle_limit_ms=400)
    if not with_model:
        rig.engine.model = None
    return rig


# ------------------------------------------------ one right after the other


@pytest.mark.parametrize("with_model", [True, False])
@pytest.mark.parametrize("gap", [0, 0.02, 0.05, 0.12])
async def test_orders_given_quickly_run_as_they_were_given(with_model, gap):
    async with rig_for(with_model, look_s=0.05) as rig:
        for order in ("press 1", "press 2", "press 3"):
            rig.engine.submit(order)
            await asyncio.sleep(gap)
        await rig.until(lambda: not rig.engine.busy)
        assert rig.done == ["click 1", "click 2", "click 3"] and not rig.model.requests


async def test_the_second_order_may_come_while_the_first_one_begins():
    async with rig_for(True) as rig:
        steady = rig.engine.settler.steady

        async def meanwhile(task, look):
            snap = await steady(task, look)
            if len(task.orders) == 0:
                asyncio.get_running_loop().call_soon(rig.engine.submit, "press 2")
            return snap

        rig.engine.settler.steady = meanwhile
        rig.engine.submit("press 1")
        await rig.until(lambda: not rig.engine.busy)
        assert rig.done == ["click 1", "click 2"] and not rig.model.requests


async def test_a_question_is_not_lost_to_an_order_that_came_before_it():
    async with rig_for(True, look_s=0.05) as rig:
        rig.engine.submit("press send")
        rig.engine.submit("press 1")
        await rig.until_asked()
        rig.engine.decide(True)
        await rig.finish()
        assert rig.done == ["click Send", "click 1"]


@pytest.mark.parametrize("yes", ["yes", "yes and don't ask again"])
async def test_an_order_right_after_a_yes_takes_the_yes_back(yes):
    async with rig_for(True) as rig:
        rig.engine.submit("press send")
        await rig.until_asked()
        rig.engine.submit(yes)
        rig.engine.submit("press 2")
        assert (await rig.finish())["ok"]
        assert rig.done == ["click 2"] and len(rig.of("confirm")) == 1


async def test_orders_given_after_a_stop_keep_their_order():
    async with rig_for(True, [say({"do": "type", "text": "x" * 500})]) as rig:
        rig.platform.key_delay = 0.01
        rig.engine.submit("write a poem")
        await rig.until(lambda: rig.platform.typed)
        rig.engine.stop()
        rig.engine.submit("press 1")
        rig.engine.submit("press 2")
        await rig.until(lambda: not rig.engine.busy)
        assert rig.done[-2:] == ["click 1", "click 2"]


# ------------------------------------------------------ stopped in the middle


async def stop_after(rig, order, step):
    """A stop while the screen settles after this step, or while the command box holds the next one."""
    rig.platform.on_click[step] = lambda: rig.engine.hold(True)
    rig.engine.submit(order)
    await rig.until(lambda: f"click {step}" in rig.done)
    await asyncio.sleep(0.05)
    rig.platform.on_click.clear()
    rig.engine.stop()
    assert (await rig.finish())["state"] == "stopped"


@pytest.mark.parametrize("order", ["press plus then press 1 then press 2", "press plus, 1 and 2"])
async def test_continue_does_not_repeat_what_was_done(order):
    async with rig_for(True) as rig:
        await stop_after(rig, order, "Plus")
        assert rig.done == ["click Plus"]
        await rig.order("continue")
        assert rig.done == ["click Plus", "click 1", "click 2"] and not rig.model.requests


async def test_continue_presses_only_the_times_that_are_left():
    async with rig_for(True) as rig:
        rig.platform.on_click["Plus"] = lambda: len(rig.done) == 2 and rig.engine._loop.call_soon_threadsafe(rig.engine.stop)
        rig.engine.submit("press plus four times")
        await rig.finish()
        done = len(rig.done)
        assert 2 <= done < 4
        rig.platform.on_click.clear()
        await rig.order("continue")
        # the press during which the stop came may or may not count
        assert 4 <= len(rig.done) <= 5 and not rig.model.requests


@pytest.mark.parametrize(("order", "presses"), [
    ("press plus four times", ["click Plus"] * 4),
    ("press plus, 1 and 2", ["click Plus", "click 1", "click 2"]),
])  # fmt: skip
async def test_a_step_may_hear_of_the_stop_before_the_task_does(order, presses):
    """`stop` sets the flag that steps look at first, and cancels the task a moment later."""
    async with rig_for(True) as rig:
        rig.platform.on_click["Plus"] = lambda: rig.engine.task.stop_token.cancel()
        rig.engine.submit(order)
        assert (await rig.finish())["state"] == "stopped"
        assert rig.done == ["click Plus"] and not rig.model.requests
        rig.platform.on_click.clear()
        await rig.order("continue")
        assert rig.done == presses and not rig.model.requests


# ------------------------------------------------------------------ put off


async def interrupted(rig, order, after, new):
    rig.platform.on_click[after] = lambda: rig.engine.hold(True)
    rig.engine.submit(order)
    await rig.until(lambda: f"click {after}" in rig.done)
    await asyncio.sleep(0.05)
    rig.platform.on_click.clear()
    rig.engine.submit(new)


@pytest.mark.parametrize("order", ["press 1, 2 and 3", "press 1 then press 2 then press 3"])
async def test_what_is_left_comes_after_the_new_order_and_nothing_twice(order):
    async with rig_for(False) as rig:
        await interrupted(rig, order, "1", "scroll down")
        end = await rig.finish()
        assert end["ok"] and rig.done == ["click 1", "scroll down 4", "click 2", "click 3"]


async def test_a_no_to_the_new_order_does_not_end_the_one_before():
    async with rig_for(False) as rig:
        await interrupted(rig, "press 1 then press 2 then press 3", "1", "press send")
        await rig.until_asked()
        rig.engine.decide(False)
        await rig.finish()
        assert rig.done == ["click 1", "click 2", "click 3"]


async def test_a_no_to_the_new_order_leaves_the_rest_to_the_model():
    async with rig_for(True, [say({"do": "click", "id": 2}, DONE)]) as rig:
        await interrupted(rig, "press 1 then press 2", "1", "press send")
        await rig.until_asked()
        rig.engine.decide(False)
        await rig.finish()
        assert rig.done == ["click 1", "click 2"] and "press 1 then press 2" in rig.model.requests[0].user


async def test_a_no_to_a_step_ends_its_own_order():
    async with rig_for(False) as rig:
        rig.engine.submit("press 1 then press send then press 2")
        await rig.until_asked()
        rig.engine.decide(False)
        assert (await rig.finish())["text"] == "OK, I left it."
        assert rig.done == ["click 1"]


async def test_a_failure_without_a_model_is_told_in_plain_words():
    async with rig_for(False) as rig:

        def fails(*_):
            raise PlatformError("the button did not react")

        rig.platform.click = fails
        end = await rig.order("press 1")
        assert end["state"] == "error" and "press 1" in end["text"] and "did not react" in end["text"]
        assert "{" not in end["text"] and "->" not in end["text"]


async def test_a_finished_step_is_not_repeated_after_an_earlier_trouble():
    """A step that works sets the count of troubles to 0, which is not a new trouble."""
    replies = [say({"do": "click", "id": 99}), say({"do": "wait", "ms": 60_000})]
    async with rig_for(True, replies) as rig:
        rig.engine.submit("book a table")
        await rig.until(lambda: len(rig.model.requests) == 2)
        assert rig.engine.task.troubles
        rig.engine.submit("press plus then press 1")
        await rig.until(lambda: rig.done)
        await asyncio.sleep(0.05)
        rig.engine.stop()
        await rig.finish()
        await rig.order("continue")
        assert rig.done.count("click Plus") == 1 and "click 1" in rig.done


async def test_an_order_that_fails_without_a_model_does_not_take_the_next_one_with_it():
    async with rig_for(False) as rig:

        def fails():
            raise PlatformError("the button did not react")

        rig.platform.on_click["1"] = fails
        rig.engine.submit("press 1")
        rig.engine.submit("press 2")
        await rig.finish()
        assert rig.done[-1] == "click 2" and any("did not react" in e["text"] for e in rig.of("say"))


async def test_each_of_three_quick_orders_waits_for_the_screen():
    async with Rig(platform=calculator(), settle_change_ms=200, settle_limit_ms=1500, settle_step_ms=60) as rig:
        rig.engine.model = None
        loop = asyncio.get_running_loop()

        def builds_up():
            for n in range(1, 9):
                part = button("Finish" if n == 8 else f"part {n}")
                loop.call_soon_threadsafe(loop.call_later, 0.02 * n, rig.platform.add, part)

        rig.platform.on_click["1"] = builds_up
        for order in ("press 1", "press finish", "press 2"):
            rig.engine.submit(order)
        await rig.finish()
        assert rig.done == ["click 1", "click Finish", "click 2"]
