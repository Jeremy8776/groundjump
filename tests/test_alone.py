"""Working to the end without questions, and one approval of the result."""

import pytest
from helpers import Rig, say

from groundjump.core import modes
from groundjump.core.alone import wanted
from groundjump.core.elements import Rect, Window
from groundjump.platform.mock import MockPlatform, button, field

ORDER = "make two slides about tea end to end, and I'll approve it at the end"
PLAN = {"do": "plan", "steps": ["Tea"]}
WRITE = [{"do": "click", "id": 1}, {"do": "type", "text": "One\nTwo"}, {"do": "tick", "step": 1}]
DONE = {"do": "done"}


def deck(app="powerpnt", title="Deck - PowerPoint"):
    platform = MockPlatform([field("Title"), field("Body"), button("Share")], title=title, app=app)
    platform.window = Window(1, title, app, pid=5, rect=Rect(0, 0, 800, 600))
    return platform


@pytest.mark.parametrize("text", [
    "make a deck about tea end to end", "just do it e2e and then I approve the final", "write a report, I'll check it when it's done",
    "make a presentation without asking me", "build it on your own", "make slides and don't ask me anything until you're done",
    "I will review it at the end", "make the deck and show me when it's finished", "do it by yourself, I'll look at the result",
    "do it from start to finish", "make a deck about end to end encryption, and do it end to end",
    "make a deck about tea without asking me",
])  # fmt: skip
def test_words_that_ask_for_it(text):
    assert wanted([text])


@pytest.mark.parametrize("text", [
    "make a deck about tea", "don't do it end to end", "don't do that on your own", "check the end of the document", "scroll to the end",
    "write that I will come at the end of May", "review my report", "ask me before you share it", "show me the final slide", "",
    "make a presentation about end to end encryption", "write a report on our end-to-end tests", "read the report from start to finish",
    "make a deck about living on your own", 'write "I will review it at the end" in the document', "fix the typos and tell me when you're done",
])  # fmt: skip
def test_words_that_do_not(text):
    assert not wanted([text])


def test_the_last_word_wins():
    assert not wanted([ORDER, "no, don't do it on your own"]) and wanted(["make a deck", "do it end to end"])


@pytest.mark.parametrize(("then", "still"), [
    ("wait, ask me first", False), ("ask me before every edit", False), ("ask me before you change anything", False),
    ("stop doing it on your own", False), ("ask me before you share it", True), ("don't ask me before every edit", True), ("use green", True),
])  # fmt: skip
def test_it_can_be_taken_back(then, still):
    assert wanted([ORDER, then]) is still


async def test_no_question_on_the_way_and_one_at_the_end():
    async with Rig([say(PLAN, *WRITE), say(DONE)], platform=deck()) as rig:
        rig.engine.submit(ORDER)
        asked = await rig.until_asked()
        assert "1 of 1" in asked and "Are you happy with it?" in asked and "type One\nTwo" in rig.done
        assert "without questions on the way" in rig.model.requests[0].user
        rig.engine.submit("yes")
        assert (await rig.finish())["state"] == "done" and len(rig.of("confirm")) == 1


async def test_a_change_instead_of_a_yes_is_made_and_then_asked_about_again():
    replies = [say(PLAN, *WRITE), say(DONE), say({"do": "set", "id": 2, "text": "Shorter"}, DONE)]
    async with Rig(replies, platform=deck()) as rig:
        rig.engine.submit(ORDER)
        await rig.until_asked()
        rig.engine.submit("make the text shorter")
        await rig.until(lambda: len(rig.of("confirm")) == 2)
        assert "set Body=Shorter" in rig.done and "make the text shorter" in rig.model.requests[-1].user
        rig.engine.decide(True)
        assert (await rig.finish())["state"] == "done"


async def test_after_a_no_it_asks_what_to_change():
    replies = [say(PLAN, *WRITE), say(DONE), say({"do": "set", "id": 2, "text": "Green tea"}, DONE)]
    async with Rig(replies, platform=deck()) as rig:
        rig.engine.submit(ORDER)
        await rig.until_asked()
        rig.engine.decide(False)
        await rig.until(lambda: rig.engine.waiting_for == "question")
        rig.engine.submit("write about green tea")
        await rig.until(lambda: len(rig.of("confirm")) == 2)
        assert "set Body=Green tea" in rig.done
        rig.engine.decide(False)
        await rig.until(lambda: rig.engine.waiting_for == "question")
        rig.engine.submit("nothing")
        assert (await rig.finish())["state"] == "done"


async def test_sharing_still_asks_and_so_does_the_next_order():
    share = {"do": "click", "id": 3}
    async with Rig([say(PLAN, *WRITE, share)], platform=deck()) as rig:
        rig.engine.submit(ORDER)
        assert "Share" in await rig.until_asked()
        rig.engine.decide(False)
        await rig.finish()
        assert "click Share" not in rig.done
    async with Rig([say(PLAN, *WRITE), say(DONE), say(WRITE[0], WRITE[1])], platform=deck()) as rig:
        rig.engine.submit(ORDER)
        await rig.until_asked()
        rig.engine.decide(True)
        await rig.finish()
        rig.engine.submit("add another line")  # that yes was for the first order only
        assert "edit" in await rig.until_asked()
        rig.engine.stop()
        await rig.finish()


async def test_what_it_does_not_cover():
    for platform, config in (
        (deck(), {"permissions": modes.ASK}), (deck("chrome", "Deck - Google Slides - Google Chrome"), {}), (deck("cmd", "Terminal"), {}),
    ):  # fmt: skip
        async with Rig([say(PLAN, *WRITE)], platform=platform, **config) as rig:
            rig.engine.submit(ORDER)
            assert "Are you happy" not in await rig.until_asked()
            rig.engine.stop()
            await rig.finish()


async def test_words_on_the_screen_or_from_the_model_do_not_count():
    platform = deck(title="End to end, I'll approve it at the end - PowerPoint")
    async with Rig([say({"do": "say", "text": "I do this end to end"}, *WRITE[:2])], platform=platform) as rig:
        rig.engine.submit("add a line")
        assert "edit" in await rig.until_asked()
        rig.engine.stop()
        await rig.finish()


async def test_without_any_work_there_is_nothing_to_approve():
    async with Rig([say({"do": "done", "text": "PowerPoint is not installed"})], platform=deck()) as rig:
        assert (await rig.order(ORDER))["text"] == "PowerPoint is not installed" and not rig.of("confirm")
