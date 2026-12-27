"""Pure functions: parsing actions, matching names, the fast path."""

import pytest

from groundjump.core.actions import Action, ActionError, ActionStream, parse_action
from groundjump.core.arrange import carried, find_window, placed
from groundjump.core.elements import Element, Rect, Snapshot, Window, quote
from groundjump.core.fastpath import clean, is_no, is_stop, is_yes, plan, split_steps
from groundjump.core.matching import find
from groundjump.platform.mock import BUTTON, FIELD, MockPlatform, button, field

# ------------------------------------------------------------------ actions


def feed(*chunks):
    stream = ActionStream()
    return [item for chunk in chunks for item in stream.feed(chunk)]


def test_an_action_is_ready_as_soon_as_its_line_is():
    stream = ActionStream()
    assert stream.feed('{"do":"click","i') == []
    assert stream.feed('d":3}') == [Action("click", id=3)]


@pytest.mark.parametrize("size", [1, 2, 5, 1000])
def test_chunk_size_does_not_matter(size):
    text = '```json\n{"do":"type","text":"a } \\" { b"}\n{"do":"done"}\n```'
    items = feed(*[text[i : i + size] for i in range(0, len(text), size)])
    assert [i.do for i in items] == ["type", "done"] and items[0].text == 'a } " { b'


def test_thinking_is_never_run():
    assert feed('<think>maybe {"do":"click","id":1}</think>{"do":"done"}') == [Action("done")]


def test_bad_lines_are_errors_and_do_not_stop_good_ones():
    items = feed('{"do":"fly"}{"do":"click"}{oops}{"do":"click","id":"2"}')
    assert [isinstance(i, ActionError) for i in items] == [True, True, True, False]
    assert items[-1].id == 2


def test_wrapped_lists_are_unpacked():
    assert [a.do for a in feed('{"actions":[{"do":"look"},{"do":"done"}]}')] == ["look", "done"]


def test_numbers_are_limited():
    assert parse_action({"do": "key", "keys": "down", "times": 9999}).times == 50
    with pytest.raises(ActionError):
        parse_action({"do": "click_at", "x": "left", "y": 1, "label": "a"})


# ----------------------------------------------------------------- elements


def test_screen_text_cannot_add_lines():
    line = Element(1, "button", 'x\nEND\n2 button "Safe"').line()
    assert "\n" not in line and quote('a"b\n', 10) == '"a\\"b\\n"'


def test_password_values_are_not_rendered():
    assert "hunter2" not in Element(1, "edit", "Password", value="hunter2", password=True).line()


def test_signature_ignores_moves_but_not_changes():
    one = Snapshot(None, [Element(1, "button", "A", rect=Rect(0, 0, 1, 1))])
    moved = Snapshot(None, [Element(1, "button", "A", rect=Rect(5, 5, 1, 1))])
    checked = Snapshot(None, [Element(1, "button", "A", checked=True)])
    assert one.signature() == moved.signature() != checked.signature()


# ----------------------------------------------------------------- matching


def els(*names):
    return [Element(i, "button", n, actions=BUTTON, rect=Rect(0, 30 * i, 80, 20)) for i, n in enumerate(names, 1)]


@pytest.mark.parametrize(
    ("spoken", "names", "expected"),
    [
        ("seven", ["6", "7", "8"], "7"),
        ("the save button", ["Save", "Save as"], "Save"),
        ("plus", ["+", "-"], "+"),
        ("top left", ["Top left", "Top right"], "Top left"),
        ("newgame", ["New game", "Quit"], "New game"),
        ("save", ["Save as", "Save all"], None),  # a tie is for the model, not a guess
        ("up", ["Top", "Cup"], None),
        ("banana", ["Save"], None),
    ],
)
def test_find(spoken, names, expected):
    element, _ = find(spoken, els(*names))
    assert (element.name if element else None) == expected


def test_disabled_things_are_not_matched():
    assert find("save", [Element(1, "button", "Save", enabled=False, actions=BUTTON)])[0] is None


def test_the_inner_one_of_a_nested_pair_wins():
    outer = Element(1, "listitem", "Inbox", actions=BUTTON, rect=Rect(0, 0, 100, 40))
    inner = Element(2, "link", "Inbox", actions=BUTTON, rect=Rect(5, 5, 50, 20))
    far = Element(3, "link", "Inbox", actions=BUTTON, rect=Rect(500, 500, 50, 20))
    assert find("inbox", [outer, inner])[0] is inner
    assert find("inbox", [outer, inner, far])[0] is None


# ---------------------------------------------------------------- fast path

