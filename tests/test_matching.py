"""Names that also say what kind of element is meant."""

from groundjump.core.elements import Element
from groundjump.core.matching import find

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
