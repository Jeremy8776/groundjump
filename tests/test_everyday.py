"""Everyday orders without a model: what they do, and above all what they leave to the model."""

import pytest
from helpers import Rig

from groundjump.core.actions import Action
from groundjump.core.elements import Element, Snapshot, Window
from groundjump.core.fastpath import plan
from groundjump.core.safety import ALLOW, CONFIRM, Context, check
from groundjump.platform.mock import BUTTON, FIELD, MockPlatform, button
from groundjump.voice.endings import patience

NAMES = (
    "undo redo copy paste select_all save back new_tab next_tab previous_tab close_tab reopen_tab new_window reload forward zoom_in zoom_out "
    "zoom_reset close_window desktop volume_up volume_down mute play_pause next_track previous_track"
).split()
KEYS = {name: name.upper() for name in NAMES}  # so that a test reads as what it means
APPS = {"notepad", "google chrome", "settings"}
BAR = Element(1, "edit", "Address and search bar", value="example.com/page", actions=FIELD)


def screen(*elements, title="Example - Google Chrome", app="chrome", others=()):
    window = Window(1, title, app)
    return Snapshot(window, list(elements), [window, *others])


BROWSER = screen(BAR)
NOTES = screen(Element(1, "document", "Text", actions=FIELD), title="list - Notepad", app="notepad")


def fast(text, on=BROWSER, keys=KEYS):
    return plan(text, on, keys, lambda name: name.casefold() in APPS)


def pressed(text, on=BROWSER):
    (action,) = fast(text, on) or [Action("none")]
    return (action.keys.lower(), action.times) if action.do == "key" else None


def opened(text, on=BROWSER):
    (action,) = fast(text, on) or [Action("none")]
    return action.url if action.do == "browse" else None


@pytest.mark.parametrize(("text", "url"), [
    ("Go to YouTube.", "https://www.youtube.com/"), ("take me to Gmail", "https://mail.google.com/"), ("open up YouTube", "https://www.youtube.com/"),
    ("go to bbc.co.uk", "https://bbc.co.uk"), ("go to BBC dot co dot uk", "https://bbc.co.uk"), ("visit the BBC website", "https://www.bbc.co.uk/"),
    ("google maps", "https://www.google.com/maps"), ("go to google", "https://www.google.com/"),  # which is in the title of every Chrome window
    ("search the web for flights to Rome", "https://www.google.com/search?q=flights+to+Rome"),
    ("Google the weather in London, please.", "https://www.google.com/search?q=the+weather+in+London"),
    ("search YouTube for jazz", "https://www.youtube.com/results?search_query=jazz"), ("search for jazz on YouTube", "https://www.youtube.com/results?search_query=jazz"),
    ("look up Alan Turing on Wikipedia", "https://en.wikipedia.org/w/index.php?search=Alan+Turing"),
    ("search for C++ & C# online", "https://www.google.com/search?q=C%2B%2B+%26+C%23"),
    ("search for flights to Rome", "https://www.google.com/search?q=flights+to+Rome"),
])  # fmt: skip
def test_websites_and_searches(text, url):
    assert opened(text) == url
    action = Action("browse", url=url)
    assert check(action, Context(BROWSER, BROWSER.window, said=text.casefold())).level == ALLOW


def test_a_site_that_is_open_already_comes_to_the_front():
    tab = Window(2, "Inbox - Gmail - Google Chrome", "chrome")
    assert fast("go to Gmail", screen(BAR, title="list - Notepad", app="notepad", others=[tab])) == [Action("focus_window", title=tab.title)]


def test_a_button_on_screen_wins_over_a_site_and_an_app():
    on = screen(BAR, Element(2, "link", "GitHub", actions=BUTTON), Element(3, "link", "Settings", actions=BUTTON))
    assert fast("go to github", on) == [Action("click", id=2)] and fast("open up settings", on) == [Action("click", id=3)]
    assert fast("open up settings") == [Action("open", app="settings")] and fast("go to settings") is None


def test_search_for_means_the_app_where_it_has_a_search():
    mail = Element(2, "edit", "Search mail", actions=FIELD)
    assert fast("search for flights", screen(BAR, mail)) is None and fast("search for flights", NOTES) is None
    assert opened("google flights", screen(BAR, mail)) and opened("google flights", NOTES)  # said clearly
    results = Element(1, "edit", "Address and search bar", value="google.com/search?q=rome", actions=FIELD)
    assert opened("search for flights", screen(results, Element(2, "combobox", "Search", actions=FIELD)))