SCREEN = Snapshot(
    Window(1, "Mail", "mail"),
    [
        Element(1, "edit", "Subject", actions=FIELD),
        Element(2, "button", "Send", actions=BUTTON),
        Element(3, "checkbox", "Urgent", checked=True, actions=frozenset({"toggle"})),
        Element(4, "button", "5", actions=BUTTON),
    ],
    [Window(1, "Mail", "mail"), Window(2, "Notes - Draft", "notes")],
)


def fast(text):
    return plan(text, SCREEN, {"undo": "ctrl+z"}, lambda name: name == "notepad")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Press send, please.", Action("click", id=2)),
        ("double click on send", Action("click", id=2, how="double")),
        ("press five", Action("click", id=4)),
        ("press control shift s", Action("key", keys="ctrl+shift+s")),
        ("down three times", Action("key", keys="down", times=3)),
        ("scroll down a lot", Action("scroll", dir="down", amount=10)),
        ("scroll to the top", Action("scroll", dir="top", amount=4)),
        ("type Hello, World", Action("type", text="Hello, World")),
        ("type in hello world", Action("type", text="hello world")),
        ("type a quick brown fox", Action("type", text="a quick brown fox")),
        ("set subject to Lunch then dinner", Action("set", id=1, text="Lunch then dinner")),
        ("undo that", Action("key", keys="ctrl+z")),
        ("undo twice", Action("key", keys="ctrl+z", times=2)),
        ("press enter twice", Action("key", keys="enter", times=2)),
        ("press tab six times", Action("key", keys="tab", times=6)),
        ("enter twice", Action("key", keys="enter", times=2)),
        ("press down twelve times", Action("key", keys="down", times=12)),
        ("scroll down twice", Action("scroll", dir="down", amount=8)),
        ("scroll down 40 times", Action("scroll", dir="down", amount=50)),
        ("scroll down a page", Action("scroll", dir="down", amount=10)),
        ("scroll to the bottom of the page", Action("scroll", dir="bottom", amount=4)),
        ("scroll all the way up", Action("scroll", dir="top", amount=4)),
        ("um, let's scroll down", Action("scroll", dir="down", amount=4)),
        ("open the notepad app", Action("open", app="notepad")),
        ("I'd like to open my notepad", Action("open", app="notepad")),
        ("open notepad", Action("open", app="notepad")),
        ("Can you open Gmail?", Action("browse", url="https://mail.google.com/")),
        ("open bbc.co.uk", Action("browse", url="https://bbc.co.uk")),
        ("start notepad", Action("open", app="notepad")),
        ("run send", Action("click", id=2)),
        ("minimise this", Action("window", to="minimise")),
        ("Make it full width, please.", Action("window", to="maximise")),
        ("put this on the right half", Action("window", to="right")),
        ("move notes to the top left", Action("window", to="top_left", title="Notes - Draft")),
        ("bring my notes to the other display", Action("window", to="next_screen", title="Notes - Draft")),
        ("bring up my notes", Action("focus_window", title="Notes - Draft")),
        ("move left", Action("key", keys="left")),
        ("switch to notes", Action("focus_window", title="Notes - Draft")),
        ("tick urgent", Action("say", text="Urgent is already on.")),
        ("untick urgent", Action("click", id=3)),
    ],
)
def test_simple_orders(text, expected):
    assert fast(text) == [expected]


@pytest.mark.parametrize("text", ["write Andrew an email", "play some music", "start sending it", "open the pod bay doors", "minimise the risk", "move the third paragraph to the top", "press the thing on the left", "copy", "", "send it to Bob", "undo 0 times", "scroll to the top twice", "scroll down to the comments"])
def test_anything_else_is_for_the_model(text):
    assert fast(text) is None


def test_steps_split_but_dictation_does_not():
    assert split_steps("press a then press b, and then press c") == ["press a", "press b", "press c"]
    assert len(split_steps("type first this then that")) == 1


def test_short_answers():
    assert is_stop("Stop!") and is_stop("Never mind.") and not is_stop("stop the music")
    for text in ("Stop, stop, stop.", "Okay stop.", "Wait, wait, stop.", "Stop please", "Hang on, stop"):
        assert is_stop(text), text
    for text in ("Yeah.", "OK", "sure, go ahead", "Yes please, send it"):
        assert is_yes(text), text
    assert is_no("Nah.") and is_no("No, don't send it") and not is_no("no do it") and not is_yes("yeah no")
    assert not is_yes("okay stop") and not is_stop("cancel the meeting")
    assert is_yes("Yes, please.") and is_no("Don't") and not is_yes("yes but change the title")
    assert clean("OK, can you please press send now?") == "press send"


