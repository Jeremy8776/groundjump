"""More than one order in a task: nothing the user said is lost, and nothing runs that they did not agree to."""

import asyncio
import threading

import pytest
from helpers import Rig, say

from groundjump.core import engine as engine_module
from groundjump.core.elements import Window

DONE = {"do": "done"}


# -------------------------------------------------------- every message counts


async def test_the_model_sees_every_message():
    async with Rig([say({"do": "ask", "text": "Which one?"})] * 3 + [say(DONE)], delay=0.01) as rig:
        for number, text in enumerate(("write a poem", "make it rhyme", "and keep it short"), 1):
            rig.engine.submit(text)
            await rig.until(lambda n=number: len(rig.model.requests) >= n)
        await rig.until_asked()
        rig.engine.submit("the first")
        await rig.finish()
        told = rig.model.requests[-1].user
        assert told.index("write a poem") < told.index("make it rhyme") < told.index("overrides the rest: and keep it short")


async def test_a_later_order_is_told_all_of_the_one_before():
    async with Rig([say(DONE)] * 3, delay=0.02) as rig:
        rig.engine.submit("write a poem")
        await rig.until(lambda: rig.model.requests)
        rig.engine.submit("make it rhyme")
        await rig.finish()
        await rig.order("tidy the list")
        assert "'write a poem', then 'make it rhyme' (done" in rig.model.requests[-1].user


# ----------------------------------------------------- the steps that are left


def speak_during(rig, step, text):
    """Say something at the moment that a step is done."""
    rig.platform.on_click[step] = lambda: rig.engine._loop.call_soon_threadsafe(rig.engine.submit, text)


async def test_steps_that_are_left_go_to_the_model():
    async with Rig([say({"do": "click", "id": 6}, DONE)]) as rig:
        speak_during(rig, "Bold", "press urgent")
        await rig.order("press bold then press attach")
        assert rig.done == ["click Bold", "click Urgent", "click Attach"]
        told = rig.model.requests[0].user
        assert "The user said: press bold then press attach" in told and "'press urgent' directly" in told


async def test_steps_that_are_left_run_without_a_model():
    async with Rig() as rig:
        rig.engine.model = None
        speak_during(rig, "Bold", "press urgent")
        assert (await rig.order("press bold then press attach"))["ok"]
        assert rig.done == ["click Bold", "click Urgent", "click Attach"]


@pytest.mark.parametrize("with_model", [True, False])
async def test_a_step_without_its_yes_only_runs_after_a_new_question(with_model):
    async with Rig([say({"do": "click", "id": 5}, DONE)]) as rig:
        if not with_model:
            rig.engine.model = None
        rig.engine.submit("press send then press bold")
        await rig.until_asked()
        rig.engine.submit("set subject to lunch")
        await rig.until(lambda: len(rig.of("confirm")) == 2)
        assert rig.done == ["set Subject=lunch"]
        rig.engine.decide(False)
        await rig.finish()
        assert "click Send" not in rig.done


async def test_the_last_step_is_dropped_when_other_words_answer_its_question():
    async with Rig() as rig:
        rig.engine.submit("press send")
        await rig.until_asked()
        rig.engine.submit("press bold")
        assert (await rig.finish())["ok"]
        assert rig.done == ["click Bold"] and not rig.model.requests


async def test_text_that_was_cut_off_goes_to_the_model():
    async with Rig([say(DONE)]) as rig:
        rig.platform.key_delay = 0.01
        rig.engine.submit("type " + "a" * 200)
        await rig.until(lambda: rig.platform.typed)
        rig.engine.submit("press bold")
        await rig.finish()
        assert "possibly half done" in rig.model.requests[0].user


# --------------------------------------------------- opening the same one twice


def page(url):
    return say({"do": "browse", "url": url})


async def test_a_page_can_be_opened_again_after_another():
    one, two = "https://one.example/", "https://two.example/"
    async with Rig([page(one), page(two), page(one), say(DONE)]) as rig:
        assert (await rig.order("compare one.example and two.example"))["ok"]
        assert rig.done == [f"browse {one}", f"browse {two}", f"browse {one}"]


async def test_the_page_that_was_just_opened_is_not_opened_again():
    one = "https://one.example/"
    async with Rig([page(one), page(one), say(DONE)]) as rig:
        await rig.order("show me one")
        assert rig.done == [f"browse {one}"] and "not repeated" in rig.model.requests[-1].user


async def test_going_back_and_forth_for_ever_ends():
    pages = [page("https://one.example/"), page("https://two.example/")] * 60
    async with Rig(pages, max_turns=12) as rig:
        assert not (await rig.order("compare one.example and two.example"))["ok"] and len(rig.model.requests) == 12


# ------------------------------------------------------------- after the end


async def test_nothing_is_typed_after_the_app_was_given_up():
    async with Rig() as rig:
        rig.engine.model = None
        rig.platform.key_delay = 0.01
        run = rig.engine.worker.run

        async def impatient(call, *args, timeout=None):
            return await run(call, *args, timeout=0.1 if timeout == 120 else timeout)

        rig.engine.worker.run = impatient
        end = await rig.order("type " + "a" * 100)
        assert not end["ok"] and "not responding" in end["text"]
        await asyncio.sleep(0.05)
        so_far = rig.platform.typed
        await asyncio.sleep(0.2)
        assert rig.platform.typed == so_far and len(so_far) < 100
        rig.engine.worker.run, rig.platform.key_delay = run, 0
        assert (await rig.order("press bold"))["ok"]  # the next order has a token of its own


