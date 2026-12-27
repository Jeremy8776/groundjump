"""Reflexes: many presses from one action, each one read, checked and seen to work."""

import os
import threading
import time
from dataclasses import replace

import pytest
from helpers import Rig

from groundjump.core import evidence, reflex
from groundjump.core.actions import Action, ActionError, parse_action
from groundjump.core.elements import Element, Rect, Snapshot, Window
from groundjump.core.latency import Trace
from groundjump.core.task import Outcome, Task
from groundjump.platform.mock import MockPlatform, button


@pytest.fixture(autouse=True)
def short_patience(monkeypatch):
    monkeypatch.setattr(reflex, "QUIET_S", 0.15)
    monkeypatch.setattr(reflex, "HOLD_S", 0.05)


def wizard(pages: int = 4, platform: MockPlatform | None = None) -> MockPlatform:
    """Next goes to the next page, and on the last page it says Finish."""
    p = platform or MockPlatform([])
    p.window = Window(1, "Setup", "setup", rect=p.window.rect)
    for element in (Element(0, "text", "Page 1"), button("Back"), button("Next"), button("Cancel")):
        p.add(element)
    page = [1]

    def next_page() -> None:
        page[0] += 1
        p.change(f"Page {page[0] - 1}", name=f"Page {page[0]}")
        if page[0] == pages:
            p.change("Next", name="Finish")

    p.on_click["Next"] = next_page
    return p


async def run(platform: MockPlatform, action: Action, answers=None, task=None):
    async with Rig(platform=platform) as rig:
        executor = rig.engine.executor
        asked: list[str] = []

        async def ask(kind: str, text: str, **more: str):
            asked.append(text)
            return answers.pop(0) if answers else True

        executor.ask = ask
        task = task or Task(Trace())
        outcome = await executor.perform(task, action, platform.snapshot())
        return outcome, task, asked


def repeat(**fields) -> Action:
    """As a model writes it."""
    return parse_action({"do": "repeat", **fields})


def presses(platform: MockPlatform, name: str) -> int:
    return platform.done.count(f"click {name}")


# ------------------------------------------------------------------ the words


def test_a_repeat_is_parsed_and_shown_back_without_its_defaults():
    plain = parse_action({"do": "repeat", "name": "Next", "until": "Finish"})
    assert plain == Action("repeat", name="Next", until="Finish", times=0)
    assert plain.short() == '{"do": "repeat", "name": "Next", "until": "Finish"}'
    assert parse_action({"do": "repeat", "name": "+", "times": 5}).times == 5
    with pytest.raises(ActionError):
        parse_action({"do": "repeat", "name": " "})


# ------------------------------------------------------------------ the loop


async def test_next_is_pressed_until_finish_shows():
    platform = wizard(pages=4)
    outcome, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert outcome is Outcome.LOOK and presses(platform, "Next") == 3 and task.troubles == 0
    assert '3 times, then stopped: "Finish" is showing. Now: window "Setup"' in task.history[-1]
    assert 'button "Finish"' in task.history[-1]


async def test_a_count_is_pressed_even_when_nothing_seems_to_change():
    platform = MockPlatform([button("+"), Element(0, "text", "Total")])
    outcome, task, _ = await run(platform, repeat(name="plus", times=5))
    assert presses(platform, "+") == 5 and task.troubles == 0, task.history


async def test_without_a_count_a_press_that_does_nothing_is_not_repeated():
    platform = MockPlatform([button("Next")])
    outcome, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert presses(platform, "Next") == 1 and task.troubles == 1
    assert "did not bring anything new" in task.history[-1]


async def test_a_near_tie_hands_back_to_the_model():
    platform = MockPlatform([button("Next page"), button("Next step")])
    outcome, task, _ = await run(platform, repeat(name="next", until="Finish"))
    assert platform.done == [] and task.troubles == 1 and "more than one" in task.history[-1]


async def test_a_risky_button_asks_every_time():
    platform = MockPlatform([Element(0, "text", "3 left"), button("Delete")])
    left = [3]

    def delete() -> None:
        left[0] -= 1
        platform.change(f"{left[0] + 1} left", name=f"{left[0]} left" if left[0] else "Empty")

    platform.on_click["Delete"] = delete
    outcome, task, asked = await run(platform, repeat(name="Delete", until="Empty"))
    assert presses(platform, "Delete") == 3 and len(asked) == 3 and outcome is Outcome.LOOK


