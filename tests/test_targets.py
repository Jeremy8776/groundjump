"""What a yes covers, and what a step lands on, when the screen is no longer the one that the model was shown."""

import asyncio
from dataclasses import replace

import pytest
from helpers import Rig, say

from groundjump.core import reflex
from groundjump.core.actions import Action
from groundjump.core.elements import Element, Rect
from groundjump.core.latency import Trace
from groundjump.core.targets import redrawn
from groundjump.core.task import Outcome, Task
from groundjump.platform.mock import MockPlatform, button, field

DONE = {"do": "done"}
ENTER = {"do": "key", "keys": "enter"}
BAR = "Address and search bar"


async def answered_yes(platform: MockPlatform, steps: list[dict], meanwhile=None) -> Rig:
    """The model does `steps`. While the first question waits, `meanwhile` happens to the screen, and then the user says yes."""
    async with Rig([say(*steps), say(DONE)], platform=platform) as rig:
        rig.engine.submit("go on with it")
        await rig.until_asked()
        if meanwhile:
            meanwhile(platform)
        rig.engine.decide(True)
        await rig.finish()
        return rig


# ------------------------------------------------------- the question changed


def dialog(says: str, title: str = "Mail") -> MockPlatform:
    return MockPlatform([Element(0, "text", says), button("OK"), button("Cancel")], title=title)


def browser(address: str, page: str = "Shop", *more: Element) -> MockPlatform:
    return MockPlatform([field(BAR, value=address), *more], title=f"{page} - Google Chrome", app="chrome")


@pytest.mark.parametrize(("platform", "step", "meanwhile", "does"), [
    (dialog("Delete 1 draft?"), {"do": "click", "id": 2}, lambda p: p.change("Delete 1 draft?", name="Delete all 4,212 messages for ever?"), "click OK"),
    # the question only says "Delete", which the title still does
    (dialog("1 draft", "Delete"), {"do": "click", "id": 2}, lambda p: p.change("1 draft", name="All 4,212 messages"), "click OK"),
    (browser("shop.example/a"), ENTER, lambda p: p.change(BAR, value="evil.example/?d=secret"), "key enter x1"),
    (MockPlatform([Element(0, "checkbox", "Real-time protection", checked=False, actions=frozenset({"toggle"}))], app="systemsettings"),
     {"do": "click", "id": 1}, lambda p: p.change("Real-time protection", checked=True), "click Real-time protection"),
])  # fmt: skip
async def test_a_yes_only_covers_what_was_asked(platform, step, meanwhile, does):
    platform.change(BAR, focused=True)
    before = list(platform.elements)
    rig = await answered_yes(platform, [step], meanwhile)
    assert rig.done == [] and "the screen changed while waiting" in rig.model.requests[1].user
    platform.elements = before
    assert (await answered_yes(platform, [step])).done == [does]


async def test_a_clock_does_not_undo_a_yes():
    platform = MockPlatform([Element(0, "text", "Delete 1 draft?"), Element(0, "text", "10:41"), button("OK")])
    assert (await answered_yes(platform, [{"do": "click", "id": 3}], lambda p: p.change("10:41", name="10:42"))).done == ["click OK"]


@pytest.mark.parametrize("changes", [True, False])
async def test_a_yes_to_a_repeated_press_only_covers_what_was_asked(changes, monkeypatch):
    monkeypatch.setattr(reflex, "QUIET_S", 0.1)
    platform = dialog("Delete 1 draft?")
    news = (lambda p: p.change("Delete 1 draft?", name="Delete all 4,212 messages for ever?")) if changes else None
    rig = await answered_yes(platform, [{"do": "repeat", "name": "OK", "times": 1}], news)
    assert rig.done == ([] if changes else ["click OK"])


# ------------------------------------------ what the same reply did before it


def chat() -> MockPlatform:
    return browser("app.slack.com/client/T1/C1", "general - Slack", field("Message to general", focused=True), button("Send now", enabled=False), button("Bold"))


