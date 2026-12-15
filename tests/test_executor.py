"""The executor lands every click on the thing the decision was made about, or on nothing."""

import threading
from dataclasses import replace

from helpers import Rig, say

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
        assert "data from the screen" not in second and 'value="6"' in second
        assert 'data from the screen: "6"' in third
