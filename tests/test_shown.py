"""The answer card, notes, the drawn pointer and giving control back to the mouse, without a screen."""

import asyncio
import time

import pytest
from helpers import Rig, say

from groundjump import textsize
from groundjump.core import takeover
from groundjump.core.elements import Rect
from groundjump.core.events import Events
from groundjump.core.shown import GRACE_SECONDS, SIZES, START_SIZE, Shown
from groundjump.core.takeover import MouseWatch, Takeover
from groundjump.overlay.layout import arrow, card_spot, inside, note_spot, overlap
from groundjump.overlay.motion import MAX_LAG, REST_SECONDS, RETURN_SECONDS, Glide
from groundjump.platform.mock import button


class Clock:
    now = 100.0

    def __call__(self):
        return self.now


def shown():
    events, clock = [], Clock()
    return Shown(Events(events.append), clock), events, clock


# ------------------------------------------------------------ card and notes


def test_the_card_changes_size_and_goes_away_by_voice():
    it, events, _ = shown()
    it.card("It is 30 degrees.", Rect(-1080, 0, 500, 400))
    assert events[-1]["size"] == START_SIZE and events[-1]["near"] == [-1080, 0, 500, 400]
    assert it.order("Make that bigger, please.") and events[-1]["size"] == START_SIZE + 1
    assert it.order("a lot bigger") and events[-1]["size"] == START_SIZE + 3
    assert it.order("smaller") and events[-1]["size"] == START_SIZE + 2
    for _ in range(9):
        assert it.order("bigger")
    assert events[-1]["size"] == SIZES - 1
    assert it.order("Hide that.") and events[-1] == {"type": "hide"}
    assert not it.order("bigger") and not it.order("hide that")
    it.card("Next", None)
    assert events[-1]["size"] == SIZES - 1 and events[-1]["near"] is None  # the chosen size stays


def test_these_words_are_ordinary_orders_without_a_card():
    it, events, clock = shown()
    assert not it.order("make it bigger") and not it.order("hide this")
    it.card("Short", None)
    for other in ("make the picture bigger", "hide chrome", "close that", "close this window", "bigger picture", "stop",
                  "close the message", "close the popup", "remove it", "clear that"):
        assert not it.order(other), other
    clock.now += events[-1]["seconds"] + GRACE_SECONDS + 0.1
    assert not it.order("bigger")
    it.visible = False  # no overlay
    it.card("Short", None)
    assert not it.order("bigger")


@pytest.mark.parametrize(("words", "steps"), [
    ("Could you make your text bubble bigger?", 1), ("make your text bigger please", 1), ("can you make the text bubble a lot larger", 2),
    ("your text is too small", 1), ("your answers are way too small to read", 2), ("increase your font size", 1),
    ("I can't read your text", 1), ("make the speech bubble smaller", -1), ("shrink your bubble", -1),
    ("I want your words to be much bigger", 2), ("your writing is too big", -1), ("make your letters bigger so I can read them", 1),
])  # fmt: skip
def test_the_size_changes_in_many_words_also_without_an_answer(words, steps):
    it, events, _ = shown()
    kept = []
    it.on_size = kept.append
    assert it.order(words) and it.size == START_SIZE + steps and kept == [it.size]
    assert events[-1]["type"] == "card" and "this size" in events[-1]["text"] and events[-1]["size"] == it.size
    it.card("The next answer", None)
    assert events[-1]["size"] == it.size


@pytest.mark.parametrize("words", [
    "make the text bigger", "increase the font size", "make your way to the settings", "make the heading bigger",
    "make your text bigger in Word and print it", "write your answer bigger things matter", "the text is too small",
])  # fmt: skip
def test_the_size_of_text_in_an_app_is_an_ordinary_order(words):
    assert not shown()[0].order(words)


def test_the_last_size_says_so_but_never_replaces_an_answer():
    it, events, _ = shown()
    it.size = SIZES - 1
    assert it.order("make your text bigger") and "largest" in events[-1]["text"]
    it.card("It is 30 degrees.", None)
    it.order("bigger")
    assert events[-1]["text"] == "It is 30 degrees."


async def test_the_model_can_change_the_size_when_the_words_were_unusual():
    async with Rig([say({"do": "text_size", "to": "bigger"}, {"do": "done"})]) as rig:
        await rig.order("my eyes are bad, I need what you tell me in huge letters")
        assert rig.engine.shown.size == START_SIZE + 1 and rig.of("card")[0]["size"] == START_SIZE + 1