async def asked(platform: MockPlatform, *steps: dict) -> tuple[list[str], list[str]]:
    """The questions, all answered with no, and what was done."""
    async with Rig([say(*steps, DONE)], platform=platform) as rig:
        rig.engine.submit("go on with it")
        await rig.until(lambda: rig.engine.waiting_for or not rig.engine.busy)
        if rig.engine.waiting_for:
            rig.engine.decide(False)
        await rig.finish()
        return [e["text"] for e in rig.of("confirm")], rig.done


async def test_typing_and_enter_in_one_reply_do_not_send_unasked():
    """Send is grey until there is something to send, so the screen that the model was shown has nothing to press."""
    platform = MockPlatform([field("Your reply", focused=True), button("Send", enabled=False)], title="Forum", app="forum")
    platform.type_text = lambda text, cancel: (platform.done.append(text), platform.change("Send", enabled=True))
    questions, done = await asked(platform, {"do": "type", "text": "Hi"}, ENTER)
    assert len(questions) == 1 and "Send" in questions[0] and done == ["Hi"]


async def test_a_chat_in_a_browser_asks_before_it_sends():
    """Send is grey, or there is none, but the address says what Enter does here."""
    questions, done = await asked(chat(), {"do": "type", "text": "Hi"}, ENTER)
    assert len(questions) == 1 and "send a message" in questions[0] and done == ["type Hi"]


@pytest.mark.parametrize("step", [{"do": "click", "id": 2}, ENTER, {"do": "key", "keys": "space"}])
async def test_a_dialog_that_opened_during_the_reply_is_read(step):
    platform = MockPlatform([button("Tidy up"), button("OK")], title="Photos", app="photos")
    platform.change("OK", focused=True)
    platform.on_click["Tidy up"] = lambda: platform.add(Element(0, "text", "Delete all 40 photos for ever?"))
    questions, done = await asked(platform, {"do": "click", "id": 1}, step)
    assert done == ["click Tidy up"] and "Delete all 40 photos" in questions[0]


async def test_a_text_that_changed_while_the_model_was_thinking_is_read():
    platform = dialog("Welcome")
    async with Rig(platform=platform) as rig:
        snap = platform.snapshot()
        snap.taken_at -= 5
        platform.change("Welcome", name="Delete all 40 photos for ever?")
        questions = []
        rig.engine.executor.ask = lambda kind, text, *more, **about: questions.append(text) or asyncio.sleep(0, False)
        assert await rig.engine.executor.perform(Task(Trace()), Action("click", id=2), snap) is Outcome.DENIED
        assert "Delete all 40 photos" in questions[0] and rig.done == []


async def test_steps_that_do_not_depend_on_the_rest_of_the_window_do_not_read_it_again():
    platform = MockPlatform([*(button(n) for n in "789+"), field("Name", focused=True)], app="calculator")
    looks = []
    async with Rig(platform=platform) as rig:
        snap, look = platform.snapshot(), platform.snapshot
        platform.snapshot = lambda: looks.append(1) or look()
        task = Task(Trace(), touched=True)
        for action in (*(Action("click", id=n) for n in (1, 2, 3, 4)), Action("set", id=5, text="Jo"), Action("type", text="e"), Action("key", keys="tab")):
            assert await rig.engine.executor.perform(task, action, snap) is Outcome.NEXT, task.history
        assert not looks
        await rig.engine.executor.perform(task, Action("key", keys="enter"), snap)
        assert len(looks) == 1


# --------------------------------------------- a form that draws itself again


class Form(MockPlatform):
    """As many web pages: each change makes every element anew, so what the model was shown is gone. `then` changes the form too."""

    def __init__(self, elements: list[Element], then=None, **more) -> None:
        super().__init__(elements, title="Sign up", app="chrome", **more)
        self.then = then

    def set_text(self, element, text, cancel):
        cancel.check()
        self.done.append(f"set {element.name}={text}")
        self.elements = [replace(e, value=text) if e.handle is element.handle else e for e in self.elements]
        if self.then:
            self.then(self)
        self.elements = [replace(e, id=n, handle=object()) for n, e in enumerate(self.elements, 1)]

    @property
    def values(self) -> list[str]:
        return [e.value for e in self.elements if e.role == "edit"]