@pytest.mark.parametrize("text", [
    "google this", "look up that word", "search for my notes", "search the web for this error", "search for the budget file",  # not in the words
    "google flights to Rome and open the first one", "search YouTube for jazz, play the first", "search for cheap flights and tell me the price",
    "google " + "very long words " * 12, "go to the second paragraph", "take me to the pictures from last week", "go to my calendar",
    "close the deal", "close all the tabs", "close Gmail", "refresh my memory", "zoom in on the red car", "mute Andrew", "play some music", "play", "pause",
    "turn it up", "volume", "full screen", "skip the intro", "save this as a PDF", "copy this to Andrew", "forward this to Bob",
])  # fmt: skip
def test_what_is_not_clear_is_for_the_model(text):
    assert fast(text) is None


@pytest.mark.parametrize(("text", "key"), [
    ("close this tab", "close_tab"), ("close the tab", "close_tab"), ("open a new tab", "new_tab"), ("reopen the last tab", "reopen_tab"),
    ("go to the next tab", "next_tab"), ("previous tab", "previous_tab"), ("open a new window", "new_window"), ("refresh", "reload"),
    ("Refresh the page, please", "reload"), ("reload this", "reload"), ("go forward", "forward"), ("zoom in", "zoom_in"), ("zoom out a bit", "zoom_out"),
    ("reset the zoom", "zoom_reset"),
])  # fmt: skip
def test_browser_keys_are_only_for_browsers(text, key):
    assert pressed(text) == (key, 1)
    assert fast(text, NOTES) is None


def test_other_keys():
    assert pressed("copy this") == ("copy", 1) and pressed("paste it here") == ("paste", 1) and pressed("show me the desktop") == ("desktop", 1)
    assert pressed("save this", NOTES) == pressed("save the file", NOTES) == ("save", 1)
    assert fast("save this") is None  # there it would save the web page as a file
    assert pressed("zoom in a lot") == ("zoom_in", 3)


def test_save_and_back_press_the_button_that_is_there():
    form = [BAR, Element(2, "button", "Save", actions=BUTTON), Element(3, "button", "Back", actions=BUTTON)]
    for on in (screen(*form), screen(*form, title="Setup", app="setup")):
        assert fast("save", on) == [Action("click", id=2)] and fast("go back", on) == fast("back", on) == [Action("click", id=3)]
    assert fast("save") is None  # the key would save the web page
    assert pressed("save", NOTES) == ("save", 1) and pressed("go back") == ("back", 1)
    greyed = screen(Element(2, "button", "Save", enabled=False, actions=BUTTON), app="setup")
    assert pressed("save", greyed) == ("save", 1)


def test_some_keys_are_never_repeated():
    for text in ("close this window twice", "close this tab twice", "mute twice", "pause the music twice", "save this twice", "show my desktop twice"):
        assert fast(text) is None, text
    assert fast("press alt f4 twice", keys={"close_window": "alt+f4"}) is None
    assert pressed("volume up twice") == ("volume_up", 10) and pressed("zoom in twice") == ("zoom_in", 2)


def test_a_map_zooms_with_its_own_button():
    assert fast("zoom in", screen(BAR, Element(2, "button", "Zoom in", actions=BUTTON))) == [Action("click", id=2)]


def test_sound():
    assert pressed("volume up") == pressed("turn the volume up", NOTES) == ("volume_up", 5)
    assert pressed("turn down the volume a bit") == ("volume_down", 2) and pressed("louder a lot") == ("volume_up", 10)
    assert pressed("pause the music") == ("play_pause", 1) and pressed("skip this song") == ("next_track", 1)
    call = screen(Element(1, "button", "Mute microphone", actions=BUTTON), title="Meeting", app="teams")
    assert pressed("mute") == ("mute", 1) and fast("mute", call) is None and pressed("mute the sound", call) == ("mute", 1)