def test_the_size_is_kept_for_the_next_start(tmp_path):
    file = tmp_path / "new" / "size.txt"
    assert textsize.remembered(file) is None
    textsize.remember(0, file)
    assert textsize.remembered(file) == 0
    for wrong in ("99", "-1", "big", "²"):
        file.write_text(wrong, encoding="utf-8")
        assert textsize.remembered(file) is None
    textsize.remember(3, tmp_path)  # a folder: nothing happens, and nothing breaks


def test_notes_can_be_hidden_but_not_resized():
    it, events, _ = shown()
    it.note(Rect(5, 5, 10, 10), "Here")
    assert not it.order("bigger")
    assert it.order("hide the notes") and events[-1] == {"type": "hide"}


async def test_what_the_model_says_goes_on_the_card():
    reply = say({"do": "say", "text": "Looking"}, {"do": "done", "text": "It is 30 degrees."})
    async with Rig([reply]) as rig:
        await rig.order("how warm is it")
        assert [e["text"] for e in rig.of("card")] == ["Looking", "It is 30 degrees."]
        assert rig.of("card")[0]["near"] == [0, 0, 1000, 800]
        rig.engine.submit("bigger")
        assert not rig.engine.busy and len(rig.of("card")) == 3 and len(rig.model.requests) == 1


async def test_resizing_the_card_leaves_a_question_open():
    async with Rig([say({"do": "say", "text": "Ready to go"}, {"do": "click", "id": 5}, {"do": "done"})]) as rig:
        rig.engine.submit("tell me, then finish the mail")
        await rig.until_asked()
        rig.engine.submit("make that bigger")
        assert rig.engine.waiting_for == "confirm" and rig.done == []
        rig.engine.submit("yes")
        assert (await rig.finish())["ok"] and rig.done == ["click Send"]


# --------------------------------------------------------------- the pointer


async def test_the_pointer_goes_first_and_clicks_after_the_yes():
    async with Rig() as rig:
        rig.engine.submit("press send")
        await rig.until_asked()
        (there,) = rig.of("pointer")
        assert there["act"] == "" and there["at"] == list(rig.platform.named("Send").rect.center)
        rig.engine.decide(True)
        await rig.finish()
        assert [e["act"] for e in rig.of("pointer")] == ["", "left"]


async def test_no_click_is_shown_for_a_no_or_for_typing():
    async with Rig() as rig:
        rig.engine.submit("press send")
        await rig.until_asked()
        rig.engine.decide(False)
        await rig.finish()
        await rig.order("set subject to lunch")
        assert [e["act"] for e in rig.of("pointer")] == ["", ""]


async def test_the_pointer_aims_at_the_part_that_can_be_seen():
    async with Rig() as rig:
        rig.platform.add(button("Wide", rect=Rect(900, 100, 5000, 20)))
        await rig.order("press wide")
        assert rig.of("pointer")[0]["at"] == [950, 110]


def test_the_pointer_glides_then_clicks_then_goes_home():
    glide = Glide((0, 0))
    assert glide.at(0) is None
    glide.go(-600, 300, "", 1.0)
    glide.go(-600, 300, "left", 1.01)  # the same journey, not a second one
    start, middle = glide.at(1.0), glide.at(1.13)
    assert (start.x, start.y) == (0, 0) and -600 < middle.x < 0 and middle.ring is None
    there = glide.at(1.3)
    assert (there.x, there.y) == (-600, 300) and there.ring is not None
    glide.rest(1.3)
    assert glide.at(1.3 + REST_SECONDS / 2).alpha == 1 and glide.at(1.3 + REST_SECONDS / 2).ring is None
    glide.home = (400, 0)  # the bubble has moved meanwhile
    back = glide.at(1.3 + REST_SECONDS + RETURN_SECONDS * 0.9)
    assert 200 < back.x < 400 and 0 < back.alpha < 1
    assert glide.at(9) is None
    glide.go(50, 50, "", 10.0)
    assert (glide.at(10.0).x, glide.at(10.0).y) == (400, 0)  # comes out of the bubble again


def test_a_new_order_turns_the_pointer_round_on_its_way_home():
    glide = Glide((0, 0))
    glide.go(1000, 0, "", 0.0)
    glide.at(1.0)
    glide.rest(1.0)
    there = glide.at(1.0 + REST_SECONDS + RETURN_SECONDS / 2).x
    assert 0 < there < 1000
    glide.go(1000, 0, "left", 2.1)
    assert abs(glide.at(2.1).x - there) < 5


