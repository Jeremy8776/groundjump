"""One yes covers the ordinary edits in a document, and nothing that reaches other people or cannot be undone."""

import pytest
from helpers import Rig, say

from groundjump.core.actions import Action
from groundjump.core.elements import Element, Rect, Snapshot, Window
from groundjump.core.safety import ALLOW, CONFIRM, Context, check
from groundjump.platform.mock import MockPlatform, button, field

B = frozenset({"click"})
SHARE = Element(7, "button", "Share", actions=B)
BULLETS = Action("type", text="Sales\nCosts\nPlans")
SLIDES = "docs.google.com/presentation/d/abc/edit"


def verdict(action, *, app="powerpnt", title="Deck - PowerPoint", target=None, focused=None, screen=(SHARE,), pid=5, id=1):
    window = Window(id, title, app, pid=pid)
    return check(action, Context(Snapshot(window, list(screen)), window, target, focused))


def bar(address):
    return Element(8, "edit", "Address and search bar", value=address)


def test_edits_in_a_document_share_one_question():
    edits = [
        verdict(BULLETS), verdict(Action("key", keys="enter")), verdict(Action("key", keys="delete")),
        verdict(Action("click", id=1), target=Element(1, "button", "", actions=B)),
        verdict(Action("click_at", x=1, y=1, label="title box")),
        verdict(Action("click", id=1), target=Element(1, "button", "Delete Slide", actions=B)),
        verdict(BULLETS, id=2),  # a dialog of the same program
    ]
    assert {v.level for v in edits} == {CONFIRM} and {v.grant for v in edits} == {"edit:powerpnt:5"}
    assert all(v.lasting and "until you quit" in v.reason for v in edits)
    assert verdict(Action("type", text="Sales")).level == ALLOW


def test_an_unnamed_button_in_deckcraft_is_an_edit():
    found = verdict(Action("click", id=1), app="deckcraft", title="DeckCraft", target=Element(1, "custom", "", actions=B))
    assert found.lasting and found.grant == "edit:deckcraft:5"


@pytest.mark.parametrize("name", ["Send", "Share", "Publish", "Delete", "Don't save", "Delete file", "Install", "Pay now", "Close all"])
def test_what_is_no_edit_still_asks_every_time(name):
    found = verdict(Action("click", id=1), target=Element(1, "button", name, actions=B))
    assert found.level == CONFIRM and not found.lasting and not found.grant.startswith("edit")


def test_enter_in_a_dialog_that_sends_is_no_edit():
    found = verdict(Action("key", keys="enter"), screen=[SHARE, Element(9, "button", "Send", actions=B)])
    assert found.level == CONFIRM and not found.lasting and "Send" in found.reason


@pytest.mark.parametrize(("app", "title", "screen", "edits"), [
    ("chrome", "Deck - Google Slides - Google Chrome", [SHARE, bar(SLIDES)], True),
    ("chrome", "Deck - Google Slides - Google Chrome", [SHARE], True),
    ("chrome", "Deck - Google Slides - Google Chrome", [SHARE, bar("evil.example/presentation/")], False),  # a page picks its own title
    ("chrome", "Form", [SHARE, bar("docs.google.com/forms/d/abc")], False),
    ("chrome", "Shop", [SHARE], False), ("outlook", "Mail", [SHARE], False), ("mail", "Letter", [SHARE], False),
])  # fmt: skip
def test_only_where_documents_are_made(app, title, screen, edits):
    found = verdict(BULLETS, app=app, title=title, screen=screen)
    assert found.level == CONFIRM and found.lasting is edits


def test_another_document_in_the_browser_is_asked_about_again():
    one, same, other = (
        verdict(BULLETS, app="chrome", title=title, screen=[SHARE, bar(address)]).grant
        for title, address in (("A", SLIDES), ("A renamed", SLIDES + "#slide=2"), ("B", SLIDES.replace("abc", "xyz")))
    )
    assert one == same != other


async def test_one_yes_lasts_for_the_next_steps_and_the_next_order():
    deck = MockPlatform([field("Title"), field("Body"), button("Share"), button("Present")])
    deck.window = Window(1, "Deck - PowerPoint", "powerpnt", pid=5, rect=Rect(0, 0, 800, 600))
    write = [say({"do": "click", "id": n}, {"do": "type", "text": f"One\nTwo {n}"}) for n in (1, 2)]
    share = say({"do": "click", "id": 3}, {"do": "done"})
    done = say({"do": "done"})  # twice, because the first one without a plan is questioned, see making.py
    async with Rig([*write, done, done, say({"do": "type", "text": "Three\nFour"}, {"do": "done"}), share], platform=deck) as rig:
        rig.engine.submit("make two slides about sales")
        assert 'edit "Deck - PowerPoint"' in await rig.until_asked()
        rig.engine.decide(True)
        assert (await rig.finish())["ok"]
        assert (await rig.order("add another line"))["ok"]
        assert len(rig.of("confirm")) == 1, rig.of("confirm")
        rig.engine.submit("share it")
        assert "Share" in await rig.until_asked()
        rig.engine.decide(False)
        await rig.finish()
        assert "click Share" not in rig.done
