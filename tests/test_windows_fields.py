"""Filling in fields and drop-down lists, and scrolling, through UI Automation. Made-up elements only, no desktop."""

import sys
import time
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("Windows only", allow_module_level=True)

from groundjump.core.cancel import CancelToken
from groundjump.core.elements import Element, Rect
from groundjump.platform.base import PlatformError
from groundjump.platform.windows import keyboard, uia_act
from groundjump.platform.windows.backend import WindowsPlatform
from groundjump.platform.windows.uia import U, Uia

GO = CancelToken()
LAG = 0.06  # seconds that a browser takes to do what it was told


class Late:
    """Something that is put there now and shows after `lag`."""

    def __init__(self, value, lag=0.0):
        self.now, self.lag, self.next, self.at = value, lag, value, 0.0

    def put(self, value):
        self.next, self.at = value, time.monotonic() + self.lag

    def get(self):
        if self.at and time.monotonic() >= self.at:
            self.now = self.next
        return self.now


class Raw:
    """An element of an app. `patterns` are the things it can do, by their UI Automation number."""

    CachedClassName, CachedNativeWindowHandle = "", 0

    def __init__(self, patterns=None, options=(), framework="WPF", focus=None):
        self.patterns, self.options, self.CurrentFrameworkId, self.focus = patterns or {}, options, framework, focus

    def FindAllBuildCache(self, *_):
        return SimpleNamespace(Length=len(self.options), GetElement=lambda i: self.options[i])

    def SetFocus(self):
        if self.focus:
            self.focus.put(self.gets_focus)


class Value:
    def __init__(self, text="", *, lag=0.0, read_only=False, takes=lambda text: True):
        self.text, self.CurrentIsReadOnly, self.takes = Late(text, lag), read_only, takes

    CurrentValue = property(lambda self: self.text.get())

    def SetValue(self, text):
        if self.takes(text):
            self.text.put(text)


class Box:
    def __init__(self):
        self.opened = 0

    def Expand(self):
        self.opened += 1

    def Collapse(self):
        pass


class Option:
    def __init__(self, name, chosen):
        self.CachedName, self.patterns = name, {U.UIA_SelectionItemPatternId: SimpleNamespace(Select=lambda: chosen.append(name))}


class Auto:
    """The focus, and the parents of elements."""

    def __init__(self, focus=None, parents=None):
        self.focus, self.RawViewWalker = focus, SimpleNamespace(GetParentElement=(parents or {}).get)

    def GetFocusedElement(self):
        return self.focus.get()

    def CompareElements(self, one, other):
        return one is other


def made(auto=None):
    uia = Uia.__new__(Uia)
    uia.auto, uia.cache = auto, None
    uia._is = lambda *_: None
    uia._pattern = lambda raw, number, _: raw.patterns.get(number)
    return uia


def combobox(raw):
    return Element(1, "combobox", "Search", actions=frozenset({"set", "expand"}), handle=raw)


# --------------------------------------------------------------- drop-down lists


class Listed:
    """What UI Automation says about a drop-down list, for `_convert`."""

    CachedControlType, CachedIsPassword, CachedName, CachedIsEnabled, CachedHasKeyboardFocus = 50003, False, "Theme", True, False
    CachedHelpText = CachedAutomationId = CachedClassName = ""
    CachedNativeWindowHandle, CachedBoundingRectangle = 0, SimpleNamespace(left=0, top=0, right=90, bottom=20)

    def __init__(self, **says):
        self.says = {getattr(U, f"UIA_{name}PropertyId"): value for name, value in says.items()}

    def GetCachedPropertyValue(self, number):
        return self.says.get(number, False)


@pytest.mark.parametrize("value", [{}, {"IsValuePatternAvailable": True, "ValueIsReadOnly": True}], ids=["wpf", "settings"])
def test_a_fixed_list_can_be_set(value):
    uia = made()
    assert uia._convert(Listed(IsExpandCollapsePatternAvailable=True, **value), 1).actions == {"expand", "set"}
    leaf = Listed(IsExpandCollapsePatternAvailable=True, ExpandCollapseExpandCollapseState=3, **value)
    assert "set" not in uia._convert(leaf, 1).actions


def test_an_option_of_a_fixed_list_is_chosen_and_a_wrong_name_is_told():
    chosen, box = [], Box()
    raw = Raw({U.UIA_ExpandCollapsePatternId: box}, [Option("Light", chosen), Option("Dark", chosen)])
    assert made().choose(combobox(raw), "dark") and chosen == ["Dark"] and box.opened == 1
    with pytest.raises(PlatformError, match="The options are: Light, Dark"):
        made().choose(combobox(raw), "Purple")
    raw.options = ()
    with pytest.raises(PlatformError, match="none that I can read"):  # and nothing is typed into it
        made().choose(combobox(raw), "Dark")


def test_a_list_in_a_browser_that_says_it_takes_text_is_still_a_fixed_list():
    chosen = []
    value = Value("Germany", takes=lambda text: pytest.fail("written over a fixed list"))
    raw = Raw({U.UIA_ValuePatternId: value, U.UIA_ExpandCollapsePatternId: Box()}, [Option("France", chosen)], "Chrome")
    assert made().choose(combobox(raw), "france") and chosen == ["France"]
    with pytest.raises(PlatformError, match="no option 'Spain'"):
        made().choose(combobox(raw), "Spain")


