"""Windows UI Automation through COM: read the element tree and single elements. Acting on one is in uia_act.py.

Speed comes from one idea: ask for everything in a single cross-process call (FindAll with a
cache request and a server-side filter), then read the answers from local memory.

Must be created and used on one thread. COM errors mean "the element or app went away" and
surface as None or PlatformError, never as a crash.
"""

from __future__ import annotations

from ctypes.wintypes import POINT
from dataclasses import replace
from typing import Any

import comtypes
import comtypes.client

from ...core.elements import Element, Rect
from ..base import PlatformError
from . import slider, visible
from .uia_act import COM_ERRORS, Acting
from .win32 import root, shows_web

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


class Uia(Acting):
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
        self._windowed = self.auto.CreateTreeWalker(self.auto.CreateNotCondition(self._is(U.UIA_NativeWindowHandlePropertyId, 0)))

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
            return bool(found) and self._inside(raw, found, _CLIMB_OUT)
        except COM_ERRORS:
            return False

    def window_of(self, raw: Any) -> int:
        """The top-level window that an element is part of, 0 when that is not known. The process does not tell: Settings,
        and apps with a web view, show what another process draws in a child window of theirs."""
        try:
            near = self._windowed.NormalizeElementBuildCache(raw, self.cache)  # itself, or the nearest around it
            return root(near.CachedNativeWindowHandle) if near and near.CachedNativeWindowHandle else 0
        except COM_ERRORS:
            return 0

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
                if role == "combobox":  # a list without free text has no value to write, but `choose` picks from it
                    actions.add("set")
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


def _readable(automation_id: str) -> str:
    """Developer ids are a useful last resort ("btnSave"), but numbers and GUIDs are not."""
    letters = sum(c.isalpha() for c in automation_id)
    return automation_id if 3 <= len(automation_id) <= 40 and letters * 2 > len(automation_id) else ""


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
