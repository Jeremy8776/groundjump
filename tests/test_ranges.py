"""Sliders: what the model is told, which number an order means, and when moving one needs a yes."""

import math

import pytest
from helpers import Rig, say

from groundjump.core import safety
from groundjump.core.actions import Action
from groundjump.core.elements import Element, Rect, Snapshot, Window
from groundjump.core.ranges import Range
from groundjump.platform.mock import MockPlatform, button

DONE = {"do": "done"}
SET = Action("set", id=1, text="0")


def slider(name: str = "Brightness", value: str = "20 (0 to 100)") -> Element:
    return Element(0, "slider", name, value, actions=frozenset({"set"}))


@pytest.mark.parametrize(("scale", "words"), [
    (Range(40, 0, 100), "40 (0 to 100)"), (Range(0.3000001, 0, 1), "0.3 (0 to 1)"), (Range(65535, 0, 65535), "65535 (0 to 65535)"),
    (Range(40, 0, 100, label="40%"), "40% (0 to 100)"), (Range(2, 0, 3, label="Medium"), "Medium = 2 (0 to 3)"),
    (Range(45, 0, 300, label="0:45"), "0:45 = 45 (0 to 300)"), (Range(-0.0001, -5, 5), "0 (-5 to 5)"),
])  # fmt: skip
def test_what_the_model_is_told(scale, words):
    assert scale.words() == words


@pytest.mark.parametrize(("text", "scale", "goal"), [
    ("40", Range(0, 0, 100), 40), (" 40% ", Range(0, 0, 100), 40), ("40 percent", Range(0, 0, 100), 40), ("-2.5", Range(0, -5, 5), -2.5),
    ("40%", Range(0, 0, 1), 0.4), ("0.4", Range(0, 0, 1), 0.4), ("150%", Range(100, 10, 500, label="100%"), 150),
])  # fmt: skip
def test_a_number_in_words(text, scale, goal):
    assert scale.wanted(text) == pytest.approx(goal)


@pytest.mark.parametrize(("text", "scale", "says"), [
    ("120", Range(0, 0, 100), "only goes from 0 to 100"), ("half", Range(0, 0, 100), "a number from 0 to 100"),
    ("1,000", Range(0, 0, 5000), "a number"), ("", Range(0, 0, 100), "a number"), ("nan", Range(0, 0, 100), "a number"),
    ("40%", Range(0, 0, 65535), "not count in percent"), ("40%", Range(26214, 0, 65535, label="40%"), "not count in percent"),
])  # fmt: skip
def test_nothing_is_guessed(text, scale, says):
    with pytest.raises(ValueError, match=says):
        scale.wanted(text)


def test_a_scale_that_makes_no_sense_is_not_used():
    assert not Range(0, 0, 0).usable and not Range(1, 0, math.inf).usable and not Range(math.nan, 0, 1).usable


async def test_a_slider_moves_at_once_without_a_model():
    async with Rig(platform=MockPlatform([slider(), button("Apply")])) as rig:
        assert (await rig.order("set the brightness to 40%"))["ok"]
        assert rig.done == ["set Brightness=40%"] and rig.model.requests == []


async def test_pressing_never_means_a_slider():
    async with Rig([say(DONE)], platform=MockPlatform([slider(), button("Apply")])) as rig:
        await rig.order("press brightness")  # the middle of it would be a new value
        assert rig.done == [] and len(rig.model.requests) == 1


def check(element: Element, *, title: str = "Settings", app: str = "systemsettings", action: Action = SET) -> safety.Verdict:
    window = Window(1, title, app, rect=Rect(0, 0, 900, 700))
    return safety.check(action, safety.Context(Snapshot(window, [element]), window, element, element))


def test_sliders_that_need_a_yes():
    assert check(slider()).level == safety.ALLOW
    assert check(slider(""), title="User Account Control Settings", app="useraccountcontrolsettings").category == "security"
    assert check(slider("Level"), app="sechealthui").category == "security"
    assert check(slider("Slide to pay"), title="Shop", app="chrome").level == safety.CONFIRM
    assert check(slider("Volume"), title="How a firewall works - YouTube", app="chrome").level == safety.ALLOW


@pytest.mark.parametrize("action", [
    Action("click", id=1), Action("click_at", x=1, y=1, label="slider"), Action("drag", x=1, y=1, to_x=9, to_y=9, label="slider"),
    Action("scroll", id=1, dir="down"), Action("key", keys="down"), Action("key", keys="shift+end"),
])  # fmt: skip
def test_no_other_way_to_move_them_goes_unasked(action):
    guarded = {"title": "User Account Control Settings", "app": "useraccountcontrolsettings", "action": action}
    assert check(slider(""), **guarded).category == "security"
    assert check(slider("Slide to pay"), title="Shop", app="chrome", action=action).level == safety.CONFIRM
    assert check(slider(), action=action).level == safety.ALLOW


def test_leaving_a_slider_with_the_keyboard_needs_no_yes():
    assert check(slider("Slide to pay"), title="Shop", app="chrome", action=Action("key", keys="tab")).level == safety.ALLOW
