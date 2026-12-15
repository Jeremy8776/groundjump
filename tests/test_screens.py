"""Several screens: naming them, telling the model, and moving windows between them."""

import pytest
from helpers import Rig, say

from groundjump.core.actions import ActionError, parse_action
from groundjump.core.arrange import spoken_place
from groundjump.core.elements import Rect, Window
from groundjump.core.screens import (
    Screen,
    after,
    asks_about_screens,
    describe,
    find_screen,
    ordered,
    screen_at,
    spoken_names,
)


def screen(x, y, w, h, *, main=False, scale=1.0):
    return Screen(Rect(x, y, w, h), Rect(x, y, w, h - 48), main, scale)


MAIN, LEFT, RIGHT = screen(0, 0, 2560, 1440, main=True), screen(-1080, 0, 1080, 1920), screen(2560, 0, 1920, 1080)
ROW = ordered([RIGHT, LEFT, MAIN])
OVER = screen(300, -1080, 1920, 1080, scale=1.5)  # above the main one, not lined up with it
STACK = ordered([MAIN, OVER])


def test_the_main_one_comes_first_then_left_to_right():
    assert ROW == [MAIN, LEFT, RIGHT]


@pytest.mark.parametrize(("name", "expected"), [
    ("left screen", LEFT), ("the right monitor", RIGHT), ("my second screen", LEFT), ("screen 3", RIGHT), ("3", RIGHT),
    ("screen number two", LEFT), ("middle display", MAIN), ("main screen", MAIN), ("portrait screen", LEFT),
    ("biggest screen", MAIN), ("other screen", RIGHT), ("screen to the left", LEFT), ("screen on the right", RIGHT),
    ("top screen", None), ("landscape screen", None), ("smallest screen", None), ("screen 4", None), ("screen above", None), ("", None),
])  # fmt: skip
def test_names_in_a_row_of_three(name, expected):
    assert find_screen(name, ROW, MAIN) == expected


def test_names_depend_on_where_you_are_and_on_the_layout():
    assert find_screen("screen to the left", ROW, RIGHT) == MAIN and find_screen("left screen", ROW, RIGHT) == LEFT
    assert find_screen("top screen", STACK, MAIN) == OVER and find_screen("screen below", STACK, OVER) == MAIN
    assert find_screen("left screen", STACK, MAIN) is None  # none of the two is on the left
    assert find_screen("left screen", [MAIN], MAIN) is None and after(MAIN, [MAIN]) is None
    assert after(RIGHT, ROW) == LEFT


def test_a_window_is_on_the_screen_that_shows_most_of_it():
    assert screen_at(Rect(-300, 10, 500, 500), ROW) == LEFT
    assert screen_at(Rect(0, 0, 0, 0), ROW) is None and screen_at(None, ROW) is None


def test_what_the_user_is_told():
    text = describe(ROW, LEFT)
    assert "You have 3 screens." in text and "2. The screen left of the main one, 1080 x 1920, portrait" in text
    assert text.endswith("This window is on the screen left of the main one.")
    assert "above the main one, 1920 x 1080, scaled to 150%" in describe(STACK)
    assert describe([MAIN]) == "You have one screen, 2560 x 1440." and "cannot tell" in describe([])


def test_the_model_is_told_which_number_a_name_stands_for():
    said = spoken_names("put chrome on my left screen and notes on screen 3 or the top screen", ROW, MAIN)
    assert said == 'With "left screen" the user means "screen":2. With "screen 3" the user means "screen":3.'
    assert spoken_names("put this on the left", ROW, MAIN) == ""


@pytest.mark.parametrize("words", [
    "how many screens do i have", "what screens do i have", "which monitors are connected", "what screen is this on",
    "which screen am i on", "list my screens",
])  # fmt: skip
def test_questions_about_screens(words):
    assert asks_about_screens(words) and not asks_about_screens(words + " and why")


@pytest.mark.parametrize(("words", "expected"), [
    ("put this on the left screen", ("", "", "left screen")), ("move chrome to screen 2", ("", "chrome", "screen 2")),
    ("put this on the left half of my second screen", ("left", "", "second screen")),
    ("maximise this on the right monitor", ("maximise", "", "right monitor")),
    ("move notes to the top right corner of the main screen", ("top_right", "notes", "main screen")),
    ("put this on the screen to the left", ("", "", "screen to the left")),
    ("move this over to the other screen", ("next_screen", "", "")), ("put this on the left", ("left", "", "")),
    ("minimise this", ("minimise", "", "")), ("draw a tree on my second screen", None),
])  # fmt: skip
def test_orders_that_name_a_screen(words, expected):
    assert spoken_place(words) == expected


def on_three_screens(*replies):
    made = Rig(list(replies))
    made.platform.monitors = list(ROW)
    made.platform.window = Window(1, "Mail", "mail", rect=Rect(100, 100, 800, 600))
    return made


async def test_windows_move_and_questions_are_answered_without_the_model():
    async with on_three_screens() as it:
        await it.order("Put this on the left screen, please")
        await it.order("put this on the right half of screen three")
        assert it.done == ["Mail on 2", "right Mail on 3"]
        await it.order("what screens do I have?")
        assert "3 screens" in it.of("card")[-1]["text"] and "on the main screen" in it.of("card")[-1]["text"]
        await it.order("put this on the top screen")
        assert "not sure which screen" in it.of("card")[-1]["text"] and len(it.done) == 2
        assert not it.model.requests


async def test_the_model_knows_the_screens_and_a_removed_one_is_an_error():
    reply = say({"do": "window", "screen": 2, "title": "Notes"}, {"do": "window", "to": "left", "screen": "right", "title": "Mail"}, {"do": "done"})
    async with on_three_screens(reply, say({"do": "window", "screen": 3}), say({"do": "done"})) as it:
        it.platform.others = [Window(2, "Notes", "notes", rect=Rect(2600, 0, 500, 500))]
        await it.order("tidy up my windows")
        seen = it.model.requests[0].user
        assert "screens: 1 = main, 2560 x 1440; 2 = left of the main one" in seen
        assert '"Notes" (screen 3)' in seen and "app=mail (screen 1)" in seen
        assert it.done == ["Notes on 2", "left Mail on 3"]
        it.platform.monitors = [MAIN]
        await it.order("and the rest of them")
        assert "not clear which screen" in it.model.requests[-1].user and "screens: 1 = main" in it.model.requests[-1].user


def test_the_fields_of_the_window_action():
    assert parse_action({"do": "window", "screen": 2}).screen == "2"
    assert parse_action({"do": "window", "to": "next_screen", "screen": 2}).to == ""
    with pytest.raises(ActionError):
        parse_action({"do": "window"})
