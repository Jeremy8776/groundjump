"""Where a drawing goes: in an app or over it, and beside what the user is reading."""

import pytest
from helpers import Rig, say
from PIL import Image, ImageDraw

from groundjump.core import safety
from groundjump.core.actions import Action, ActionError, parse_action
from groundjump.core.drawing import PAPER, within
from groundjump.core.elements import Element, Rect, Snapshot, Window
from groundjump.core.screens import Screen
from groundjump.core.space import GOOD, choose, free_place
from groundjump.core.surface import APP, EITHER, SCREEN, answered, surface, wish
from groundjump.models.base import ModelCaps
from groundjump.platform.base import PlatformError, Sight
from groundjump.platform.mock import MockPlatform, button

LINE = "M100 100 L500 100"
NOTEPAD = Snapshot(Window(1, "Story - Notepad", "notepad"), [], [Window(2, "Untitled - Paint", "mspaint")])
PAINT = Snapshot(Window(2, "Untitled - Paint", "mspaint"), [], [Window(2, "Untitled - Paint", "mspaint")])
KRITA = Snapshot(Window(3, "Krita", "krita"), [], [])

# --------------------------------------------------------- in the app or over it


@pytest.mark.parametrize(("text", "snap", "expected"), [
    ("draw a house", NOTEPAD, SCREEN), ("draw a house in Paint", NOTEPAD, APP), ("open Paint and draw a house", NOTEPAD, APP),
    ("draw a house on my screen", PAINT, SCREEN), ("draw a house on my second screen", NOTEPAD, SCREEN),
    ("sketch a cat with the brush", KRITA, APP), ("draw a cat on the canvas", KRITA, APP), ("draw a cat on a new layer", KRITA, APP),
    ("draw a cat", PAINT, EITHER), ("draw a cat", KRITA, EITHER), ("draw a cat on top of this", PAINT, SCREEN),
    ("draw a tree, not in Paint", PAINT, SCREEN), ("don't draw on the screen, use Paint", NOTEPAD, APP),
    ("draw a moustache on this photo", NOTEPAD, SCREEN), ("draw a moustache on this photo", KRITA, APP),
    ("draw a house in Paint on my left screen", NOTEPAD, APP), ("use the app's own tools to draw a tree", PAINT, APP),
    ("draw a circle around the total in the document", PAINT, ""), ("draw an arrow to Save", NOTEPAD, ""),
    ("draw a circle around the total with the brush", PAINT, APP), ("write Andrew an email", PAINT, ""),
])  # fmt: skip
def test_the_words_decide(text, snap, expected):
    assert surface(text, snap) == expected


def test_a_correction_needs_no_word_for_drawing():
    assert surface("no, in Paint", NOTEPAD, drawing=True) == APP and surface("no, in Paint", NOTEPAD) == ""
    assert surface("make the roof red", PAINT, drawing=True) == ""
    assert answered("in the app", PAINT) == APP and answered("just over it", PAINT) == SCREEN and answered("hm", PAINT) == ""


def canvas(app="mspaint"):
    made = MockPlatform([Element(0, "pane", "Canvas", rect=Rect(100, 100, 500, 400))], title="Untitled - Paint", app=app)
    return made


DRAW, PAINTS, DONE = {"do": "draw", "path": LINE}, {"do": "paint", "id": 1, "path": LINE}, {"do": "done"}


async def test_the_model_is_held_to_the_app():
    async with Rig([say(DRAW, DONE), say(PAINTS, DONE)], platform=canvas()) as rig:
        await rig.order("draw a line in Paint")
        assert rig.of("draw") == [] and rig.done == ["paint [[(150, 150), (350, 150)]]"]
        assert "belongs in the app" in rig.model.requests[0].user and "in the app itself" in rig.model.requests[1].user
        assert not rig.of("confirm")


async def test_the_model_is_held_to_the_screen():
    async with Rig([say(PAINTS, DONE), say(DRAW, DONE)], platform=canvas()) as rig:
        await rig.order("draw a line on my screen")
        assert rig.done == [] and len(rig.of("draw")) == 1


async def test_when_it_is_not_clear_the_user_is_asked_once():
    replies = [say(DRAW, DONE), say(PAINTS, DONE), say({**PAINTS, "path": "M1 1 L9 9"}, DONE)]
    async with Rig(replies, platform=canvas()) as rig:
        rig.engine.submit("draw a line")
        assert "in Untitled - Paint itself" in (await rig.until_asked()).replace("Draw in", "in")
        rig.engine.submit("in the app please")
        await rig.finish()
        assert len(rig.done) == 1 and not rig.of("draw")
        await rig.order("draw another one")
        assert len(rig.done) == 2 and len(rig.of("question")) == 1


