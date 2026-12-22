"""Keeping up with a screen that changes by itself, and telling a running task about it."""

import asyncio
import time
from dataclasses import replace

import pytest
from helpers import Rig, mail, say

from groundjump.core import live
from groundjump.core.elements import Element, Window
from groundjump.core.reading import happened, matters
from groundjump.core.thinking import RESTLESS
from groundjump.models.base import ModelCaps
from groundjump.platform.mock import MockPlatform, button, field

DONE = say({"do": "done"})


class Telling(MockPlatform):
    """Tells when it changed, as a real backend does. With `tells` None it cannot."""

    def __init__(self, *, tells=True):
        super().__init__([button("Save"), button("Bold"), field("Body"), Element(0, "text", "Clock", value="12:00")])
        self.tells, self.news, self.looks = tells, False, 0

    def watch(self):
        self.news = False

    def changed(self, seconds, cancel):
        return self.news if self.tells else None

    def snapshot(self):
        self.looks += 1
        return super().snapshot()

    def happens(self, do):
        do()
        self.news = True


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(live, "STEP_S", 0.005)
    monkeypatch.setattr(live, "UNTOLD_S", 0.03)


def test_what_makes_an_answer_wrong_and_what_does_not():
    platform = mail()
    before = platform.snapshot()
    platform.change("To", value="somebody")
    assert not matters(before, platform.snapshot())
    platform.add(Element(0, "text", "Saved"))
    assert not matters(before, platform.snapshot()) and happened(before, platform.snapshot()) == ['text "Saved" appeared']
    platform.add(button("Skip tour"))
    assert matters(before, platform.snapshot())
    platform.window = Window(9, 'Save "as"', "mail")
    assert happened(before, platform.snapshot()) == ['the window in front is "Save \\"as\\""']
    platform.window = None
    assert not matters(before, platform.snapshot())  # for a moment, between two windows


@pytest.mark.parametrize("tells", [True, None])
async def test_a_dialog_that_opens_while_the_model_thinks_is_told_at_once(tells):
    platform = Telling(tells=tells)

    def answer(request):
        return say({"do": "click", "id": 5}) if "Skip tour" in request.user else say({"do": "click", "id": 1})

    async with Rig([answer, answer, DONE], platform=platform, delay=0.05, chunk=4) as rig:
        rig.engine.submit("make it heavy")
        await rig.until(lambda: rig.model.requests)
        platform.happens(lambda: platform.add(button("Skip tour")))
        assert (await rig.finish())["ok"]
        assert rig.done == ["click Skip tour"]  # nothing from the answer about the old screen
        assert 'the screen changed since you were last shown it: button "Skip tour" appeared' in rig.model.requests[1].user
        assert rig.model.closed_early and "changed" in rig.engine.last_trace.steps


async def test_a_clock_or_a_text_interrupts_nobody():
    platform = Telling()
    async with Rig([say({"do": "click", "id": 2})], platform=platform, delay=0.03, chunk=4) as rig:
        rig.engine.submit("make it heavy")
        await rig.until(lambda: rig.model.requests)
        platform.happens(lambda: platform.change("Clock", value="12:01"))
        await rig.until(lambda: rig.engine.live.snap.elements[3].value == "12:01")  # the current state has it
        await rig.finish()
        assert rig.done == ["click Bold"] and "changed" not in rig.engine.last_trace.steps


async def test_a_restless_screen_does_not_keep_the_task_from_working():
    platform, number = Telling(), 0

    async def restless():
        nonlocal number
        while True:
            number += 1
            platform.change(platform.elements[1].name, name=f"Ad {number}a")
            platform.news = True
            await asyncio.sleep(0.01)

    for paid, most in ((False, 2), (True, 1)):
        replies = [say({"do": "click", "id": 1})] * 20
        async with Rig(replies, platform=platform, delay=0.02, chunk=8, caps=ModelCaps(paid=paid), max_turns=3) as rig:
            noise = asyncio.ensure_future(restless())
            await rig.order("make it heavy")
            noise.cancel()
            assert "click Save" in rig.done
            assert rig.engine.last_trace.steps.count("changed") <= min(most * 3, RESTLESS)


async def test_what_the_model_waited_for_is_told():
    platform = Telling()
    async with Rig([say({"do": "wait", "ms": 60}), DONE], platform=platform) as rig:
        rig.engine.submit("wait until it is there")
        await rig.until(lambda: "thinking" in [e["state"] for e in rig.of("status")])
        asyncio.get_running_loop().call_later(0.03, platform.add, button("Download"))
        await rig.finish()
        assert 'button "Download" appeared' in rig.model.requests[-1].user


async def test_the_screen_is_followed_while_the_user_speaks_and_not_after():
    platform = Telling()
    async with Rig(platform=platform) as rig:
        rig.engine.prewarm()
        await rig.until(lambda: rig.engine._seen())
        platform.happens(lambda: platform.add(button("Italic")))
        await rig.until(lambda: "Italic" in rig.engine.screen_names())
        looks = platform.looks
        await rig.order("press italic")
        assert rig.done == ["click Italic"] and platform.looks == looks  # read while they spoke, so not again
        await asyncio.sleep(0.05)
        platform.happens(lambda: platform.add(button("Late")))
        await asyncio.sleep(0.05)
        assert platform.looks == looks  # with nothing to do, it does not look


async def test_the_rest_of_a_sentence_meets_the_screen_as_it_is_by_then():
    platform = Telling()
    async with Rig(platform=platform) as rig:
        rig.engine.begin("open notepad")
        await rig.until(lambda: rig.done)
        platform.happens(lambda: (setattr(platform, "window", replace(platform.window, id=2, title="Notepad")), platform.add(button("Find"))))
        await rig.until(lambda: rig.engine.live.snap.window.id == 2)
        rig.engine.submit("open notepad and then press find", begun=True)
        assert (await rig.finish())["ok"] and rig.done == ["open notepad", "click Find"]


async def test_the_rest_of_a_sentence_waits_for_a_window_that_is_still_filling():
    platform = Telling()
    async with Rig(platform=platform, settle_limit_ms=400, settle_step_ms=40) as rig:
        rig.engine.begin("open notepad")
        await rig.until(lambda: "listening" in [e["state"] for e in rig.of("status")])
        platform.happens(lambda: (setattr(platform, "window", replace(platform.window, id=2, title="Notepad")), platform.elements.clear()))
        await rig.until(lambda: rig.engine.live.snap.window.id == 2)
        asyncio.get_running_loop().call_later(0.02, platform.happens, lambda: platform.add(button("Find")))
        rig.engine.submit("open notepad and then press find", begun=True)
        assert (await rig.finish())["ok"] and rig.done == ["open notepad", "click Find"] and not rig.model.requests


async def test_an_action_never_waits_behind_a_look_at_a_slow_window(monkeypatch):
    monkeypatch.setattr(live, "SLOW_S", 0.02)
    platform = Telling()
    read = platform.snapshot
    monkeypatch.setattr(platform, "snapshot", lambda: (time.sleep(0.05), read())[1])
    async with Rig([DONE], platform=platform, delay=0.3) as rig:
        rig.engine.submit("make it heavy")
        await rig.until(lambda: rig.model.requests)
        looks = platform.looks
        platform.happens(lambda: platform.add(button("Late")))
        await rig.finish()
        assert platform.looks <= looks + 1  # only the one that confirms the first
        assert len(rig.model.requests) == 1