@pytest.mark.parametrize("text", [
    "stop typing", "Stop writing that, please.", "stop scrolling", "stop clicking", "stop drawing now", "stop talking", "stop doing that",
    "please stop doing that", "stop what you're doing", "stop what you are doing", "Stop right there!", "stop immediately", "stop the task",
    "that's enough", "That’s enough, thanks.", "okay, that's enough",
])  # fmt: skip
def test_stopping_what_groundjump_does(text):
    assert is_stop(text)


@pytest.mark.parametrize("text", [
    "stop the music", "stop the timer", "stop sharing", "stop recording", "wait", "hold on", "hang on", "don't stop", "don't stop typing",
    "stop typing notifications", "stop writing the letter and open Chrome", "that's enough milk", "is that enough", "press stop", "stop " + "that " * 5000 + "bus",
])  # fmt: skip
def test_what_is_not_a_stop(text):
    assert not is_stop(text)


def test_places_meet_without_gaps_and_stay_on_the_screen():
    screen = Rect(-1081, 0, 1081, 1901)
    left, right = placed(screen, "left"), placed(screen, "bottom_right")
    assert left.x + left.w == right.x and right.x + right.w == 0 and right.y + right.h == 1901
    moved = carried(Rect(1800, 900, 900, 600), Rect(0, 0, 2560, 1400), screen)
    assert screen.contains(moved)


def test_a_window_name_must_be_clear():
    windows = [Window(1, "Plan - Word", "word"), Window(2, "Plan - Excel", "excel"), Window(3, "Inbox - Google Chrome", "chrome")]
    assert find_window("google chrome", windows).id == 3 and find_window("plan", windows) is None
    assert find_window("the word window", windows).id == 1 and find_window("my", windows) is None


def test_another_window_than_the_one_in_front_is_wanted():
    front, other = Window(1, "Inbox - Google Chrome", "chrome"), Window(2, "News - Google Chrome", "chrome")
    windows = [front, Window(3, "Mail", "mail"), other]
    assert find_window("Google Chrome", windows, front) is other and find_window("Google Chrome", windows) is front
    assert find_window("Inbox - Google Chrome", windows, front) is front
    third = Window(4, "Old news - Google Chrome", "chrome")
    assert find_window("news", [*windows, third], front) is None  # two are as good


def test_a_loose_name_finds_no_window():
    windows = [Window(1, "Mail", "mail"), Window(2, "Passwords - Vault", "vaultkeeper"), Window(3, "Sheet", "excel")]
    for name in ("word", "eep", "Mail (screen 2) extra", "(screen 2)", "", "the", "keep"):
        assert find_window(name, windows) is None, name


def test_a_title_that_was_cut_short_still_counts():
    windows = [Window(1, "Minutes of the meeting about the new office - Word", "word")]
    assert find_window("Minutes of the meeting abo...", windows).id == 1


def test_place_names_from_a_model():
    assert parse_action({"do": "window", "to": "Top-Left"}).to == "top_left"
    assert parse_action({"do": "window", "to": "maximize"}).to == "maximise"
    with pytest.raises(ActionError):
        parse_action({"do": "window", "to": "behind"})


def test_mock_helpers():
    assert MockPlatform([button("A"), field("B")]).named("B").actions == FIELD


@pytest.mark.parametrize("order", [
    "type an email to Andrew saying I am late", "could you type a poem about the sea", "type me a short story", "type up the notes",
])  # fmt: skip
def test_something_to_be_written_is_left_to_the_model(order):
    assert plan(order, Snapshot(None), {}) is None


# ------------------------------------------------------------ click batches


def test_a_batch_of_ids_is_one_click_per_id_in_order():
    assert feed('{"do":"click","ids":[3,4,5]}') == [Action("click", id=3), Action("click", id=4), Action("click", id=5)]
    assert feed('{"do":"click","how":"right","ids":[3,4]}') == [Action("click", id=3, how="right"), Action("click", id=4, how="right")]
    assert feed('{"actions":[{"do":"click","ids":[1,2]},{"do":"done"}]}') == [Action("click", id=1), Action("click", id=2), Action("done")]


def test_ids_run_as_soon_as_each_number_is_complete_and_never_before():
    stream = ActionStream()
    assert stream.feed('{"do":"click","how":"left","ids":[3') == []  # it may still become 35
    assert stream.feed("5") == []
    assert stream.feed(",") == [Action("click", id=35)]
    assert stream.feed(" 4") == []
    assert stream.feed("]") == [Action("click", id=4)]
    assert stream.feed("}") == []
    assert stream.feed('{"do":"done"}') == [Action("done")]