async def test_no_ends_it_at_once():
    platform = wizard()
    platform.change("Next", name="Delete")
    platform.on_click["Delete"] = platform.on_click.pop("Next")
    outcome, task, asked = await run(platform, repeat(name="Delete", until="Finish"), answers=[True, False])
    assert outcome is Outcome.DENIED and presses(platform, "Delete") == 1 and len(asked) == 2


async def test_blocked_ends_it():
    platform = wizard()
    platform.window = Window(1, "User Account Control", "consent", rect=platform.window.rect)
    outcome, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert platform.done == [] and "blocked for safety" in task.history[-1]


async def test_another_window_in_front_ends_it():
    platform = wizard()
    then = platform.on_click["Next"]

    def and_a_popup() -> None:
        then()
        platform.window = Window(2, "Update available", "updater")

    platform.on_click["Next"] = and_a_popup
    outcome, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert presses(platform, "Next") == 1 and "different window" in task.history[-1]


async def test_stop_is_seen_between_presses():
    platform = wizard(pages=20)
    task = Task(Trace())
    then = platform.on_click["Next"]

    def and_stop() -> None:
        then()
        if presses(platform, "Next") == 2:
            task.action_token.cancel()

    platform.on_click["Next"] = and_stop
    outcome, task, _ = await run(platform, repeat(name="Next", until="Finish"), task=task)
    assert presses(platform, "Next") == 2 and "interrupted" in task.history[-1]


async def test_targets_are_pressed_as_they_appear_until_none_comes():
    platform = MockPlatform([Element(0, "text", "Score")])
    shown = [0]

    def appear() -> None:
        shown[0] += 1
        platform.add(button("Target"))

    def hit() -> None:
        platform.elements = [e for e in platform.elements if e.name != "Target"]
        if shown[0] < 3:
            threading.Timer(0.03, appear).start()

    appear()
    platform.on_click["Target"] = hit
    outcome, task, _ = await run(platform, repeat(name="Target"))
    assert presses(platform, "Target") == 3 and task.troubles == 0 and "nothing called" in task.history[-1]


async def test_the_limit_is_kept():
    platform = wizard(pages=99)
    outcome, task, _ = await run(platform, repeat(name="Next", until="Finish", times=4))
    assert presses(platform, "Next") == 4 and task.troubles == 1  # Finish never came


class Slowly(MockPlatform):
    """A press shows the next `steps` one after another, `gap` seconds apart, as a page that loads does."""

    def __init__(self, steps, gap: float) -> None:
        super().__init__([Element(0, "text", "Page 1"), button("Next")])
        self.texts, self.gap, self.page = steps, gap, 1
        self.pressed_on: list[str] = []
        self.on_click["Next"] = self._go

    def _show(self, text: str) -> None:
        self.elements = [replace(self.elements[0], name=text), *self.elements[1:]]
        if text == "Page 3":
            self.change("Next", name="Finish")

    def _go(self) -> None:
        self.pressed_on.append(self.elements[0].name)
        self.page += 1
        for n, text in enumerate([*self.texts, f"Page {self.page}"], 1):
            threading.Timer(self.gap * n, self._show, [text]).start()


class Fading(Slowly):
    """Looks different each time it is looked at, until the next page is there. No clock, so a slow computer cannot
    make it hold still halfway."""

    def __init__(self) -> None:
        super().__init__([], 0)
        self.frames: list[str] = []

    def _go(self) -> None:
        self.pressed_on.append(self.elements[0].name)
        self.page += 1
        self.frames = ["fading 1", "fading 2", "fading 3", f"Page {self.page}"]

    def snapshot(self):
        if self.frames:
            self._show(self.frames.pop(0))
        return super().snapshot()


async def test_a_page_that_is_still_loading_is_not_the_next_page(monkeypatch):
    monkeypatch.setattr(reflex, "QUIET_S", 2.0)
    platform = Slowly(["Loading..."], 0.1)  # it holds still for a while, with the old Next button beside it
    _, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert platform.pressed_on == ["Page 1", "Page 2"], task.history


async def test_a_page_that_never_finishes_loading_goes_back_to_the_model(monkeypatch):
    monkeypatch.setattr(reflex, "QUIET_S", 0.3)
    platform = Slowly(["Loading..."], 0.05)
    platform.texts = ["Loading..."] * 40
    _, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert platform.pressed_on == ["Page 1"] and task.troubles == 1


async def test_a_page_that_is_still_changing_is_not_pressed(monkeypatch):
    monkeypatch.setattr(reflex, "QUIET_S", 2.0)
    platform = Fading()
    _, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert platform.pressed_on == ["Page 1", "Page 2"], task.history


