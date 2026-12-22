"""Windows UI Automation through COM: read the element tree, read one element, act on one.

Speed comes from one idea: ask for everything in a single cross-process call (FindAll with a
cache request and a server-side filter), then read the answers from local memory.

Must be created and used on one thread. COM errors mean "the element or app went away" and
surface as None or PlatformError, never as a crash.
"""

from __future__ import annotations

import time
from ctypes.wintypes import POINT
from dataclasses import replace
from typing import Any

import comtypes
import comtypes.client

from ...core.elements import Element, Rect
from ...core.matching import ACCEPT, normalise, score
from ..base import PlatformError
from . import classic, slider, visible
from .press import Delivered, flip, press_without_hanging
from .win32 import shows_web

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

ROLES = {
    50000: "button", 50002: "checkbox", 50003: "combobox", 50004: "edit", 50005: "link", 50006: "image",
    50007: "listitem", 50008: "list", 50009: "menu", 50010: "menubar", 50011: "menuitem", 50012: "progress",
    50013: "radiobutton", 50015: "slider", 50016: "spinner", 50017: "statusbar", 50018: "tablist", 50019: "tab",
    50020: "text", 50022: "tooltip", 50023: "tree", 50024: "treeitem", 50025: "custom", 50026: "group",
    50028: "grid", 50029: "dataitem", 50030: "document", 50031: "splitbutton", 50032: "window", 50033: "pane",
    50035: "headeritem", 50036: "table",
}  # fmt: skip
_BY_NAME = {name: number for number, name in ROLES.items()}
_SCROLLBAR_PARTS = {
    "UpButton", "DownButton", "UpPageButton", "DownPageButton", "Line up", "Line down", "Page up", "Page down",
    "SmallDecrement", "SmallIncrement", "LargeDecrement", "LargeIncrement",
}  # fmt: skip
_STRUCTURE = {"pane", "group", "custom", "list", "menu", "menubar", "tablist", "tree", "grid", "table", "window", "image"}
_PRESSABLE = {"button", "link", "menuitem", "splitbutton", "tab", "listitem", "treeitem", "checkbox", "radiobutton"}
_TYPEABLE = {"edit", "document", "combobox", "spinner"}

_TIMEOUT_MS = 2000
_CLIMB = 5  # parents to climb from the deepest element at a point, looking for the one checked
_CLIMB_OUT = 25  # web pages nest deeply
_LIST_WAIT = 0.6  # seconds; browsers fill a drop-down list a moment after it opens
COM_ERRORS = (comtypes.COMError, OSError, ValueError)  # ValueError: a NULL pointer from comtypes

_PROPERTIES = (
    U.UIA_NamePropertyId, U.UIA_ControlTypePropertyId, U.UIA_BoundingRectanglePropertyId, U.UIA_IsEnabledPropertyId,
    U.UIA_HasKeyboardFocusPropertyId, U.UIA_IsPasswordPropertyId, U.UIA_AutomationIdPropertyId,
    U.UIA_HelpTextPropertyId, U.UIA_ProcessIdPropertyId, U.UIA_IsKeyboardFocusablePropertyId,
    U.UIA_NativeWindowHandlePropertyId, U.UIA_ClassNamePropertyId, U.UIA_IsInvokePatternAvailablePropertyId, U.UIA_IsValuePatternAvailablePropertyId,
    U.UIA_IsTogglePatternAvailablePropertyId, U.UIA_IsSelectionItemPatternAvailablePropertyId,
    U.UIA_IsExpandCollapsePatternAvailablePropertyId, U.UIA_IsTextPatternAvailablePropertyId,
    U.UIA_ValueValuePropertyId, U.UIA_ValueIsReadOnlyPropertyId, U.UIA_ToggleToggleStatePropertyId,
    U.UIA_SelectionItemIsSelectedPropertyId, U.UIA_ExpandCollapseExpandCollapseStatePropertyId,
    *slider.PROPERTIES,
)  # fmt: skip


