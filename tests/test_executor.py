"""The executor lands every click on the thing the decision was made about, or on nothing."""

import asyncio
import threading
from dataclasses import replace

from helpers import Rig, say

from groundjump.core import reading
from groundjump.core.actions import Action
from groundjump.core.elements import Element, Rect
from groundjump.core.latency import Trace
from groundjump.core.task import Outcome, Task
from groundjump.platform.mock import MockPlatform, button, field


def rows(*names: str) -> MockPlatform:
    """A list with an "Open" button on each row, next to the row's own text."""
    parts = []
    for row, name in enumerate(names):
        y = 100 + 40 * row
        parts += [Element(0, "text", name, rect=Rect(20, y, 200, 30)), button("Open", rect=Rect(240, y, 60, 30))]
    return MockPlatform(parts, title="Invoices", app="books")


async def perform(platform: MockPlatform, actions, mutate=None):
    async with Rig(platform=platform) as rig:
        snap = platform.snapshot()
        if mutate:
            mutate(platform)
        task = Task(Trace())
        outcomes = [await rig.engine.executor.perform(task, action, snap) for action in actions]
        return task, outcomes


def swap_text(platform: MockPlatform, a: str, b: str) -> None:
    """The list shows other rows in the same places, as virtual lists that reuse their rows do."""
    names = {a: b, b: a}
    platform.elements = [replace(e, name=names.get(e.name, e.name)) for e in platform.elements]


async def test_buttons_with_the_same_name_in_different_rows_are_all_pressed():
    platform = rows("Invoice A", "Invoice B", "Invoice C")
    task, outcomes = await perform(platform, [Action("click", id=2), Action("click", id=4), Action("click", id=6)])
    assert outcomes == [Outcome.NEXT] * 3, task.history
    assert platform.done == ["click Open"] * 3


async def test_the_same_button_twice_on_an_unchanged_screen_is_still_refused():
    platform = rows("Invoice A", "Invoice B")
    task, outcomes = await perform(platform, [Action("click", id=2), Action("click", id=2)])
    assert outcomes == [Outcome.NEXT, Outcome.LOOK] and platform.done == ["click Open"]


async def test_a_reused_row_that_now_shows_another_item_is_not_pressed():
    platform = rows("Invoice A", "Invoice B")
    task, outcomes = await perform(platform, [Action("click", id=2)], lambda p: swap_text(p, "Invoice A", "Invoice B"))
    assert outcomes == [Outcome.LOOK] and platform.done == []
    assert "changed" in task.history[-1]


async def test_a_row_that_moved_with_its_button_is_still_the_same_row():
    platform = rows("Invoice A", "Invoice B")

    def move_first_row_down(p: MockPlatform) -> None:
        p.elements = [replace(e, rect=Rect(e.rect.x, e.rect.y + 400, e.rect.w, e.rect.h)) if e.id in {1, 2} else e for e in p.elements]

    task, outcomes = await perform(platform, [Action("click", id=2)], move_first_row_down)
    assert outcomes == [Outcome.NEXT] and platform.done == ["click Open"]


async def test_a_button_with_a_unique_name_needs_no_neighbours():
    platform = MockPlatform([button("Save"), Element(0, "text", "Draft")])
    task, outcomes = await perform(platform, [Action("click", id=1)], lambda p: p.change("Draft", name="Sent"))
    assert outcomes == [Outcome.NEXT]


async def test_a_value_is_not_read_before_the_app_has_answered_the_click_before_it():
    """Groundjump reads at once, and the app changes a moment later. The old value must not get into the history."""
    platform = MockPlatform([button("Roll"), field("Dice", value="1")])
    replies = [say({"do": "click", "id": 1}, {"do": "read", "id": 2}, {"do": "done"}), say({"do": "read", "id": 2}), say({"do": "done"})]
    async with Rig(replies, platform=platform) as rig:
        platform.on_click["Roll"] = lambda: threading.Timer(0.02, lambda: platform.change("Dice", value="6")).start()
        rig.engine.settler.change_ms = 500
        await rig.order("roll the dice and tell me what it shows")
        second, third = (r.user for r in rig.model.requests[1:])
        assert second.count("data from the screen") == 1 and 'on edit "Dice" -> data from the screen: "6"' in second
        assert third.count('data from the screen: "6"') == 2