def person() -> list[Element]:
    return [field("First name"), field("Last name"), field("Town"), button("Next")]


def table() -> list[Element]:
    """Two rows, each with a field of the same name."""
    parts = []
    for row, name in enumerate(("Travel", "Hotel")):
        parts += [Element(0, "text", name, rect=Rect(20, 100 + 40 * row, 80, 30)), field("Amount", rect=Rect(120, 100 + 40 * row, 60, 30))]
    return parts


def fill(*ids: int) -> str:
    return say(*({"do": "set", "id": n, "text": f"v{n}"} for n in ids), DONE)


async def filled(form: Form, *ids: int) -> int:
    """How many turns it took to get there."""
    async with Rig([fill(*ids), say(DONE)], platform=form) as rig:
        await rig.order("fill in the form with my details")
        return len(rig.model.requests)


async def test_a_form_that_draws_itself_again_is_filled_in_one_reply():
    form = Form(person())
    assert await filled(form, 1, 2, 3) == 1 and form.values == ["v1", "v2", "v3"]


async def test_fields_with_the_same_name_keep_their_rows():
    form = Form(table())
    assert await filled(form, 2, 4) == 1 and form.values == ["v2", "v4"]


async def test_a_message_that_moves_the_fields_does_not_stop_the_form():
    """The handles still work here, but the field is no longer at the same distance from its row's text."""
    form = MockPlatform(table())

    def moved(element, text, cancel):
        form.done.append(f"set {text}")
        form.elements = [replace(e, rect=Rect(e.rect.x + 40, e.rect.y, 60, 30)) if e.role == "edit" else e for e in form.elements]

    form.set_text = moved
    assert await filled(form, 2, 4) == 1 and form.done == ["set v2", "set v4"]


def swap(form: Form) -> None:
    names = {"Travel": "Hotel", "Hotel": "Travel"}
    form.elements = [replace(e, name=names.get(e.name, e.name)) for e in form.elements]


def second_page(form: Form) -> None:
    form.elements = [field("Card number"), field("Last name"), button("Next")]


def one_more(form: Form) -> None:
    form.elements = [*form.elements, replace(form.named("Last name"), rect=Rect(10, 500, 100, 24))]


@pytest.mark.parametrize(("elements", "then", "ids"), [
    (table(), swap, (2, 4)),  # the rows are in another order
    (table(), lambda f: f.elements.pop(2), (2, 4)),  # nothing says any more which row it is
    (person(), second_page, (1, 2)),  # another page has a field with that name too
    (person(), one_more, (1, 2)),  # and now there are two
    (person(), lambda f: f.change("Last name", name="Family name"), (1, 2)),
])  # fmt: skip
async def test_with_any_doubt_the_model_looks_again(elements, then, ids):
    form = Form(elements, then)
    turns = await filled(form, *ids)
    assert turns == 2 and len(form.done) == 1


async def test_the_new_field_is_checked_like_any_other():
    """It is not the element that the model was shown, so the check runs on this one."""
    form = Form(person(), lambda f: f.change("Last name", enabled=False))
    assert await filled(form, 1, 2) == 2 and len(form.done) == 1


async def test_only_a_step_of_this_reply_makes_it_look_again():
    form = Form(person())
    async with Rig(platform=form) as rig:
        snap = form.snapshot()
        form.elements = [replace(e, handle=object()) for e in form.elements]
        task = Task(Trace())
        assert await rig.engine.executor.perform(task, Action("set", id=2, text="x"), snap) is Outcome.LOOK
        assert form.done == [] and "gone" in task.history[-1]


def test_a_window_of_the_same_name_is_not_the_same_page_without_its_window():
    snap = Form(person()).snapshot()
    assert redrawn(snap.elements[1], snap, snap) is snap.elements[1]
    assert redrawn(snap.elements[1], snap, replace(snap, window=replace(snap.window, id=2))) is None
    assert redrawn(snap.elements[1], snap, replace(snap, window=replace(snap.window, title="Pay"))) is None
