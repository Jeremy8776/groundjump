"""After "type" and "set": which words are written as they are, and which are for the model."""

import pytest
from helpers import Rig, mail, say

from groundjump.core.elements import Element, Snapshot, Window
from groundjump.core.fastpath import plan
from groundjump.platform.mock import BUTTON, FIELD, MockPlatform, button, field

WINDOW = Window(1, "Mail", "mail")
SCREEN = Snapshot(
    WINDOW,
    [Element(1, "edit", "Subject", actions=FIELD), Element(2, "edit", "Title", actions=FIELD), Element(3, "button", "Send", actions=BUTTON)],
    [WINDOW, Window(2, "Bob - Chat", "slack")],
)


def written(text):
    actions = plan(text, SCREEN, {}, lambda name: name.casefold() == "notepad")
    return actions[0].text if actions else None


@pytest.mark.parametrize(("order", "text"), [
    ("type how are you?", "how are you?"), ("type Hello!", "Hello!"), ("Type hello.", "hello"), ("type wait...", "wait..."),
    ("type I am late. See you soon.", "I am late. See you soon."), ("could you please type hello", "hello"), ("type thank you", "thank you"),
    ("type first this then that", "first this then that"), ("type salt and pepper", "salt and pepper"), ("type hello, world", "hello, world"),
    ("type I live in the city", "I live in the city"), ("type my name is Bob", "my name is Bob"), ("type this is great", "this is great"),
    ("type the weather is nice", "the weather is nice"), ("type in it is late", "it is late"),
    ("type on my way", "on my way"), ("type back in black", "back in black"), ("type call me now", "call me now"), ("type I'll do it now", "I'll do it now"),
    ("type see you now", "see you now"), ("type yes please", "yes please"), ("type at the end of the day", "at the end of the day"), ("type a new day", "a new day"),
    ("set subject to Lunch then dinner", "Lunch then dinner"), ("set subject to are we late?", "are we late?"), ("set subject to large", "large"),
    ("set subject to dinner and a film", "dinner and a film"), ("set subject to my birthday party", "my birthday party"),
])  # fmt: skip
def test_what_is_clearly_text_is_written_as_it_was_said(order, text):
    assert written(order) == text


@pytest.mark.parametrize("order", [
    "type cats in the search box", "type hello in the title", "type Bob in subject", "type hello in Notepad", "type hello at the end of the document",
    "type into the search box cats", "type in the title hello", "type in Notepad hello", "type at the top hello",
    "type my name", "type my work email address", "type today's date", "type the time", "type it again", "type that in French", "type what I just said",
    "type a comma", "type the word hello", "type something nice", "type 200 words about bees", "type hello in capitals", "type hello three times",
    "type what I said now", "type my name now", "type it now", "type hello to me in bold now", "type hello in black", "type hello, please", "type hello and make it bold", "type hello and save it",
    "set subject to hello and title to bye", "set subject to hello and close the window", "change the title to something shorter",
    "change the title to uppercase", "set title to my name", "set subject to tomorrow", "set title to bigger", "set title to the default",
])  # fmt: skip
def test_what_may_be_an_instruction_is_for_the_model(order):
    assert plan(order, SCREEN, {}, lambda name: name.casefold() == "notepad") is None


@pytest.mark.parametrize(("order", "done"), [
    ("type hello and press enter", ["type hello", "key enter x1"]), ("type hello, world, then press enter.", ["type hello, world", "key enter x1"]),
    ("type hello and press enter twice", ["type hello", "key enter x2"]), ("set subject to hello and press bold", ["set Subject=hello", "click Bold"]),
])  # fmt: skip
async def test_a_press_after_the_text_is_done_and_not_written(order, done):
    async with Rig(platform=MockPlatform([field("Subject"), button("Bold")], title="Letter", app="writer")) as rig:
        assert (await rig.order(order))["ok"]
        assert rig.done == done and not rig.model.requests


async def test_enter_after_the_text_still_asks_where_it_may_send():
    async with Rig() as rig:
        rig.engine.submit("type hello and press enter")
        assert "Send" in await rig.until_asked() and rig.done == ["type hello"]
        rig.engine.submit("no")
        await rig.finish()
        assert rig.done == ["type hello"]


@pytest.mark.parametrize("order", ["type cats and open the door", "type rock and hit the road", "set subject to lunch and open mic night"])
async def test_what_could_still_be_text_goes_to_the_model_whole(order):
    async with Rig([say({"do": "done"})], platform=mail()) as rig:
        await rig.order(order)
        assert rig.done == [] and f"The user said: {order}" in rig.model.requests[0].user


def test_a_very_long_text_is_judged_quickly():
    assert written("type " + "the cat sat in a hat, and so " * 700 + "it went home")