def test_a_click_where_it_already_is_shows_at_once():
    glide = Glide((0, 0))
    glide.go(100, 100, "", 0.0)
    glide.at(2.0)
    glide.go(100, 100, "left", 2.0)
    assert glide.at(2.01).ring is not None


def test_the_pointer_never_falls_far_behind():
    glide = Glide((0, 0))
    for n in range(12):
        glide.go(1500 * (n % 2), 40 * n, "left", 0.0)
    for step in range(200):
        glide.at(step / 100)
        if not glide._legs:
            break
    assert step / 100 <= MAX_LAG + 0.02


# ------------------------------------------------------------------ geometry

LEFT = (-1080, 0, 1080, 1920)


def test_notes_keep_off_their_element_each_other_and_the_edge():
    target = (-200, 100, 120, 30)  # no room on the right
    first = note_spot(target, (240, 40), LEFT, [target], 60)
    assert inside(first, LEFT) == first and not overlap(first, target) and first[0] < target[0]
    second = note_spot(target, (240, 40), LEFT, [target, first], 60)
    assert not overlap(second, first) and not overlap(second, target)


def test_an_arrow_runs_from_the_note_to_the_edge_of_the_element():
    points = arrow((300, 100, 100, 40), (0, 100, 100, 40))
    assert points[:2] == (300, 120) and points[-2:] == (100, 120)
    assert arrow((50, 100, 100, 40), (0, 100, 100, 40)) is None


def test_the_card_is_beside_the_window_or_in_its_corner():
    beside = card_spot((300, 200), (-1060, 300, 600, 400), LEFT, 20)
    assert beside == (-440, 500, 300, 200)
    over = card_spot((300, 200), LEFT, LEFT, 20)
    assert over == (-320, 1700, 300, 200)
    note = (-300, 1750, 100, 40)
    assert not overlap(card_spot((300, 200), LEFT, LEFT, 20, [note]), note)
    assert inside(card_spot((300, 200), None, LEFT, 20), LEFT)


# ---------------------------------------------------------- the user's mouse


def feed(moves, *, start=0.5, every=0.01, own=0):
    """`moves` are steps in pixels, after the mouse has lain still for `start` seconds."""
    it, x, now = Takeover(), 0.0, 0.0
    while now < start:
        assert not it.feed(now, (0, 0, own), True)
        now += every
    for step in moves:
        x += step
        now += every
        if it.feed(now, (x, 0, own), True):
            return True
    return False


def test_a_hand_on_the_mouse_takes_over():
    assert feed([6] * 40)
    assert feed([9, -9] * 20)  # shaking it
    assert feed([60] * 20)


def test_knocks_jumps_and_groundjumps_own_moves_do_not():
    assert not feed([5] * 8 + [0] * 60)  # short
    assert not feed([1] * 50)  # hardly moves
    assert not feed([900] + [0] * 60)  # a program put it there
    it = Takeover()
    for n in range(200):  # its own drag
        assert not it.feed(n / 100, (n * 10, 0, n), True)


def test_the_hand_that_gave_the_order_gets_a_moment():
    it, x = Takeover(), 0
    fired = None
    for n in range(300):
        x += 8
        if it.feed(n / 100, (x, 0, 0), True):
            fired = n / 100
            break
    assert fired and 1.0 <= fired <= 1.4  # but it cannot be held off for ever
    assert not any(Takeover().feed(n / 100, (n * 9, 0, 0), False) for n in range(100))


async def test_moving_the_mouse_stops_the_task_and_says_why(monkeypatch):
    monkeypatch.setattr(takeover, "ARM_AFTER", 0.2)  # the moment itself is tested above, on a clock of its own
    x = 0

    def pointer():
        nonlocal x
        x += 9
        return x, 0, 0

    async with Rig([say({"do": "wait", "ms": 9000})]) as rig:
        watch = MouseWatch(pointer, lambda: rig.engine.working, lambda: rig.engine.stop("You moved the mouse."))
        try:
            started = time.monotonic()
            end = await rig.order("wait for it")
            assert end["state"] == "stopped" and end["text"] == "Stopped. You moved the mouse."
            assert time.monotonic() - started < 3
            rig.engine.submit("press send")  # waiting for a yes: the mouse is the user's
            await rig.until_asked()
            await asyncio.sleep(0.8)  # more than twice as long as it takes while a task works
            assert rig.engine.waiting_for == "confirm"
        finally:
            watch.close()
