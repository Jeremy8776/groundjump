"""Names that also say what kind of element is meant."""

import pytest

from groundjump.core.elements import Element
from groundjump.core.matching import find, normalise, score

CELLS = [
    Element(n, "button", name, actions=frozenset({"click"})) for n, name in enumerate(["Top left", "Centre", "Bottom centre"], 1)
]


def found(query, elements=CELLS):
    element, _ = find(query, elements)
    return element and element.name


def test_a_name_copied_from_the_history_is_that_element_and_not_one_that_sounds_like_it():
    assert found('button "Centre"') == "Centre"
    assert found('button "Bottom centre"') == "Bottom centre"
    assert found('button "Centre"', [CELLS[0], CELLS[2]]) is None
    assert found('link "Centre"') is None


def test_the_kind_may_come_before_or_after_the_name():
    assert found("button centre") == found("the centre button") == "Centre"


def button(name):
    return Element(1, "button", name, actions=frozenset({"click"}))


@pytest.mark.parametrize(("said", "there"), [
    ("subscribe", "Unsubscribe"), ("follow", "Unfollow"), ("install", "Uninstall"), ("select", "Deselect"), ("activate", "Deactivate"),
    ("enable notifications", "Disable notifications"), ("increase indent", "Decrease indent"), ("import settings", "Export settings"),
    ("turn on notifications", "Turn off notifications"), ("start screen recording", "Stop screen recording"), ("maximise window", "Minimise window"),
    ("next tuesday", "Next Thursday"),
    ("save changes", "Don't save changes"), ("allow cookies", "Do not allow cookies"), ("continue", "Continue without saving"),
    ("chapter 12", "Chapter 13"), ("invoice 1042", "Invoice 1043"), ("14 March 2026", "15 March 2026"), ("chapter 1", "Chapter 10"),
])  # fmt: skip
def test_an_opposite_or_another_number_is_not_that_name(said, there):
    assert found(said, [button(there)]) is None
    assert found(there, [button(there)]) == there


@pytest.mark.parametrize(("said", "there"), [
    ("subscribe", "Subscribe"), ("preferances", "Preferences"), ("friend requests", "Friend request"), ("log in with google", "Login with Google"),
    ("open the file menu", "Open file menu"), ("change color scheme", "Change colour scheme"), ("save changes", "Save changes to file"),
    ("chapter 12", "Chapter 12: The Sea"), ("no thanks", "No, thanks"),
])  # fmt: skip
def test_a_misspelt_or_shortened_name_still_is(said, there):
    assert found(said, [button(there)]) == there


@pytest.mark.parametrize(("said", "there"), [
    ("align centre", "Align Center"), ("align center", "Align centre"), ("centre text", "Center text"), ("grey background", "Gray background"),
    ("grey", "Gray"), ("customise", "Customize"), ("colour", "Color"), ("dialogue", "Dialog"), ("favourites", "Favorites"),
])  # fmt: skip
def test_british_and_american_spellings_are_one_name(said, there):
    assert found(said, [button(there)]) == there and found(there, [button(said)]) == said


def test_the_spelling_on_screen_wins_when_both_are_there():
    assert found("press", [button("Great"), button("Grey")]) is None and found("gray", [button("Great"), button("Grey")]) == "Grey"


def test_a_curly_apostrophe_is_read_as_a_straight_one():
    assert normalise("Don\u2019t save changes") == normalise("Don't save changes")
    assert score(normalise("save changes"), normalise("Don\u2019t save changes")) == 0