async def test_drawing_with_the_mouse_elsewhere_needs_one_yes():
    second = {**PAINTS, "path": "M1 1 L9 9"}
    async with Rig([say(PAINTS, second, DONE)], platform=canvas("chrome")) as rig:
        rig.engine.submit("draw a line on the canvas")
        assert "draw with the mouse" in await rig.until_asked()
        assert rig.done == []
        rig.engine.submit("yes")
        await rig.finish()
        assert len(rig.done) == 2 and len(rig.of("confirm")) == 1


async def test_a_line_never_starts_on_a_button():
    async with Rig([say(PAINTS, DONE), say({"do": "done"})], platform=canvas()) as rig:
        rig.platform.add(button("Delete layer", rect=Rect(140, 140, 40, 40)))
        await rig.order("draw a line in Paint")
        assert rig.done == [] and 'start on button "Delete layer"' in rig.model.requests[1].user


BY_SIGHT = {"do": "paint", "x": 90, "y": 110, "to_x": 910, "to_y": 900, "path": LINE}


def painter():
    """Like an egui app: buttons, and a canvas without a name that says it can be clicked."""
    app = MockPlatform([button(name, rect=Rect(10, 10 + 25 * n, 80, 20)) for n, name in enumerate(("Brush", "Red", "Save as"))], title="Art", app="photocraft")
    app.add(Element(0, "custom", rect=Rect(100, 100, 800, 600), actions=frozenset({"click"})))
    return app


async def test_a_picture_comes_by_itself_after_work_by_sight():
    """In PhotoCraft every second turn only asked for a picture. Now one "look" is enough."""
    lines = [{**BY_SIGHT, "path": f"M1 1 L{n} 9"} for n in (200, 300, 400)]
    async with Rig([say({"do": "look"}), *map(say, lines), say(DONE)], platform=painter(), caps=ModelCaps(vision=True)) as rig:
        assert (await rig.order("draw a house with the brush"))["ok"]
        assert len(rig.done) == 3 and rig.of("confirm") == []
        assert [r.picture is not None for r in rig.model.requests] == [False, True, True, True, True]
        assert "nothing in the list" not in rig.model.requests[-1].user


async def test_work_by_sight_without_a_picture_gets_one_at_once():
    async with Rig([say(BY_SIGHT), say(BY_SIGHT, DONE)], platform=painter(), caps=ModelCaps(vision=True)) as rig:
        assert (await rig.order("draw a house with the brush"))["ok"]
        assert len(rig.done) == 1 and rig.model.requests[1].picture


async def test_a_canvas_that_can_be_clicked_is_still_a_canvas():
    by_id = [{"do": "paint", "id": 4, "path": f"M1 1 L{n} 9"} for n in (200, 300)]
    async with Rig([say(*by_id, DONE)], platform=painter()) as rig:
        assert (await rig.order("draw a house with the brush"))["ok"]
        assert len(rig.done) == 2 and rig.of("confirm") == []


def test_a_small_thing_that_can_be_clicked_is_not_a_canvas():
    window = Window(1, "Art", "photocraft", rect=Rect(0, 0, 1000, 800))
    swatch = Element(1, "custom", rect=Rect(10, 10, 40, 40), actions=frozenset({"click"}))
    verdict = safety.check(Action("paint", id=1, path=LINE), safety.Context(Snapshot(window, [swatch]), window, swatch))
    assert verdict.level == safety.CONFIRM


def test_painting_is_never_allowed_among_files_and_never_leaves_the_canvas():
    files = Window(1, "Documents", "explorer")
    verdict = safety.check(Action("paint", id=1, path=LINE), safety.Context(Snapshot(files), files))
    assert verdict.level == safety.BLOCK
    area = Rect(-500, 20, 200, 100)
    (stroke,) = within("M-900 -900 L5000 5000", area)
    assert stroke == [(-500, 20), (-301, 119)]
    with pytest.raises(ActionError):
        parse_action({"do": "paint", "path": LINE})


async def test_a_drawing_on_another_screen_does_not_move_the_window_there():
    async with Rig([say({"do": "window", "to": "left"}), say(DRAW, DONE)], platform=canvas("notepad")) as rig:
        rig.platform.monitors = [MAIN, SIDE]
        await rig.order("draw a sun on my left screen")
        assert rig.done == [] and len(rig.of("draw")) == 1
        assert 'With "left screen" the user means "screen":2.' in rig.model.requests[0].user


async def test_changing_back_to_an_earlier_colour_is_not_going_in_circles():
    red, black = {"do": "click", "id": 2}, {"do": "click", "id": 3}
    lines = [{**PAINTS, "path": f"M1 1 L{n} 9"} for n in (20, 30, 40)]
    async with Rig([say(red, lines[0], black, lines[1], red, lines[2], DONE)], platform=canvas()) as rig:
        for x, name in ((200, "Red"), (300, "Black")):
            rig.platform.add(button(name, rect=Rect(x, 20, 50, 40)))
        assert (await rig.order("draw a house in Paint"))["ok"]
        assert [d for d in rig.done if d.startswith("click")] == ["click Red", "click Black", "click Red"]