async def test_a_dropped_request_leaves_no_old_reading_behind():
    platform = MockPlatform([field("Dice", value="1")])
    task = Task(Trace())
    task.touched, task.turns = True, 1
    assert reading.later(task, Action("read", id=1), platform.snapshot())
    task.turns = 2
    for value in ("2", "3"):  # the screen changed again, so the turn starts again
        platform.change("Dice", value=value)
        reading.report(task, platform.snapshot())
    assert len(task.history) == 1 and 'data from the screen: "3"' in task.history[0]
    task.turns, task.reported = 3, []
    reading.report(task, platform.snapshot())
    assert len(task.history) == 1


async def test_the_history_says_what_a_click_changed():
    goal = Element(0, "edit", "Target", value="Centre")
    platform = MockPlatform([button("Centre"), button("Next"), goal, Element(0, "text", "12:01"), field("Name", value="x")])

    def pressed() -> None:
        platform.change("Target", value="Top left")
        platform.change("Next", name="Finish")
        platform.change("12:01", name="12:02")
        platform.change("Name", value="y")

    platform.on_click["Centre"] = pressed
    async with Rig([say({"do": "click", "id": 1}), say({"do": "wait", "ms": 1}), say({"do": "done"})], platform=platform) as rig:
        await rig.order("play the game")
        line = '- after that the screen showed: button "Next" became "Finish", edit "Target" = "Top left" (before: "Centre")\n'
        _, second, third = (r.user for r in rig.model.requests)
        assert line in second and third.count("after that the screen showed") == 1


# ------------------------------------------------------------ twice by mistake


async def ordered(replies, platform=None):
    async with Rig([*replies, say({"do": "done"})], platform=platform) as rig:
        rig.engine.submit("send it")
        while rig.engine.busy:
            rig.engine.decide(True)
            await asyncio.sleep(0.001)
        return rig.done, len(rig.of("confirm")), rig.model.requests[-1].user


async def test_a_model_that_forgets_that_it_sent_does_not_send_twice():
    send = say({"do": "click", "id": 5})
    sent, asked, history = await ordered([say({"do": "set", "id": 2, "text": "Hi"}, {"do": "click", "id": 5}), send])
    assert sent == ["set Subject=Hi", "click Send"] and asked == 1 and "have just done exactly this" in history


async def test_sending_twice_on_purpose_still_works_and_asks_each_time():
    send = say({"do": "click", "id": 5})
    sent, asked, _ = await ordered([say({"do": "set", "id": 2, "text": "Hi"}, {"do": "click", "id": 5}), send, send])
    assert sent.count("click Send") == 2 and asked == 2


async def test_deleting_one_row_after_the_other_is_not_held_up():
    platform = MockPlatform([button("Delete", rect=Rect(0, 0, 50, 20)), *(Element(0, "listitem", f"Mail {n}") for n in range(3))])
    platform.on_click["Delete"] = lambda: platform.elements.pop()
    sent, asked, _ = await ordered([say({"do": "click", "id": 1})] * 3, platform)
    assert sent == ["click Delete"] * 3 and asked == 3


async def test_a_field_that_only_shows_something_says_so():
    platform = MockPlatform([button("Roll"), Element(0, "edit", "Dice", value="1"), field("Name")])
    async with Rig([say({"do": "set", "id": 2, "text": "6"}), say({"do": "done"})], platform=platform) as rig:
        await rig.order("make the dice show a six")
        first, second = (r.user for r in rig.model.requests)
        assert '2 edit "Dice" value="1" read-only' in first and first.count("read-only") == 1
        assert rig.done == [] and "is read-only: the app fills it in" in second


async def test_the_same_step_on_a_screen_that_came_back_is_allowed_once():
    platform = MockPlatform([button("Roll"), button("Back"), Element(0, "text", "start")])
    platform.on_click["Roll"] = lambda: platform.change("start", name="rolled")
    platform.on_click["Back"] = lambda: platform.change("rolled", name="start")
    roll, reset = say({"do": "click", "id": 1}), say({"do": "click", "id": 2})
    async with Rig([roll, reset, roll, reset, roll, say({"do": "done"})], platform=platform) as rig:
        await rig.order("play the game")
        assert rig.done == ["click Roll", "click Back"] * 2 and "already did exactly this" in rig.model.requests[-1].user
