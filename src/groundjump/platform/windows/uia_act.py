"""Acting on one element through UI Automation: press, focus, fill in, choose, slide and scroll.

A part of Uia (a mixin), split out by responsibility. The same rules hold: one thread, and a COM error means that the
element or the app went away. False means "not possible this way, and nothing was sent", so the caller may use the
mouse or the keyboard instead.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import comtypes
import comtypes.client

from ...core.elements import Element
from ...core.matching import ACCEPT, normalise, score
from ..base import PlatformError
from . import classic, slider
from .press import Delivered, flip, press_without_hanging

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

COM_ERRORS = (comtypes.COMError, OSError, ValueError)  # ValueError: a NULL pointer from comtypes
_LIST_WAIT = 0.6  # seconds; browsers fill a drop-down list a moment after it opens


class Acting:
    auto: Any
    cache: Any
    _scrollable: Any

    if TYPE_CHECKING:  # given by Uia

        def _is(self, prop: int, value: Any) -> Any: ...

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
        items = self._is(U.UIA_ControlTypePropertyId, U.UIA_ListItemControlTypeId)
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


def _best_option(text: str, names: list[str]) -> str:
    best = max(names, key=lambda name: score(normalise(text), normalise(name)), default="")
    if score(normalise(text), normalise(best)) < ACCEPT:
        listed = ", ".join(names[:20]) or "none that I can read"
        raise PlatformError(f"there is no option {text!r}. The options are: {listed}")
    return best


def _same_text(left: str, right: str) -> bool:
    return left.replace("\r\n", "\n").replace("\r", "\n").rstrip() == right.replace("\r\n", "\n").rstrip()