async def test_counted_presses_wait_for_each_page(monkeypatch):
    platform = Slowly([], 0.1)
    _, task, _ = await run(platform, repeat(name="Next", times=2))
    assert platform.pressed_on == ["Page 1", "Page 2"] and task.troubles == 0


# ------------------------------------------------------------------ what changes by itself


class Ticking(MockPlatform):
    """A wizard whose pages come `answer_s` after the press, beside a text that changes every `tick_s`."""

    def __init__(self, says, tick_s: float, answer_s: float, page="Page {}") -> None:
        super().__init__([Element(0, "text", page.format(1)), Element(0, "text", says(0)), button("Next")])
        self.says, self.tick_s, self.answer_s, self.page = says, tick_s, answer_s, page
        self.pressed_on: list[int] = []
        self.started, self.due, self.at = time.monotonic(), None, 1
        self.on_click["Next"] = self._go

    def _go(self) -> None:
        self.pressed_on.append(self.at)
        self.due = self.due or time.monotonic() + self.answer_s

    def snapshot(self) -> Snapshot:
        now = time.monotonic()
        if self.due and now >= self.due:
            self.due, self.at = None, self.at + 1
        shown = [self.page.format(self.at), self.says(int((now - self.started) / self.tick_s)), "Finish" if self.at >= 3 else "Next"]
        self.elements = [e if e.name == name else replace(e, name=name) for e, name in zip(self.elements, shown, strict=True)]
        return super().snapshot()


@pytest.mark.parametrize("page", ["Page {}", "About page {} of your setup"])
@pytest.mark.parametrize(
    ("says", "tick_s"),
    [(lambda n: f"12:{n // 60:02}:{n % 60:02}", 0.01), (lambda n: f"{900 - n} seconds left", 0.04), (lambda n: "Live" + "." * (n % 4), 0.04)],
    ids=["clock", "countdown", "dots"],
)
async def test_a_text_that_changes_by_itself_is_no_sign_that_a_press_worked(monkeypatch, says, tick_s, page):
    monkeypatch.setattr(reflex, "QUIET_S", 2.0)
    platform = Ticking(says, tick_s, answer_s=0.2, page=page)
    _, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert platform.pressed_on == [1, 2] and task.troubles == 0, task.history


async def test_a_press_that_does_nothing_is_not_repeated_because_of_a_clock():
    platform = Ticking(lambda n: f"{900 - n} seconds left", 0.04, answer_s=60)
    _, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert platform.pressed_on == [1] and "did not bring anything new" in task.history[-1]


def test_evidence_needs_a_text_to_hold_still_once_and_then_trusts_its_place():
    def seen(page: str, clock: str = "12:01", *more: Element) -> Snapshot:
        place = Element(3, "button", "Next", rect=Rect(0, 0, 9, 9), actions=frozenset({"click"}))
        return Snapshot(Window(1, "Setup"), [Element(1, "text", page), Element(2, "text", clock), place, *more])

    pressed = evidence.key(seen("1").elements[2])
    learnt = evidence.Evidence(1.0)
    wait = learnt.since(seen("1"), pressed)
    assert wait.look(seen("1", "12:02"), 0.0) is None and not wait.shown  # a time of day never counts
    assert wait.look(seen("2"), 0.1) == 1.0 and not wait.shown
    assert wait.look(seen("2"), 0.6) == 0.5 and not wait.shown
    assert wait.look(seen("2"), 1.1) is None and wait.shown
    again = learnt.since(seen("2"), pressed)
    again.look(seen("3"), 2.0)
    assert again.shown
    fresh = evidence.Evidence(1.0).since(seen("1"), pressed)
    fresh.look(seen("1", "12:01", Element(4, "button", "Finish")), 0.0)  # a new element is a sign at once
    assert fresh.shown
    grey = evidence.Evidence(1.0).since(seen("1"), pressed)
    off = seen("1")
    off.elements[2] = replace(off.elements[2], enabled=False)
    grey.look(off, 0.0)
    assert grey.shown


# ------------------------------------------------------------------ speed


class Slow(MockPlatform):
    """A mock whose snapshot takes as long as a real one. `tells`: it can say whether something changed."""

    def __init__(self, seconds: float, tells: bool) -> None:
        super().__init__([])
        self.seconds, self.tells = seconds, tells

    def changed(self, seconds, cancel):
        if not self.tells:
            return None
        cancel.sleep(seconds)  # these pages are there at once, so nothing comes after the first look
        return False

    def snapshot(self) -> Snapshot:
        time.sleep(self.seconds)
        return super().snapshot()


