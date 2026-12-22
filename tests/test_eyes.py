"""Clicks by sight inside the engine: learning how a model points, the second look, and the picture checks."""

import io
import json
from dataclasses import replace

import pytest
from helpers import Rig, say
from PIL import Image, ImageDraw

from groundjump.core.actions import Action, ActionError, parse_action
from groundjump.core.calibrate import LAYOUT
from groundjump.core.elements import Element, Rect
from groundjump.core.eyes import Eyes
from groundjump.core.picture import differs, fit
from groundjump.core.pointing import Convention
from groundjump.models.base import ModelCaps
from groundjump.platform.base import Shot
from groundjump.platform.mock import MockPlatform

SEES = ModelCaps(vision=True)
DONE = {"do": "done"}
OFF = {"learn": False, "closer": False}


class Canvas(MockPlatform):
    """A window that shows nothing in its list. `at`: where its one red dot is. A click on the dot moves it on."""

    def __init__(self, *places: tuple[int, int]) -> None:
        super().__init__([], title="Game", app="game")
        self.places, self.shots, self.at_click = list(places), 0, None
        self.under_pointer = Element(0, "button", "Dot", actions=frozenset({"click"}))

    def capture(self) -> Shot:
        self.shots += 1
        image = Image.new("RGB", (1000, 800), "white")
        x, y = self.places[0]
        ImageDraw.Draw(image).ellipse((x - 10, y - 10, x + 10, y + 10), fill="red")
        return Shot(image, self.window.rect)

    def click_at(self, x, y, how, cancel):
        super().click_at(x, y, how, cancel)
        if len(self.places) > 1 and abs(x - self.places[0][0]) <= 10 and abs(y - self.places[0][1]) <= 10:
            self.places.pop(0)


def at(x: float, y: float, label: str = "the red dot") -> dict:
    return {"do": "click_at", "x": x, "y": y, "label": label}


def pointing_in(unit: str):
    """Calibration answers of a model that points in this unit."""
    for (w, h), (fx, fy) in LAYOUT:
        across, down = fit(w, h, SEES.max_image_edge, SEES.max_image_tokens)
        yield say(at(fx * across, fy * down) if unit == "pixels" else at(fx * 1000, fy * 1000))


async def test_a_model_learns_to_point_once_and_is_remembered(tmp_path):
    memory = tmp_path / "pointing.json"
    wide, high = fit(1000, 800, SEES.max_image_edge, SEES.max_image_tokens)
    for first in (True, False):
        screen = Canvas((480, 240), (700, 700))
        replies = [*(pointing_in("pixels") if first else ()), say(at(0.48 * wide, 0.3 * high), DONE)]
        async with Rig(replies, platform=screen, caps=SEES, eyes=Eyes(memory, closer=False)) as rig:
            if not first:
                rig.engine.eyes.meet(rig.model)
            assert (await rig.order("hit the dot"))["ok"]
            assert rig.engine.eyes.convention == Convention("pixels")
            assert rig.done == ["click_at 480,240"]
            assert len(rig.model.requests) == (5 if first else 1)
    assert list(json.loads(memory.read_text()).values()) == [["pixels", False]]


async def test_a_model_that_cannot_point_never_clicks_by_sight(tmp_path):
    memory = tmp_path / "pointing.json"
    blind = [say(at(500, 500))] * len(LAYOUT)
    async with Rig([*blind, say(at(480, 240), DONE)], platform=Canvas((480, 240)), caps=SEES, eyes=Eyes(memory)) as rig:
        await rig.order("hit the dot")
        assert rig.done == [] and rig.model.caps.points is False
        asked = rig.model.requests[len(LAYOUT)]
        assert asked.picture and '"click_at"' not in asked.system and "cannot click in it" in asked.user
        assert "cannot point at pictures" in rig.model.requests[len(LAYOUT) + 1].user
    assert list(json.loads(memory.read_text()).values()) == [None]