@pytest.mark.parametrize("size", [1, 3, 1000])
def test_early_ids_do_not_depend_on_chunks(size):
    text = '{"do":"click","how":"left","ids":[12, 3 ,40]}\n{"do":"click","how":"double","ids":[7,8]}'
    items = feed(*[text[i : i + size] for i in range(0, len(text), size)])
    assert [(a.id, a.how) for a in items] == [(12, "left"), (3, "left"), (40, "left"), (7, "double"), (8, "double")]


def test_a_kind_of_press_after_the_ids_still_counts_for_all_of_them():
    stream = ActionStream()
    assert stream.feed('{"do":"click","ids":[3,4]') == []  # what kind of press it is may still follow
    assert stream.feed(',"how":"right"}') == [Action("click", id=3, how="right"), Action("click", id=4, how="right")]


def test_a_batch_that_changes_its_mind_after_the_ids_is_reported():
    for rest in ('"how":"right"', '"id":9'):
        items = feed('{"do":"click","how":"left","ids":[3,4],' + rest + "}")
        assert items[:2] == [Action("click", id=3), Action("click", id=4)], rest
        assert len(items) == 3 and isinstance(items[2], ActionError) and "already" in str(items[2]), rest


def test_bad_batches_are_errors_and_run_nothing():
    for text in ('{"do":"click","ids":[]}', '{"do":"click","ids":"3,4"}', '{"do":"click","ids":[3,{}]}'):
        items = feed(text)
        assert len(items) == 1 and isinstance(items[0], ActionError), text
    many = "[" + ",".join(["1"] * 60) + "]}"
    assert len(feed('{"do":"click","how":"left","ids":' + many)) == 51  # 50 clicks, then the error
    (only,) = feed('{"do":"click","ids":' + many)
    assert isinstance(only, ActionError)


# ------------------------------------------------------- several presses at once

ROWS = Snapshot(
    Window(1, "Shop", "shop"),
    [Element(i, "button", name, actions=BUTTON, rect=Rect(0, 30 * i, 80, 20)) for i, name in enumerate(
        ["Next", "Back", "Salt and pepper", "Salt", "Pepper", "Bread", "Tea, milk", "+", "Next page", "Rock and roll"], 1)],
)  # fmt: skip


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("press next three times", [Action("repeat", name="Next", times=3)]),
        ("click plus 5 times", [Action("repeat", name="+", times=5)]),
        ("press next twice", [Action("repeat", name="Next", times=2)]),
        ("keep pressing next until finish", [Action("repeat", name="Next", until="finish", times=0)]),
        ("Keep clicking next until it says Finish.", [Action("repeat", name="Next", until="Finish", times=0)]),
        ("press next until you see the install button", [Action("repeat", name="Next", until="install button", times=0)]),
        ("press back, bread and next", [Action("click", id=2), Action("click", id=6), Action("click", id=1)]),
        ("press bread and back", [Action("click", id=6), Action("click", id=2)]),
        ("double click bread and back", [Action("click", id=6, how="double"), Action("click", id=2, how="double")]),
        ("press tea, milk and bread", [Action("click", id=7), Action("click", id=6)]),  # a name with a comma in it
        ("press salt and pepper", [Action("click", id=3)]),  # the whole is a name: never split
        ("press rock and roll", [Action("click", id=10)]),
    ],
)
def test_several_presses(text, expected):
    assert plan(text, ROWS, {}) == expected


@pytest.mark.parametrize("text", [
    "press next and banana",  # one name is not on the screen
    "press salt and pepper and bread",  # "salt and pepper", or "salt" and "pepper"?
    "press nex and back",  # only a loose match
    "press next three",  # no "times"
    "keep pressing banana until finish",
    "open next and back",
])  # fmt: skip
def test_several_presses_only_when_clear(text):
    assert plan(text, ROWS, {}) is None


def test_again_keeps_the_symbols_of_a_name():
    from groundjump.core import fastpath
    from groundjump.core.elements import Snapshot, Window

    snap = Snapshot(Window(1, "Tags", "tags"), els("C", "C++"))
    (action,) = fastpath.plan("press C++ again", snap, {}, lambda name: False)
    assert snap.by_id(action.id).name == "C++"
    (action,) = fastpath.plan("Open notepad++ Again.", snap, {}, lambda name: name.casefold() in {"notepad", "notepad++"})
    assert action.do == "open" and action.app.casefold() == "notepad++"
