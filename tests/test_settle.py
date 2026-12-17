"""Settling after an action, and asking the model on a first look while that look is confirmed."""

import asyncio
import threading
import time

from helpers import Rig, say

from groundjump.core.elements import Element
from groundjump.core.settle import MAX_RESTARTS
from groundjump.models.base import ModelCaps
from groundjump.models.mock import ScriptedModel
from groundjump.platform.mock import MockPlatform, button

NEXT, WRONG = say({"do": "click", "id": 1}), say({"do": "click", "id": 2})
REAL = {"settle_change_ms": 250, "settle_limit_ms": 1500, "settle_step_ms": 40}  # the defaults


class Screen(MockPlatform):
    """After a click, each snapshot shows the next value in `coming`. It logs clicks, snapshots and requests in
    order. `notices`: changed() says whether a click is still to show; without it, the backend cannot tell."""

    def __init__(self, *, look_s: float = 0.0, notices: bool = True) -> None:
        super().__init__([button("Next"), button("Wrong"), button("Bold"), Element(0, "text", "Count", value="0")])
        self.look_s, self.notices = look_s, notices
        self.after_click: list[str] | None = None  # None: the count goes up by one
        self.coming: list[str] = []
        self.log: list[str] = []
        self.clicks = 0

    def click(self, element, how, cancel):
        super().click(element, how, cancel)
        self.log.append("click")
        self.clicks += 1
        self.coming = [str(self.clicks)] if self.after_click is None else list(self.after_click)

    def snapshot(self):
        if self.coming:
            self.change("Count", value=self.coming.pop(0))
        time.sleep(self.look_s)
        self.log.append("snap")
        return super().snapshot()

    def watch(self):
        self.log.append("watch")

    def changed(self, seconds, cancel):
        if not self.notices:
            return None
        if not self.coming:
            cancel.sleep(seconds)
        return bool(self.coming)


class Logged(ScriptedModel):
    def __init__(self, log, replies, **more):
        super().__init__(replies, **more)
        self.log = log

    async def stream(self, request):
        self.log.append("request")
        async for chunk in super().stream(request):
            yield chunk


def rig(platform: Screen, replies, *, caps=None, **config) -> Rig:
    made = Rig(platform=platform, **{**REAL, **config})
    made.model = made.engine.model = Logged(platform.log, list(replies), caps=caps or ModelCaps())
    return made


def snaps_between(log: list[str], start: str, end: str) -> list[int]:
    counts, since = [], None
    for item in log:
        if item == start:
            since = 0
        elif item == "snap" and since is not None:
            since += 1
        elif item == end and since is not None:
            counts.append(since)
            since = None
    return counts


def snaps_before_each_request(log: list[str]) -> list[int]:
    """For every click: how many snapshots came between it and the next request."""
    return snaps_between(log, "click", "request")


def snaps_before_each_click(log: list[str]) -> list[int]:
    """For every request that led to a click: how many snapshots came between them."""
    return snaps_between(log, "request", "click")


async def test_the_model_is_asked_on_the_first_look_and_acts_only_once_it_is_confirmed():
    screen = Screen()
    async with rig(screen, [NEXT, NEXT, NEXT]) as r:
        assert (await r.order("count to three"))["ok"]
    assert snaps_before_each_request(screen.log) == [1, 1, 1]
    assert snaps_before_each_click(screen.log) == [0, 1, 1]  # the first look had settled, later ones are confirmed
    assert all(screen.log[at - 1] == "watch" for at, item in enumerate(screen.log) if item == "click")
    trace = r.engine.last_trace
    assert len(trace.stages["seen_to_action"]) == 2 and len(trace.stages["action_to_request"]) == 3


async def test_a_paid_model_is_only_asked_once_the_screen_has_held_still():
    screen = Screen()
    async with rig(screen, [NEXT], caps=ModelCaps(paid=True)) as r:
        await r.order("count")
    assert snaps_before_each_request(screen.log) == [2]