def test_sound_needs_no_yes_even_in_a_terminal_but_other_keys_do():
    window = Window(1, "PowerShell", "windowsterminal")
    context = Context(Snapshot(window), window, focused=Element(1, "document", "PowerShell"))
    assert check(Action("key", keys="volumeup", times=5), context).level == ALLOW
    assert check(Action("key", keys="ctrl+volumeup"), context).level == check(Action("key", keys="ctrl+v"), context).level == CONFIRM


def test_only_the_window_in_front_is_closed_and_only_by_its_own_name():
    other = Window(2, "list - Notepad", "notepad")
    on = screen(BAR, others=[other])
    assert pressed("close this window", on) == pressed("close Chrome", on) == pressed("close google chrome", on) == ("close_window", 1)
    assert fast("close Notepad", on) is None and fast("close example", on) is None and fast("close this", on) is None
    assert fast("close chat", screen(Element(1, "button", "Close chat", actions=BUTTON), title="Chat", app="chat")) is None


async def test_closing_a_window_asks_first_and_needs_no_model():
    platform = MockPlatform([button("Bold")], title="Letter", app="writer")
    platform.shortcuts["close_window"] = "alt+f4"
    async with Rig(platform=platform) as rig:
        rig.engine.submit("close this window")
        assert 'close "Letter"' in await rig.until_asked() and rig.done == []
        rig.engine.submit("no")
        await rig.finish()
        assert rig.done == [] and not rig.model.requests
        rig.engine.submit("close this window")
        await rig.until_asked()
        rig.engine.submit("yes")
        await rig.finish()
        assert len(rig.done) == 1 and "alt+f4" in rig.done[0] and not rig.model.requests


def test_without_the_key_on_this_system_the_model_gets_it():
    assert fast("volume up", keys={}) is None and fast("close this window", keys={}) is None


@pytest.mark.parametrize(("text", "amount"), [("scroll down a little bit more", 1), ("scroll up a lot more", 10), ("scroll down further", 4), ("keep scrolling", 4)])
def test_more_ways_to_scroll(text, amount):
    (action,) = fast(text)
    assert action.do == "scroll" and action.amount == amount


def test_a_search_waits_for_the_rest_of_its_words():
    assert patience("search YouTube for jazz", True) > 0 and patience("refresh", True) == 0


# ----------------------------------------------------- several windows, one app


@pytest.mark.parametrize(("said", "app", "ending"), [
    ("Word", "WINWORD", "Word"), ("Edge", "msedge", "Microsoft\u200b Edge"), ("Microsoft Edge", "msedge", "Microsoft Edge"),
    ("File Explorer", "explorer", "File Explorer"), ("Google Chrome", "chrome", "Google Chrome"), ("PowerPoint", "POWERPNT", "PowerPoint"),
    ("Visual Studio Code", "Code", "Visual Studio Code"), ("Firefox", "firefox", "Mozilla Firefox"),
])  # fmt: skip
def test_the_name_of_an_app_with_two_windows_is_the_front_most_other_one(said, app, ending):
    windows = [Window(n, f"{name} \u2014 {ending}" if app == "firefox" else f"{name} - {ending}", app) for n, name in enumerate(("a", "b", "c"), 2)]
    (action,) = fast(f"switch to {said}", screen(title="list - Notepad", app="notepad", others=windows))
    assert action.do == "focus_window" and action.title == windows[0].title
    (action,) = fast(f"switch to {said}", Snapshot(windows[0], [], windows))
    assert action.title == windows[1].title


def test_the_same_name_in_two_apps_is_not_clear():
    others = [Window(2, "Plan - Word", "WINWORD"), Window(3, "Plan - Excel", "EXCEL")]
    assert fast("switch to plan", screen(title="list - Notepad", app="notepad", others=others)) is None


@pytest.mark.parametrize("order", ["go to system", "go to the system", "show system", "open system"])
def test_a_page_of_the_settings_is_pressed_and_not_the_window_itself(order):
    settings = screen(Element(1, "listitem", "System", actions=BUTTON), title="Settings", app="SystemSettings")
    (action,) = fast(order, settings)
    assert (action.do, action.id) == ("click", 1)


def test_the_window_in_front_is_never_found_by_a_part_of_its_app():
    settings = screen(Element(1, "button", "Display", actions=BUTTON), title="Settings", app="SystemSettings")
    assert not any(action.do == "focus_window" for action in fast("go to system", settings) or [])