@pytest.mark.parametrize("suggestions", [(), ("cat videos", "bbc news")])
def test_a_search_box_takes_any_text_at_once_and_picks_no_suggestion(suggestions):
    chosen, box = [], Box()
    can = {U.UIA_ValuePatternId: Value(), U.UIA_TextPatternId: object(), U.UIA_ExpandCollapsePatternId: box}
    raw, started = Raw(can, [Option(name, chosen) for name in suggestions], "Chrome"), time.monotonic()
    assert made().choose(combobox(raw), "cat videos") is False
    assert time.monotonic() - started < 0.1 and not box.opened and not chosen


def test_a_box_with_a_list_and_free_text_takes_both():
    chosen, value = [], Value()
    raw = Raw({U.UIA_ValuePatternId: value, U.UIA_ExpandCollapsePatternId: Box()}, [Option("London", chosen)])
    assert made().choose(combobox(raw), "london") and chosen == ["London"]
    assert made().choose(combobox(raw), "Lond") and value.CurrentValue == "Lond" and chosen == ["London"]


# ------------------------------------------------------------ slow fields and focus


@pytest.fixture
def platform(monkeypatch):
    made_ = WindowsPlatform()
    monkeypatch.setattr(made_, "_bring_to_front", lambda: 10)
    monkeypatch.setattr(made_, "_guard", lambda hwnd: lambda: None)
    made_.typed = []
    monkeypatch.setattr(keyboard, "press", lambda keys, *_: made_.typed.append(keys))
    monkeypatch.setattr(keyboard, "type_text", lambda text, *_: made_.typed.append(text))
    return made_


def field(platform, value, *, role="edit", focus_goes_to=None, parents=None):
    focus = Late("page", LAG)
    raw = Raw({U.UIA_ValuePatternId: value} if value else {}, focus=focus)
    raw.gets_focus = focus_goes_to or raw
    platform.uia = made(Auto(focus, {raw.gets_focus: raw, **(parents or {})}))
    return Element(1, role, "Name", actions=frozenset({"set"}), handle=raw)


def test_a_field_that_takes_its_text_a_moment_later_is_done_and_nothing_is_typed_again(platform):
    value = Value("old", lag=LAG)
    platform.set_text(field(platform, value), "hello", GO)
    assert value.CurrentValue == "hello" and platform.typed == []


def test_a_field_that_only_takes_keys_gets_them_once_it_has_the_focus(platform, monkeypatch):
    monkeypatch.setattr(uia_act, "_APPLY_WAIT", 0.15)
    platform.set_text(field(platform, Value("old", takes=lambda text: False)), "hello", GO)
    assert platform.typed == ["ctrl+a", "hello"]


def test_the_focus_may_go_to_the_text_box_inside_a_number_box_but_not_from_a_page_to_a_field_in_it(platform, monkeypatch):
    monkeypatch.setattr(uia_act, "_APPLY_WAIT", 0.15)
    platform.set_text(field(platform, None, role="spinner", focus_goes_to="inner box"), "7", GO)
    assert platform.typed == ["ctrl+a", "7"]
    with pytest.raises(PlatformError, match="focus"):
        platform.set_text(field(platform, None, role="document", focus_goes_to="a field in it"), "7", GO)
    assert platform.typed == ["ctrl+a", "7"]


def test_a_field_without_focus_that_took_the_text_after_all_is_no_failure(platform, monkeypatch):
    monkeypatch.setattr(uia_act, "_APPLY_WAIT", 0.05)
    value = Value("old", lag=0.09)
    platform.set_text(field(platform, value, focus_goes_to="elsewhere", parents={"elsewhere": None}), "hello", GO)
    assert value.CurrentValue == "hello" and platform.typed == []


# ------------------------------------------------------------------- scrolling


class Area:
    def __init__(self, name, size, upright=True):
        self.name, self.CachedBoundingRectangle = name, SimpleNamespace(left=0, top=0, right=size, bottom=size)
        self.moved = []
        self.patterns = {U.UIA_ScrollPatternId: SimpleNamespace(
            CurrentVerticallyScrollable=upright, CurrentHorizontallyScrollable=not upright, Scroll=lambda across, down: self.moved.append(down),
        )}  # fmt: skip


def test_a_web_page_is_scrolled_from_its_middle_without_searching_all_of_it(monkeypatch):
    code, chat, page = Area("code", 100, upright=False), Area("chat", 500), Area("page", 900, upright=False)
    around = {"word": code, code: chat, chat: page}
    walker = SimpleNamespace(NormalizeElementBuildCache=lambda raw, _: around[raw], GetParentElementBuildCache=lambda raw, _: around.get(raw))
    uia = made(SimpleNamespace(ElementFromPointBuildCache=lambda point, _: "word", CreateTreeWalker=lambda _: walker))
    uia._scrollable = None
    uia._largest_scroller = lambda *_: pytest.fail("searched the whole page")
    monkeypatch.setattr(uia_act, "shows_web", lambda hwnd: True)
    monkeypatch.setattr(uia_act, "rect_of", lambda hwnd: Rect(0, 0, 1000, 1000))
    uia.window_of = lambda raw: 7
    assert uia.scroll(7, None, "down", 2) and len(chat.moved) == 6 and not code.moved and not page.moved
    uia.window_of = lambda raw: 8  # another app lies over the middle: the wheel will bring the page forward
    assert uia.scroll(7, None, "down", 2) is False and len(chat.moved) == 6
