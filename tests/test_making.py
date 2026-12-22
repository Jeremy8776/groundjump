"""Work with several parts, such as a presentation: it is planned, and "done" halfway is questioned."""

import pytest
from helpers import Rig, say

from groundjump.core.actions import ActionError, parse_action
from groundjump.core.making import is_work
from groundjump.platform.mock import MockPlatform, field

ORDER = "make a presentation about bees"
DONE = {"do": "done"}


@pytest.mark.parametrize("order", [
    "Make a presentation about bees.", "can you create a 5 slide deck on sales", "build me a pitch deck", "write a short report on bees",
    "open PowerPoint and make a new presentation about tea", "make two slides about sales", "I need a slideshow for Monday",
    "I want to make a deck", "I want you to build a report",
])  # fmt: skip
def test_orders_for_work(order):
    assert is_work([order])


@pytest.mark.parametrize("order", [
    "make the slides bigger", "open a blank presentation", "create a blank presentation", "open my report", "make this presentation blue",
    "make a slide and share it", "write a poem", "close the presentation", "make a copy of the report", "do my slides look good",
    "I want to close all presentations", "I need to print two reports", "do you see any slides here", "make sure all slides are numbered",
])  # fmt: skip
def test_other_orders(order):
    assert not is_work([order])


async def test_the_plan_is_shown_in_every_turn_and_done_waits_for_all_parts():
    replies = [
        say({"do": "plan", "steps": ["Title: Bees", "What bees eat"]}, {"do": "set", "id": 2, "text": "Bees"}, {"do": "tick", "step": 1}, DONE),
        say({"do": "set", "id": 3, "text": "Nectar"}, {"do": "tick", "step": 2}, DONE),
        say(DONE),
    ]
    async with Rig(replies) as rig:
        assert (await rig.order(ORDER))["state"] == "done"
        first, second, _ = (r.user for r in rig.model.requests)
        assert 'First write a "plan"' in first and "6 to 8 slides" in first
        assert "1. [x] Title: Bees" in second and "2. [ ] What bees eat" in second and "Go on with part 2. It needs a slide of its own" in second
        assert "done -> not yet" in second and len(rig.done) == 2
        assert "1 of 2 parts made." in [e["text"] for e in rig.of("say")]


async def test_a_start_without_a_plan_is_questioned_once():
    async with Rig([say({"do": "set", "id": 2, "text": "Bees"}, DONE), say(DONE)]) as rig:
        assert (await rig.order(ORDER))["state"] == "done"
        assert len(rig.model.requests) == 2 and "without a plan" in rig.model.requests[1].user


async def test_a_model_that_insists_or_cannot_is_believed():
    plan = say({"do": "plan", "steps": ["a", "b"]}, DONE)
    async with Rig([plan, say({"do": "done", "text": "PowerPoint is not installed"})]) as rig:
        result = await rig.order(ORDER)
        assert result["state"] == "done" and "not installed" in result["text"] and len(rig.model.requests) == 2
    async with Rig([say({"do": "done", "text": "I cannot"})]) as rig:  # nothing was made, so there is nothing to question
        await rig.order(ORDER)
        assert len(rig.model.requests) == 1


async def test_a_part_is_not_ticked_before_anything_was_done():
    async with Rig([say({"do": "plan", "steps": ["a", "b"]}, {"do": "tick", "step": 1}), say({"do": "tick", "step": 9}), say(DONE), say(DONE)]) as rig:
        await rig.order(ORDER)
        assert "nothing was done since" in rig.model.requests[1].user and "1. [ ] a" in rig.model.requests[1].user
        assert "no such part" in rig.model.requests[2].user


async def test_an_empty_placeholder_holds_a_tick_back_once():
    platform = MockPlatform([field("Click to add title"), field("Click to add text")], title="Deck - PowerPoint", app="writer")
    replies = [
        say({"do": "plan", "steps": ["a"]}, {"do": "set", "id": 1, "text": "Bees"}, {"do": "tick", "step": 1}),
        say({"do": "set", "id": 2, "text": "Nectar"}, {"do": "tick", "step": 1}, DONE), say(DONE),
    ]  # fmt: skip
    async with Rig(replies, platform=platform) as rig:
        await rig.order(ORDER)
        second, third = (r.user for r in rig.model.requests[1:])
        assert 'still empty on the screen: "Click to add text"' in second and "1. [ ] a" in second
        assert "1. [x] a" in third and "look at the screen first" in third  # and "done" waited until it had seen that


async def test_a_new_plan_keeps_the_ticks_of_parts_that_stay():
    replies = [
        say({"do": "plan", "steps": ["a", "b", "c"]}, {"do": "set", "id": 2, "text": "x"}, {"do": "tick", "step": 1}),
        say({"do": "plan", "steps": ["a", "c"]}), say(DONE), say(DONE),
    ]  # fmt: skip
    async with Rig(replies) as rig:
        await rig.order(ORDER)
        assert "1. [x] a\n2. [ ] c" in rig.model.requests[2].user


async def test_work_done_before_a_new_plan_still_counts():
    replies = [
        say({"do": "plan", "steps": ["a", "b"]}, {"do": "set", "id": 2, "text": "x"}),
        say({"do": "plan", "steps": ["a", "c"]}, {"do": "tick", "step": 1}), say(DONE), say(DONE),
    ]  # fmt: skip
    async with Rig(replies) as rig:
        await rig.order(ORDER)
        assert "1. [x] a\n2. [ ] c" in rig.model.requests[2].user


@pytest.mark.parametrize("filled", [True, False])
async def test_a_part_filled_in_before_a_stop_can_be_ticked_after_it(filled):
    steps = [{"do": "set", "id": 2, "text": "x"}] if filled else []
    replies = [
        say({"do": "plan", "steps": ["a", "b"]}, *steps, {"do": "ask", "text": "Which colour?"}),
        say({"do": "tick", "step": 1}), say(DONE), say(DONE),
    ]  # fmt: skip
    async with Rig(replies) as rig:
        rig.engine.submit(ORDER)
        await rig.until(lambda: rig.engine.waiting_for == "question")
        rig.engine.stop()
        await rig.finish()
        await rig.order("continue")
        assert ("1. [x] a" in rig.model.requests[2].user) is filled


async def test_other_orders_hear_nothing_about_plans():
    async with Rig([say({"do": "set", "id": 2, "text": "Hi"}, DONE)]) as rig:
        await rig.order("write hi as the subject of this mail")
        assert len(rig.model.requests) == 1 and "plan" not in rig.model.requests[0].user


async def test_a_long_plan_gets_more_turns():
    waits = [say({"do": "click", "id": n % 2 + 6}) for n in range(9)]
    async with Rig([say({"do": "plan", "steps": ["a"]}), *waits, say(DONE), say(DONE)], max_turns=4) as rig:
        result = await rig.order(ORDER)
        assert len(rig.model.requests) > 5, result


@pytest.mark.parametrize("steps", ["a, b", [], [""], [{"title": "a"}], ["a"] * 41, None])
def test_a_plan_is_a_list_of_texts(steps):
    with pytest.raises(ActionError):
        parse_action({"do": "plan", "steps": steps})