class Uia:
    def __init__(self) -> None:
        self.auto = comtypes.CoCreateInstance(U.CUIAutomation8._reg_clsid_, interface=U.IUIAutomation2)
        self.auto.ConnectionTimeout = _TIMEOUT_MS
        self.auto.TransactionTimeout = _TIMEOUT_MS
        self.cache = self.auto.CreateCacheRequest()
        for prop in _PROPERTIES:
            self.cache.AddProperty(prop)
        self.raw_cache = self.cache.Clone()
        for prop in (U.UIA_IsControlElementPropertyId, U.UIA_IsOffscreenPropertyId):
            self.raw_cache.AddProperty(prop)
        self.raw_cache.TreeFilter = self.auto.RawViewCondition
        self._wanted = self._all(
            self._is(U.UIA_IsOffscreenPropertyId, False),
            self._is(U.UIA_IsControlElementPropertyId, True),
            self._any(*(self._is(U.UIA_ControlTypePropertyId, n) for n in ROLES)),
        )
        self._true = self.auto.CreateTrueCondition()
        self._scrollable = self._all(
            self._is(U.UIA_IsOffscreenPropertyId, False), self._is(U.UIA_IsScrollPatternAvailablePropertyId, True)
        )

    # ----------------------------------------------------------- conditions

    def _is(self, prop: int, value: Any) -> Any:
        return self.auto.CreatePropertyCondition(prop, value)

    def _all(self, *conditions: Any) -> Any:
        result = conditions[0]
        for condition in conditions[1:]:
            result = self.auto.CreateAndCondition(result, condition)
        return result

    def _any(self, *conditions: Any) -> Any:
        result = conditions[0]
        for condition in conditions[1:]:
            result = self.auto.CreateOrCondition(result, condition)
        return result

    # -------------------------------------------------------------- reading

    def window_elements(self, hwnd: int, first_id: int, limit: int) -> tuple[list[Element], bool]:
        """Visible elements in reading order, and whether the list was cut short."""
        web = shows_web(hwnd)
        for attempt in (1, 2):  # an app that was busy for a moment must not look empty
            try:
                root = self.auto.ElementFromHandle(hwnd)
                if web or attempt == 2:  # too much in it for one call, perhaps
                    return self._visible(root, first_id, limit)
                found = root.FindAllBuildCache(U.TreeScope_Descendants, self._wanted, self.cache)
                count = found.Length
                break
            except COM_ERRORS:
                if attempt == 2:
                    return [], False
        return finish(self.convert_all(found, min(count, limit * 4)), count, first_id, limit)

    def _visible(self, root: Any, first_id: int, limit: int) -> tuple[list[Element], bool]:
        def children(raw: Any) -> list[Any]:
            return visible.as_list(raw.FindAllBuildCache(U.TreeScope_Children, self._true, self.raw_cache))

        def shows(raw: Any) -> bool:
            return not raw.CachedIsOffscreen

        def wanted(raw: Any) -> bool:
            return raw.CachedControlType in ROLES and bool(raw.GetCachedPropertyValue(U.UIA_IsControlElementPropertyId))

        raws, whole = visible.walk(root, children, shows, wanted, limit * 4, COM_ERRORS)
        items: list[Element | None] = []
        for raw in raws:
            try:
                items.append(self._convert(raw, 0))
            except COM_ERRORS:
                items.append(None)
        elements, cut = finish(items, len(items), first_id, limit)
        return elements, cut or not whole

    def convert_all(self, found: Any, count: int | None = None) -> list[Element | None]:
        """One entry per element found, None where it went away while being read."""
        items: list[Element | None] = []
        for index in range(found.Length if count is None else count):
            try:
                items.append(self._convert(found.GetElement(index), 0))
            except COM_ERRORS:
                items.append(None)
        return items

    def children(self, hwnd: int) -> list[Any]:
        """The direct children of a window, in order, with their window handles. Raises COM errors."""
        found = self.auto.ElementFromHandle(hwnd).FindAllBuildCache(U.TreeScope_Children, self._true, self.cache)
        return [found.GetElement(i) for i in range(found.Length)]

    def subtree(self, raw: Any) -> list[Element | None]:
        """What window_elements would find in this element and below, in the same order. Raises COM errors."""
        return self.convert_all(raw.FindAllBuildCache(U.TreeScope_Subtree, self._wanted, self.cache))

    def framework(self, hwnd: int) -> str:
        try:
            return self.auto.ElementFromHandle(hwnd).CurrentFrameworkId or ""
        except COM_ERRORS:
            return ""

    def refresh(self, element: Element) -> Element | None:
        try:
            return self._convert(element.handle.BuildUpdatedCache(self.cache), element.id)
        except COM_ERRORS:
            return None

    def focused(self) -> tuple[Element, int] | None:
        try:
            raw = self.auto.GetFocusedElementBuildCache(self.cache)
            return self._convert(raw, -1), raw.CachedProcessId
        except COM_ERRORS:
            return None

    def at_point(self, x: int, y: int) -> tuple[Element, int] | None:
        try:
            raw = self.auto.ElementFromPointBuildCache(POINT(x, y), self.cache)
            return self._convert(raw, -1), raw.CachedProcessId
        except COM_ERRORS:
            return None

    def covers(self, raw: Any, x: int, y: int) -> bool:
        """True when `raw`, or something inside it, lies on top at this point. The deepest element
        there is often the text or picture inside a button, so this climbs a few parents. Some apps only
        name the container at a point. Then nothing else lies over `raw` as far as can be known."""
        try:
            found = hit = self.auto.ElementFromPoint(POINT(x, y))
            walker = self.auto.RawViewWalker
            for _ in range(_CLIMB):
                if not hit:
                    break
                if self.auto.CompareElements(hit, raw):
                    return True
                hit = walker.GetParentElement(hit)
            return bool(found) and self._inside(raw, found)
        except COM_ERRORS:
            return False

    def _inside(self, raw: Any, container: Any) -> bool:
        walker, above = self.auto.RawViewWalker, raw
        for _ in range(_CLIMB_OUT):
            above = walker.GetParentElement(above)
            if not above:
                return False
            if self.auto.CompareElements(above, container):
                return True
        return False

    def _convert(self, raw: Any, element_id: int) -> Element:
        get = raw.GetCachedPropertyValue
        role = ROLES.get(raw.CachedControlType, "custom")
        password = bool(raw.CachedIsPassword)
        box = raw.CachedBoundingRectangle
        actions: set[str] = set()
        value, checked, expanded, selected = "", None, None, False
        if get(U.UIA_IsInvokePatternAvailablePropertyId) or role in _PRESSABLE:
            actions.add("click")
        if get(U.UIA_IsTogglePatternAvailablePropertyId):
            actions.add("toggle")
            checked = get(U.UIA_ToggleToggleStatePropertyId) == 1
        if get(U.UIA_IsSelectionItemPatternAvailablePropertyId):
            actions.add("select")
            selected = bool(get(U.UIA_SelectionItemIsSelectedPropertyId))
        if get(U.UIA_IsExpandCollapsePatternAvailablePropertyId):
            state = get(U.UIA_ExpandCollapseExpandCollapseStatePropertyId)
            if state in (0, 1, 2):  # 3 means it is a leaf
                actions.add("expand")
                expanded = state != 0
        if get(U.UIA_IsValuePatternAvailablePropertyId):
            if not password:
                value = str(get(U.UIA_ValueValuePropertyId) or "")
            if role in _TYPEABLE and not get(U.UIA_ValueIsReadOnlyPropertyId):
                actions.add("set")
        elif role in {"edit", "document"} and raw.CachedIsKeyboardFocusable:
            if get(U.UIA_IsTextPatternAvailablePropertyId):
                actions.add("set")
        if role in slider.ROLES and "set" not in actions and (scale := slider.read(raw, value)):
            value = scale[0].words()
            if scale[1]:
                actions.add("set")
        return Element(
            id=element_id,
            role=role,
            name=" ".join((raw.CachedName or "").split()),
            value=value,
            enabled=bool(raw.CachedIsEnabled),
            focused=bool(raw.CachedHasKeyboardFocus),
            password=password,
            checked=checked,
            selected=selected,
            expanded=expanded,
            rect=Rect(box.left, box.top, box.right - box.left, box.bottom - box.top),
            actions=frozenset(actions),
            hint=(raw.CachedHelpText or _readable(raw.CachedAutomationId or "")),
            handle=raw,
        )

    def text(self, element: Element, limit: int = 20_000) -> str:
        if element.password:
            return ""
        if element.role == "slider" and element.value:
            return element.value  # with its range, as in the list
        raw = element.handle
        try:
            if pattern := self._pattern(raw, U.UIA_ValuePatternId, U.IUIAutomationValuePattern):
                if value := pattern.CurrentValue:
                    return value[:limit]
            if pattern := self._pattern(raw, U.UIA_TextPatternId, U.IUIAutomationTextPattern):
                return pattern.DocumentRange.GetText(limit)
            return raw.CurrentName or ""
        except COM_ERRORS as exc:
            raise PlatformError("the element went away") from exc

    # --------------------------------------------------------------- acting

    @staticmethod
    def _pattern(raw: Any, pattern_id: int, interface: Any) -> Any | None:
        try:
            return raw.GetCurrentPattern(pattern_id).QueryInterface(interface)
        except COM_ERRORS:
            return None

    def press(self, element: Element, delivered: Delivered | None = None) -> bool:
        """Press without the mouse. False means this element has no way to do that, and that
        nothing was sent. `delivered(seconds, done)` waits for proof that the app took it."""
        raw = element.handle
        if element.role in {"edit", "document"}:
            return self.focus(element)
        if classic.is_button(raw.CachedClassName, raw.CachedNativeWindowHandle):
            return classic.press_button(raw.CachedNativeWindowHandle)
        attempts = (
            ("click", U.UIA_InvokePatternId, U.IUIAutomationInvokePattern, lambda p: p.Invoke()),
            ("toggle", U.UIA_TogglePatternId, U.IUIAutomationTogglePattern, lambda p: p.Toggle()),
            ("select", U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern, lambda p: p.Select()),
            ("expand", U.UIA_ExpandCollapsePatternId, U.IUIAutomationExpandCollapsePattern, flip),
        )
        for action, pattern_id, interface, call in attempts:
            if action not in element.actions:
                continue
            pattern = self._pattern(raw, pattern_id, interface)
            if pattern is None:
                continue
            press_without_hanging(lambda call=call, pattern=pattern: call(pattern), delivered)
            return True
        return False

    def focus(self, element: Element) -> bool:
        try:
            element.handle.SetFocus()
            return True
        except COM_ERRORS:
            return False

    def is_focused(self, element: Element) -> bool:
        try:
            return bool(self.auto.CompareElements(self.auto.GetFocusedElement(), element.handle))
        except COM_ERRORS:
            return False

    def set_value(self, element: Element, text: str) -> bool:
        """Replace the content directly, then read it back. False means: type it instead."""
        raw = element.handle
        pattern = self._pattern(raw, U.UIA_ValuePatternId, U.IUIAutomationValuePattern)
        if pattern is None:
            return False
        try:
            if classic.is_edit(raw.CachedClassName, raw.CachedNativeWindowHandle):
                classic.replace_text(raw.CachedNativeWindowHandle, text)
            else:
                pattern.SetValue(text)
            return _same_text(pattern.CurrentValue or "", text)
        except COM_ERRORS:
            return False

    def slide(self, element: Element, text: str) -> bool:
        """Move a slider to a number. False means that this element is none."""
        raw = element.handle
        if element.role not in slider.ROLES or self._pattern(raw, U.UIA_RangeValuePatternId, U.IUIAutomationRangeValuePattern) is None:
            return False
        label = ""
        try:
            if value := self._pattern(raw, U.UIA_ValuePatternId, U.IUIAutomationValuePattern):
                if element.role == "spinner" and not value.CurrentIsReadOnly:
                    return False  # a number box, which takes text
                label = value.CurrentValue or ""
        except COM_ERRORS as exc:
            raise PlatformError("the element went away") from exc
        try:
            slider.move(raw, label, text)
        except slider.Stuck as exc:
            if not self.focus(element):
                raise
            raise PlatformError(f"{exc}. It may only listen to the keyboard, which it has now: try the arrow keys and look at its value") from exc
        return True

    def choose(self, element: Element, text: str) -> bool:
        """Pick an option in a drop-down list by name. False means it also takes free text and
        has no such option. A wrong name in a fixed list reports the real options."""
        raw = element.handle
        if classic.is_list_only(raw.CachedClassName, raw.CachedNativeWindowHandle):
            names = classic.options(raw.CachedNativeWindowHandle)
            if not classic.select(raw.CachedNativeWindowHandle, names.index(_best_option(text, names))):
                raise PlatformError("the app refused that choice")
            return True
        box = self._pattern(raw, U.UIA_ExpandCollapsePatternId, U.IUIAutomationExpandCollapsePattern)
        items = self._is(U.UIA_ControlTypePropertyId, _BY_NAME["listitem"])
        try:
            if box:
                box.Expand()
            deadline = time.monotonic() + _LIST_WAIT
            while True:
                found = raw.FindAllBuildCache(U.TreeScope_Descendants, items, self.cache)
                options = {(o := found.GetElement(i)).CachedName or "": o for i in range(found.Length)}
                if options or not box or time.monotonic() > deadline:
                    break
                time.sleep(0.03)
            if "set" in element.actions and not options:
                return False
            chosen = options[_best_option(text, list(options))]
            pattern = self._pattern(chosen, U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern)
            if pattern is None:
                raise PlatformError("that list does not let me choose an option")
            pattern.Select()
            return True
        except COM_ERRORS as exc:
            raise PlatformError("the app refused that choice") from exc
        finally:
            if box:
                try:
                    box.Collapse()
                except COM_ERRORS:
                    pass

    def scroll(self, hwnd: int, element: Element | None, direction: str, amount: int) -> bool:
        pattern = self._pattern(element.handle, U.UIA_ScrollPatternId, U.IUIAutomationScrollPattern) if element else None
        if pattern is None:
            pattern = self._largest_scroller(hwnd, vertical=direction not in {"left", "right"})
        if pattern is None:
            return False
        nothing, back, forward = U.ScrollAmount_NoAmount, U.ScrollAmount_SmallDecrement, U.ScrollAmount_SmallIncrement
        keep = -1.0
        try:
            if direction in {"top", "bottom"}:
                pattern.SetScrollPercent(keep, 0.0 if direction == "top" else 100.0)
                return True
            step = back if direction in {"up", "left"} else forward
            for _ in range(amount * 3):  # one wheel notch is three lines
                if direction in {"up", "down"}:
                    pattern.Scroll(nothing, step)
                else:
                    pattern.Scroll(step, nothing)
            return True
        except COM_ERRORS:
            return False

    def _largest_scroller(self, hwnd: int, vertical: bool) -> Any | None:
        try:
            found = self.auto.ElementFromHandle(hwnd).FindAllBuildCache(
                U.TreeScope_Subtree, self._scrollable, self.cache
            )
            candidates = [found.GetElement(i) for i in range(found.Length)]
        except COM_ERRORS:
            return None
        best, best_area = None, 0
        for raw in candidates:
            pattern = self._pattern(raw, U.UIA_ScrollPatternId, U.IUIAutomationScrollPattern)
            try:
                if pattern is None:
                    continue
                if not (pattern.CurrentVerticallyScrollable if vertical else pattern.CurrentHorizontallyScrollable):
                    continue
                box = raw.CachedBoundingRectangle
            except COM_ERRORS:
                continue
            area = (box.right - box.left) * (box.bottom - box.top)
            if area > best_area:
                best, best_area = pattern, area
        return best