async def test_without_a_sign_from_the_backend_it_still_looks_by_itself():
    screen = Screen(notices=False)
    async with rig(screen, [NEXT, NEXT]) as r:
        assert (await r.order("count"))["ok"]
    assert snaps_before_each_request(screen.log) == [1, 1]


async def test_a_click_without_visible_effect_costs_one_look_when_the_backend_says_so():
    screen = Screen()
    screen.after_click = []
    async with rig(screen, [NEXT]) as r:
        await r.order("count")
    assert snaps_before_each_request(screen.log) == [1]  # not one every 40 ms for 250 ms


async def test_a_screen_that_changes_between_the_two_looks_is_asked_about_again():
    screen = Screen()
    screen.after_click = ["first", "second"]  # the confirming look sees another value

    def answer(request):
        return WRONG if "first" in request.user else say({"do": "done"})

    async with rig(screen, [NEXT, answer, answer]) as r:
        assert (await r.order("count"))["ok"]
        assert "click Wrong" not in r.done
        assert r.engine.last_trace.steps.count("restart") == 1
        assert len(r.model.requests) == 3


async def test_a_screen_that_never_holds_still_is_asked_about_a_bounded_number_of_times():
    screen = Screen()
    screen.after_click = [str(n) for n in range(1, 1000)]
    async with rig(screen, [NEXT], settle_limit_ms=400) as r:
        result = await r.order("count")
        assert result["ok"]
        assert r.engine.last_trace.steps.count("restart") == MAX_RESTARTS
        assert len(r.model.requests) == 2 + MAX_RESTARTS


async def test_the_user_speaking_during_a_first_look_drops_its_reply():
    screen = Screen(look_s=0.15)
    async with rig(screen, [NEXT, WRONG]) as r:
        r.engine.submit("count")
        await r.until(lambda: len(r.model.requests) == 2)  # the second is on a look that is not confirmed yet
        r.engine.submit("press bold")
        await r.finish()
    assert "click Wrong" not in r.done
    assert "click Bold" in r.done


class Blocking(Screen):
    """changed() waits until it is cancelled, however long it is allowed."""

    def __init__(self) -> None:
        super().__init__()
        self.waiting = threading.Event()
        self.left = threading.Event()

    def changed(self, seconds, cancel):
        if not self.notices:
            return None
        if not seconds:  # only asked whether anything has changed, see live.py
            return False
        self.waiting.set()
        while not cancel.cancelled:
            time.sleep(0.002)
        self.left.set()
        return False


async def test_stop_ends_the_wait_for_a_change():
    screen = Blocking()
    async with rig(screen, [NEXT, NEXT], settle_change_ms=60_000) as r:
        r.engine.submit("count")
        await asyncio.to_thread(screen.waiting.wait, 3)
        started = time.monotonic()
        threading.Thread(target=r.engine.stop).start()
        result = await r.finish()
        assert result["state"] == "stopped"
        assert await asyncio.to_thread(screen.left.wait, 1)
        assert time.monotonic() - started < 1
        screen.notices = False
        assert (await r.order("press bold"))["ok"]  # the worker thread is free again


async def test_a_request_made_again_still_carries_the_picture_it_was_asked_for():
    screen = Screen()
    screen.after_click = ["first", "second"]
    by_sight = say({"do": "click_at", "x": 500, "y": 500, "label": "Next"})

    async with rig(screen, [say({"do": "look"}), by_sight, say({"do": "done"}), say({"do": "done"})], caps=ModelCaps(vision=True)) as r:
        screen.under_pointer = screen.named("Next")
        screen.click_at = lambda x, y, how, cancel: screen.click(screen.named("Next"), how, cancel)
        assert (await r.order("count"))["ok"]
        assert r.engine.last_trace.steps.count("restart") == 1
        assert [bool(q.picture) for q in r.model.requests] == [False, True, True, True]