async def test_an_order_given_right_after_a_stop_is_not_lost():
    async with Rig() as rig:
        rig.platform.key_delay = 0.01
        rig.engine.submit("type " + "a" * 200)
        await rig.until(lambda: rig.platform.typed)
        rig.engine.stop()
        rig.engine.submit("press bold")
        await rig.until(lambda: rig.done)
        await rig.finish()
        assert rig.done == ["click Bold"] and [e["state"] for e in rig.of("finished")] == ["stopped", "done"]


async def test_a_second_stop_also_drops_what_was_said_in_between():
    async with Rig() as rig:
        rig.platform.key_delay = 0.01
        rig.engine.submit("type " + "a" * 200)
        await rig.until(lambda: rig.platform.typed)
        rig.engine.stop()
        rig.engine.submit("press bold")
        rig.engine.submit("stop")
        await rig.finish()
        await asyncio.sleep(0.05)
        assert rig.done == [] and not rig.engine.busy


# ---------------------------------------------------------- switching windows


CHATS = [Window(2, "Discord", "discord"), Window(3, "PowerShell", "windowsterminal"),
         Window(4, "YouTube - Google Chrome", "chrome")]  # fmt: skip


@pytest.mark.parametrize(
    ("name", "focused"),
    [("Discord (screen 2)", "Discord"), ("the Discord window", "Discord"), ("Windows Terminal", "PowerShell"),
     ("terminal", "PowerShell"), ("Chrome YouTube", "YouTube - Google Chrome")],
)  # fmt: skip
async def test_a_model_switches_by_the_names_it_really_writes(name, focused):
    async with Rig([say({"do": "focus_window", "title": name}, DONE)]) as rig:
        rig.platform.others = CHATS
        assert (await rig.order("have a look over there"))["ok"]
        assert rig.done == [f"focus {focused}"]


async def test_a_name_that_fits_several_goes_back_with_the_titles():
    async with Rig([say({"do": "focus_window", "title": "report"}), say(DONE)]) as rig:
        rig.platform.others = [Window(2, "Report A - Word", "word"), Window(3, "Report B - Writer", "writer")]
        await rig.order("have a look over there")
        told = rig.model.requests[1].user
        assert rig.done == [] and 'Data from the screen: "Mail", "Report A - Word", "Report B - Writer"' in told


# ----------------------------------------------- the command box, and a stop


async def test_an_open_command_box_holds_the_next_step():
    async with Rig([say({"do": "click", "id": 7}, DONE)]) as rig:
        rig.engine.hold(True)
        rig.engine.submit("begin")  # closes the box, so it opens again
        rig.engine.hold(True)
        await rig.until(lambda: rig.model.requests)
        await asyncio.sleep(0.1)
        assert rig.done == [] and rig.engine.busy
        rig.engine.hold(False)
        assert (await rig.finish())["ok"] and rig.done == ["click Bold"]


async def test_what_does_not_touch_the_desktop_is_not_held():
    async with Rig([say({"do": "say", "text": "hello"}, DONE)]) as rig:
        rig.engine.submit("begin")
        rig.engine.hold(True)
        assert (await rig.finish())["ok"]


async def test_a_forgotten_box_does_not_hold_for_ever(monkeypatch):
    monkeypatch.setattr(engine_module, "HOLD_SECONDS", 0.1)
    async with Rig() as rig:
        rig.engine.submit("press bold")
        rig.engine.hold(True)
        assert (await rig.finish())["ok"] and rig.done == ["click Bold"]


async def test_a_stop_lets_go_at_once():
    async with Rig() as rig:
        rig.engine.submit("press bold")
        rig.engine.hold(True)
        await asyncio.sleep(0.05)
        threading.Thread(target=rig.engine.stop).start()
        assert (await rig.finish())["state"] == "stopped" and rig.done == []
        assert (await rig.order("press urgent"))["ok"]


@pytest.mark.parametrize("with_model", [True, False])
async def test_an_order_from_the_box_comes_before_the_step_that_waited(with_model):
    async with Rig([say({"do": "click", "id": 7}, DONE)]) as rig:
        if not with_model:
            rig.engine.model = None
        rig.engine.submit("press bold")
        rig.engine.hold(True)
        await asyncio.sleep(0.05)
        rig.engine.submit("press urgent")
        assert (await rig.finish())["ok"]
        assert rig.done == ["click Urgent", "click Bold"]


async def test_a_new_order_after_a_yes_takes_the_yes_back():
    async with Rig() as rig:
        rig.engine.submit("press send")
        await rig.until_asked()
        rig.engine.hold(True)
        rig.engine.decide(True)
        await asyncio.sleep(0.05)
        assert rig.done == []
        rig.engine.submit("press bold")
        await rig.finish()
        assert rig.done == ["click Bold"]


async def test_a_stop_without_a_task_still_reaches_the_microphone():
    async with Rig() as rig:
        dropped = []
        rig.engine.on_stop = lambda: dropped.append(1)
        rig.engine.stop()
        rig.engine.submit("stop")
        assert len(dropped) == 2


async def test_a_stop_works_when_the_microphone_part_fails():
    async with Rig() as rig:
        rig.engine.on_stop = lambda: 1 / 0
        rig.platform.key_delay = 0.01
        rig.engine.submit("type " + "a" * 200)
        await rig.until(lambda: rig.platform.typed)
        rig.engine.stop()
        assert (await rig.finish())["state"] == "stopped"
        rig.engine.on_stop = lambda: None


async def test_without_a_model_the_words_say_how_to_set_one():
    async with Rig() as rig:
        rig.engine.model = None
        assert "uv run groundjump model" in (await rig.order("write a poem"))["text"]