async def test_unreadable_memory_means_learning_again(tmp_path):
    memory = tmp_path / "pointing.json"
    memory.write_text("{oops")
    async with Rig([*pointing_in("norm1000"), say(at(480, 300), DONE)], platform=Canvas((480, 240)), caps=SEES, eyes=Eyes(memory)) as rig:
        rig.engine.eyes.closer = False
        rig.engine.eyes.meet(rig.model)
        await rig.order("hit the dot")
        assert rig.engine.eyes.convention == Convention("norm1000") and len(rig.done) == 1


async def test_a_new_order_ends_the_learning():
    async with Rig([*pointing_in("norm1000")], platform=Canvas((480, 240)), caps=SEES, eyes=Eyes(), delay=0.02) as rig:
        rig.engine.submit("hit the dot")
        await rig.until(lambda: rig.model.requests)
        rig.engine.submit("scroll down")
        await rig.finish()
        assert rig.done[0] .startswith("scroll down") and rig.model.closed_early >= 1


async def test_the_second_look_moves_the_click_onto_the_target():
    """The first answer is 30 pixels off. The second is made in a 256 pixel piece around it."""
    screen = Canvas((480, 240), (100, 100))
    first = (510, 240)
    inside = ((480 - (first[0] - 128)) / 255 * 1000, (240 - (first[1] - 128)) / 255 * 1000)
    replies = [say(at(first[0] / 999 * 1000, first[1] / 799 * 1000), DONE), say(at(*inside))]
    async with Rig(replies, platform=screen, caps=SEES, eyes=Eyes(learn=False)) as rig:
        assert (await rig.order("hit the dot"))["ok"]
        assert rig.done == ["click_at 480,240"]
        closer = rig.model.requests[1]
        assert "click the red dot" in closer.user and "enlarged" in closer.user and closer.picture
        assert closer.system == rig.model.requests[0].system  # so that it is still in the prompt cache


@pytest.mark.parametrize("reply", ["I do not know", say({"do": "done"})])
async def test_without_a_second_answer_the_first_one_counts(reply):
    async with Rig([say(at(480, 300), DONE), reply], platform=Canvas((480, 240)), caps=SEES, eyes=Eyes(learn=False)) as rig:
        await rig.order("hit the dot")
        assert rig.done == ["click_at 480,240"]


async def test_a_paid_model_gets_no_second_request():
    caps = ModelCaps(vision=True, paid=True, points=True)
    async with Rig([say(at(480, 300), DONE)], platform=Canvas((480, 240)), caps=caps, eyes=Eyes()) as rig:
        await rig.order("hit the dot")
        assert len(rig.model.requests) == 1 and len(rig.done) == 1