def _readable(automation_id: str) -> str:
    """Developer ids are a useful last resort ("btnSave"), but numbers and GUIDs are not."""
    letters = sum(c.isalpha() for c in automation_id)
    return automation_id if 3 <= len(automation_id) <= 40 and letters * 2 > len(automation_id) else ""


def _best_option(text: str, names: list[str]) -> str:
    best = max(names, key=lambda name: score(normalise(text), normalise(name)), default="")
    if score(normalise(text), normalise(best)) < ACCEPT:
        listed = ", ".join(names[:20]) or "none that I can read"
        raise PlatformError(f"there is no option {text!r}. The options are: {listed}")
    return best


def _same_text(left: str, right: str) -> bool:
    return left.replace("\r\n", "\n").replace("\r", "\n").rstrip() == right.replace("\r\n", "\n").rstrip()


def _is_noise(element: Element, last_name: str) -> bool:
    if element.hint in _SCROLLBAR_PARTS and element.role == "button":
        return True
    if element.role in _STRUCTURE and not (element.name and element.actions):
        return True
    if element.role == "text" and (not element.name or element.name == last_name):
        return True
    return element.rect is not None and element.rect.area == 0


def finish(items: list[Element | None], count: int, first_id: int, limit: int) -> tuple[list[Element], bool]:
    """From elements in reading order, `count` found in all, to the list shown: noise left out, ids
    given in order, and cut to `limit`. Also says whether anything was cut."""
    elements: list[Element] = []
    last_name = ""
    for item in items[: limit * 4]:
        if item is None or _is_noise(item, last_name):
            continue
        elements.append(replace(item, id=first_id + len(elements)))
        last_name = item.name
    return _keep_useful(elements, limit), count > limit * 4 or len(elements) > limit


def _keep_useful(elements: list[Element], limit: int) -> list[Element]:
    """Over the limit, drop plain text before controls, and keep the original order and ids."""
    if len(elements) <= limit:
        return elements
    ranked = sorted(elements, key=lambda e: (not (e.focused or "set" in e.actions), not e.clickable, e.id))
    return sorted(ranked[:limit], key=lambda e: e.id)
