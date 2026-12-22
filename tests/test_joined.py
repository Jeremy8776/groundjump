"""Two simple orders joined by "and": which ones are cut in two, and above all which are left whole."""

import pytest
from helpers import Rig, mail, say

from groundjump.core.elements import Element, Snapshot, Window
from groundjump.core.joined import halves
from groundjump.platform.mock import BUTTON, FIELD

APPS = {"notepad", "google chrome", "chrome"}
KEYS = {"copy": "ctrl+c", "select_all": "ctrl+a", "close_window": "alt+f4", "volume_up": "volumeup", "play_pause": "playpause"}


def cut(text, *names):
    elements = [Element(1, "edit", "Address and search bar", actions=FIELD)]
    elements += [Element(n, "button", name, actions=BUTTON) for n, name in enumerate(names, 2)]
    window = Window(1, "Example - Google Chrome", "chrome")
    return halves(text, Snapshot(window, elements, [window]), KEYS, lambda name: name.casefold() in APPS)


@pytest.mark.parametrize(("text", "two"), [
    ("open Chrome and go to YouTube", ("open Chrome", "go to YouTube")),
    ("Open Chrome, go to YouTube.", ("Open Chrome", "go to YouTube.")),
    ("open notepad and type hello", ("open notepad", "type hello")),
    ("select all and copy", ("select all", "copy")),
    ("pause the music and open Chrome", ("pause the music", "open Chrome")),
    ("scroll down, open Chrome and go to Gmail", ("scroll down", "open Chrome and go to Gmail")),
    ("google rock and roll and open Chrome", ("google rock and roll", "open Chrome")),
    ("search YouTube for jazz and play the first one", ("search YouTube for jazz", "play the first one")),
])  # fmt: skip
def test_two_orders(text, two):
    assert cut(text) == two


@pytest.mark.parametrize("text", [
    "open Chrome", "google salt and pepper", "open Chrome and notepad", "open Chrome and",
    "write a poem and open Chrome",  # the first half needs the model, so it gets everything
    "open Chrome and don't go to YouTube", "open Chrome, no, open notepad", "open Chrome and go to YouTube if it is Friday",
    "open notepad and type salt and pepper", "open notepad and type hello, world", "open Chrome and set volume to 5 and brightness to 3",
])  # fmt: skip
def test_what_stays_whole(text):
    assert cut(text) is None


def test_a_name_on_screen_is_never_cut():
    assert cut("press save and close", "Save") is None  # a bare verb is no order
    assert cut("press save and open file", "Save") == ("press save", "open file")
    for name in ("Save and open", "Save & Open...", "Save and open file later"):
        assert cut("press save and open file", "Save", name) is None, name


async def test_both_run_in_order_without_a_model():
    async with Rig() as rig:
        assert (await rig.order("press bold and scroll down, press attach"))["state"] == "done"
        assert len(rig.done) == 3 and "Bold" in rig.done[0] and "scroll" in rig.done[1] and "Attach" in rig.done[2]
        assert not rig.model.requests


async def test_the_model_gets_the_whole_order_and_what_ran_already():
    async with Rig([say({"do": "done"})]) as rig:
        await rig.order("press bold and make the title nicer")
        asked = rig.model.requests[0].user
        assert len(rig.done) == 1 and "The user said: press bold and make the title nicer" in asked
        assert 'on button "Bold" -> ok' in asked


async def test_the_second_half_is_checked_like_any_other_order():
    platform = mail()
    platform.shortcuts["close_window"] = "alt+f4"
    async with Rig(platform=platform) as rig:
        rig.engine.submit("press bold and close this window")
        assert "close" in await rig.until_asked() and len(rig.done) == 1
        rig.engine.submit("no")
        await rig.finish()
        assert len(rig.done) == 1 and not rig.model.requests