@pytest.mark.parametrize(("snapshot_s", "tells", "at_least"), [(0.100, True, 300), (0.005, True, 900), (0.100, False, 200)])
async def test_presses_per_minute(snapshot_s, tells, at_least, monkeypatch):
    """Without a sign from the backend it takes a second look to know that the screen holds still.
    The speed itself is only judged on a real computer: the shared machines of CI stall for as long as they like."""
    monkeypatch.setattr(reflex, "QUIET_S", 2.0)  # 0.15 s is hardly more than one of these looks
    platform = wizard(pages=21, platform=Slow(snapshot_s, tells))
    started = time.perf_counter()
    _, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    rate = presses(platform, "Next") / (time.perf_counter() - started) * 60
    print(f"\nsnapshot {snapshot_s * 1000:.0f} ms, tells {tells}: {rate:.0f} presses per minute")
    assert presses(platform, "Next") == 20, task.history  # which says why it stopped
    assert rate >= at_least or os.environ.get("CI")


async def test_a_target_that_never_reads_the_same_twice_is_given_up():
    class Fickle(MockPlatform):
        def refresh(self, element):
            return None

    platform = wizard(platform=Fickle([]))
    outcome, task, _ = await run(platform, repeat(name="Next", until="Finish"))
    assert platform.done == [] and "kept changing" in task.history[-1]


# ------------------------------------------------------------------ in the engine


async def test_the_effect_of_the_click_before_it_is_not_taken_for_that_of_the_first_press():
    platform = MockPlatform([button("Open"), Element(0, "text", "Ready"), button("Go")])
    platform.on_click["Open"] = lambda: platform.change("Ready", name="Gone")
    async with Rig(['{"do":"click","id":1}\n{"do":"repeat","name":"Go","until":"Finished"}', '{"do":"done"}'], platform=platform) as rig:
        await rig.order("play the game")
        assert rig.done == ["click Open", "click Go"]


async def test_a_repeat_of_the_button_just_clicked_waits_until_the_model_has_seen_what_it_did():
    click, repeats = '{"do":"click","id":3}', '{"do":"repeat","name":"Next","until":"Finish"}'
    async with Rig([f"{click}\n{repeats}", repeats, '{"do":"done"}'], platform=wizard(pages=4)) as rig:
        assert (await rig.order("get to the end of the setup"))["ok"]
        second = rig.model.requests[1].user
        assert "not started: you clicked that in this same reply" in second and rig.done == ["click Next"] * 3


async def test_a_model_hands_over_a_reflex_and_reads_how_it_went():
    replies = [
        '{"do":"repeat","name":"Next","until":"Finish"}\n{"do":"click","id":99}',
        '{"do":"click","ids":[3]}\n{"do":"done"}',
    ]
    async with Rig(replies, platform=wizard(pages=3)) as rig:
        assert (await rig.order("get to the end of the setup"))["ok"]
        assert rig.done == ["click Next", "click Next", "click Finish"]
        assert '2 times, then stopped: "Finish" is showing' in rig.model.requests[1].user
        assert '"repeat"' in rig.model.requests[0].system and '"ids"' in rig.model.requests[0].system


async def test_plain_orders_for_several_presses_need_no_model():
    async with Rig(platform=wizard(pages=5)) as rig:
        assert (await rig.order("press next twice"))["ok"]
        assert (await rig.order("keep pressing next until it says finish"))["ok"]
        assert (await rig.order("press back and cancel"))["ok"]
        assert rig.done == ["click Next"] * 4 + ["click Back", "click Cancel"] and rig.model.requests == []


def test_the_end_may_be_written_the_way_the_history_shows_a_value():
    until = 'edit "Target" = "Finished"'
    assert reflex._shows(until, Snapshot(None, [Element(1, "edit", "Target", value="Finished")]))
    assert not reflex._shows(until, Snapshot(None, [Element(1, "edit", "Target", value="Centre"), Element(2, "text", "Finished")]))


def test_a_secret_on_show_does_not_end_it():
    """A page may show a password as ordinary text. Then only the name of the field says what it is."""
    shown = Snapshot(None, [Element(1, "edit", "Password", value="Finished")])
    assert not reflex._shows("Finished", shown) and not reflex._shows('edit "Password" = "Finished"', shown)