async def test_a_target_that_moved_is_not_clicked():
    screen = Canvas((480, 240))

    def then_it_moves(request):
        screen.places = [(700, 500)]
        return say(at(480, 300))

    async with Rig([then_it_moves, say(DONE)], platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("hit the dot")
        assert rig.done == [] and "looks different now" in rig.model.requests[1].user


async def test_the_model_is_told_when_a_click_by_sight_did_nothing(monkeypatch):
    monkeypatch.setattr("groundjump.core.looking.CHANGE_S", 0.05)
    screen = Canvas((480, 240), (200, 600))
    replies = [say(at(900, 900, "the dot in the corner")), say(at(480, 300)), say(DONE)]
    async with Rig(replies, platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("hit the dot")
        told = ["looks different since" in r.user for r in rig.model.requests]
        assert told == [False, True, False] and len(rig.done) == 2


async def test_the_next_picture_waits_for_a_slow_window():
    """The click shows only after a while, and the list of elements says nothing about it."""
    screen = Canvas((480, 240), (200, 600))
    late = {"n": 0}
    real = screen.capture

    def slow():
        shot = real()
        if screen.done and late["n"] < 3:
            late["n"] += 1
            return before
        return shot

    before = real()
    screen.capture = slow
    async with Rig([say(at(480, 300)), say(DONE)], platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("hit the dot")
        assert late["n"] == 3 and "looks different since" not in rig.model.requests[1].user


def test_a_blinking_cursor_is_not_a_change():
    plain, cursor, tick = (Image.new("RGB", (300, 200), "white") for _ in range(3))
    ImageDraw.Draw(cursor).rectangle((50, 50, 52, 80), fill="black")
    ImageDraw.Draw(tick).rectangle((50, 50, 60, 60), fill="black")
    assert not differs(plain, plain) and not differs(plain, cursor)
    assert differs(plain, tick) and differs(plain, plain.resize((10, 10)))


def test_other_spellings_of_a_click_by_sight():
    wanted = Action("click_at", x=10, y=20, label="Play")
    assert parse_action({"click_at": {"x": 10, "y": 20, "label": "Play"}}) == wanted
    assert parse_action({"do": "click", "x": 10, "y": 20, "label": "Play"}) == wanted
    assert parse_action({"do": "click", "x": 10, "y": 20, "name": "Play"}) == wanted
    assert parse_action({"do": "click", "id": 3, "x": 10, "y": 20}) == Action("click", id=3)
    assert parse_action({"click": {"id": 3}}) == Action("click", id=3)
    assert parse_action({"do": "click", "x": 10, "y": 20}) == Action("click_at", x=10, y=20)
    for bad in ({"click_at": 5}, {"x": 1}, {"do": "click", "x": 10}):
        with pytest.raises(ActionError):
            parse_action(bad)


def test_the_window_edges_survive_the_way_there_and_back():
    from groundjump.core.pointing import CANDIDATES, from_desktop, to_desktop

    rect = Rect(-200, 40, 2560, 1400)
    for convention in CANDIDATES:
        for point in ((-200, 40), (2359, 1439), (1001, 333)):
            assert to_desktop(*from_desktop(point, (960, 525), rect, convention), (960, 525), rect, convention) == point


async def test_a_click_without_a_label_counts_only_where_the_target_can_be_read():
    nameless = {"do": "click_at", "x": 480, "y": 300}
    for readable in (True, False):
        screen = Canvas((480, 240))
        if not readable:
            screen.under_pointer = None
        async with Rig([say(nameless, DONE), say(DONE)], platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
            await rig.order("hit the dot")
            assert bool(rig.done) is readable and rig.of("confirm") == []
            if not readable:
                assert 'in "label" what it is' in rig.model.requests[1].user


async def test_done_after_a_lost_line_is_not_believed():
    async with Rig([say({"do": "click"}, DONE), say({"do": "click", "id": 7}, DONE)]) as rig:
        assert (await rig.order("make it bold, whatever it takes"))["ok"]
        assert rig.done == ["click Bold"] and len(rig.model.requests) == 2


async def test_a_place_with_another_name_is_not_clicked():
    """The system knows what is there, so a slip of the eye costs a turn and not a wrong click."""
    screen = Canvas((480, 240))
    screen.under_pointer = Element(0, "button", "Top left", actions=frozenset({"click"}))
    wrong = at(480, 300, "middle left square")
    async with Rig([say(wrong, DONE), say(wrong, DONE), say(at(480, 300, "Top left"), DONE)], platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("hit the middle left square")
        assert 'pointed at button "Top left"' in rig.model.requests[1].user
        assert len(rig.model.requests) == 3 and len(rig.done) == 1
    async with Rig([say(at(480, 300, "the top left square"), DONE)], platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("hit the top left square")
        assert len(rig.model.requests) == 1


async def test_a_window_that_is_still_opening_is_not_shown_to_the_model():
    screen = Canvas((100, 100), (480, 240))
    real, opening = screen.capture, [0, 1]

    def capture():
        if opening:
            opening.pop()
            if not opening:
                screen.places.pop(0)
        return real()

    screen.capture = capture
    async with Rig([say(at(480, 300), DONE)], platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("hit the dot")
        assert len(rig.done) == 1 and len(rig.model.requests) == 1


# ---------------------------------------------------------------- a closer look

def part(x: float, y: float, to_x: float, to_y: float) -> dict:
    return {"do": "look", "x": x, "y": y, "to_x": to_x, "to_y": to_y}


async def test_a_part_of_the_picture_comes_enlarged_and_a_click_in_it_lands():
    replies = [say(part(400, 200, 600, 400)), say(at(500, 500), DONE)]
    async with Rig(replies, platform=Canvas((500, 240)), caps=SEES, eyes=Eyes(**OFF)) as rig:
        assert (await rig.order("hit the dot"))["ok"]
        whole, close = (Image.open(io.BytesIO(r.picture.data)) for r in rig.model.requests)
        red = [sum(image.convert("RGB").getchannel("G").histogram()[:100]) / (image.width * image.height) for image in (whole, close)]
        assert red[1] > 15 * red[0]  # the dot fills far more of it
        assert "only the part" in rig.model.requests[1].user and "only the part" not in rig.model.requests[0].user
        assert rig.done == ["click_at 500,240"]  # the middle of the part, not of the window


async def test_after_a_part_the_whole_window_comes_back():
    replies = [say(part(400, 200, 600, 400)), say({"do": "look"}), say(part(0, 0, 990, 990)), say(DONE)]
    async with Rig(replies, platform=Canvas((500, 240)), caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("what does it say?")
        first, close, whole, last = rig.model.requests
        assert (whole.picture.width, whole.picture.height) == (first.picture.width, first.picture.height)
        assert "not needed" not in whole.user and "only the part" not in whole.user
        assert "not needed" in last.user  # nearly all of the window is no closer look


async def test_a_part_of_a_window_that_has_moved_since_is_not_shown():
    screen = Canvas((500, 240))

    def moved() -> Shot:
        shot = Canvas.capture(screen)
        return Shot(shot.image, Rect(50, 0, 1000, 800)) if screen.shots > 2 else shot

    screen.capture = moved
    async with Rig([say(part(400, 200, 600, 400)), say(DONE)], platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("what does it say?")
        assert "whole window, because" in rig.model.requests[1].user


async def test_the_second_look_also_works_inside_a_part():
    # 600 x 600 of the window. The first answer in it is off, and the second look puts it right
    replies = [say(part(100, 0, 700, 750)), say(at(650, 430), DONE), say(at(388, 431))]
    async with Rig(replies, platform=Canvas((460, 240)), caps=SEES, eyes=Eyes(learn=False)) as rig:
        await rig.order("hit the dot")
        assert len(rig.model.requests) == 3
        x, y = map(int, rig.done[0].removeprefix("click_at ").split(","))
        assert abs(x - 460) <= 1 and abs(y - 240) <= 1


def test_a_part_needs_all_four_corners():
    assert parse_action({"do": "look"}).x is None
    with pytest.raises(ActionError, match="all of x"):
        parse_action({"do": "look", "x": 1, "y": 2})


@pytest.mark.parametrize(("wide", "told"), [(3840, True), (1000, False)])
async def test_a_model_is_told_when_its_picture_is_too_small_to_read(wide, told):
    screen = Canvas((500, 240))
    screen.window = replace(screen.window, rect=Rect(0, 0, wide, wide * 9 // 16))
    screen.capture = lambda: Shot(Image.new("RGB", (wide, wide * 9 // 16), "white"), screen.window.rect)
    async with Rig([say(part(100, 100, 200, 200)), say(DONE)], platform=screen, caps=SEES, eyes=Eyes(**OFF)) as rig:
        await rig.order("what does it say?")
        whole, close = rig.model.requests
        assert ("easily misread" in whole.user) is told and "easily misread" not in close.user