@pytest.mark.parametrize(("at", "screen", "order", "expected"), [
    ("top_left", "", "draw a house", ("", "")), ("top_right", "", "draw a star in the top right corner", ("top_right", "")),
    ("left", "2", "draw a sun on my left screen", ("", "2")), ("window", "", "draw a house on my screen", ("", "")),
    ("window", "1", "draw a line between the two pictures", ("window", "")), ("middle", "", "draw it in the middle", ("middle", "")),
    ("right", "2", "draw it on the right half of screen 2", ("right", "2")), ("window", "", "draw a moustache on this photo", ("window", "")),
])  # fmt: skip
def test_a_place_the_user_never_named_is_left_out(at, screen, order, expected):
    assert wish(at, screen, [order]) == expected


# ------------------------------------------------------------------ a free place

MAIN = Screen(Rect(0, 0, 1600, 900), Rect(0, 0, 1600, 860), True)
SIDE = Screen(Rect(-900, 0, 900, 1600), Rect(-900, 0, 900, 1560))


def page(screen, *texts, windows=None):
    """A screen with a full-size white window and lines of text in these parts of it."""
    picture = Image.new("RGB", (screen.work.w, screen.work.h), "white")
    draw = ImageDraw.Draw(picture)
    for part in texts:
        for y in range(part.y, part.y + part.h, 12):
            draw.line([(part.x, y), (part.x + part.w, y)], fill="black", width=5)
    return Sight(picture, screen.work, [screen.work] if windows is None else windows)


def desk(**sights):
    made = MockPlatform([], title="Story")
    made.monitors = [s for s in (MAIN, SIDE) if s is MAIN or "side" in sights]
    made.window = Window(1, "Story", "notepad", rect=MAIN.work)
    made.sights = {s: sights[name] for name, s in (("main", MAIN), ("side", SIDE)) if name in sights}
    return made, made.snapshot()


STORY = Rect(20, 20, 800, 820)
FULL = Rect(0, 0, 1600, 860)


def test_it_goes_beside_the_story():
    it, snap = desk(main=page(MAIN, STORY))
    place = choose(it, snap, "", None)
    assert not place.shared(STORY) and MAIN.work.contains(place) and place.w >= GOOD
    assert place.h == round(place.w * PAPER[1] / PAPER[0])


def test_without_room_it_goes_to_another_screen_and_then_to_a_corner():
    full = page(MAIN, FULL)
    it, snap = desk(main=full, side=page(SIDE, Rect(0, 0, 900, 700)))
    place = choose(it, snap, "", None)
    assert SIDE.work.contains(place) and place.y >= 700
    it, snap = desk(main=full, side=page(SIDE, Rect(0, 0, 900, 1560)))
    assert SIDE.work.contains(choose(it, snap, "", None))
    it, snap = desk(main=full)
    corner = choose(it, snap, "", None)
    assert corner.x >= 800 and corner.y >= 430


def test_a_part_of_the_desktop_without_windows_is_free_even_with_a_photo_on_it():
    busy = page(MAIN, FULL, windows=[Rect(0, 0, 900, 860)])
    assert free_place(busy, (0, 0), 600).x >= 900
    assert free_place(page(MAIN, FULL), (0, 0), 600) is None


def test_the_users_own_choice_wins():
    it, snap = desk(main=page(MAIN, FULL), side=page(SIDE))
    assert MAIN.work.contains(top := choose(it, snap, "top_right", None)) and top.x >= 800 and top.y < 430
    assert SIDE.work.contains(choose(it, snap, "", SIDE)) and SIDE.work.contains(choose(it, snap, "bottom", SIDE))
    assert choose(it, snap, "window", None) == MAIN.work
    it.monitors = [MAIN]
    with pytest.raises(PlatformError, match="not connected"):
        choose(it, snap, "", SIDE)


async def test_every_part_of_a_picture_lands_on_the_same_paper():
    it, _ = desk(main=page(MAIN, STORY), side=page(SIDE))
    reply = say(DRAW, {**DRAW, "colour": "blue"}, DONE)
    async with Rig([reply, say({**DRAW, "screen": 2}, DONE), say({**DRAW, "screen": "top"}), say(DONE)], platform=it) as rig:
        await rig.order("draw a house")
        first, second = rig.of("draw")
        assert first["area"] == second["area"] and not Rect(*first["area"]).shared(STORY)
        await rig.order("draw it on my other screen instead")
        assert rig.of("draw")[-1]["area"][0] < 0
        await rig.order("draw it on the top screen")
        assert len(rig.of("draw")) == 3 and "not clear which screen" in rig.model.requests[-1].user
