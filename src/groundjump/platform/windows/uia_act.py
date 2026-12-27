"""Acting on one element through UI Automation: press, focus, fill in, choose, slide and scroll.

A part of Uia (a mixin), split out by responsibility. The same rules hold: one thread, and a COM error means that the
element or the app went away. False means "not possible this way, and nothing was sent", so the caller may use the
mouse or the keyboard instead.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from ctypes.wintypes import POINT
from typing import TYPE_CHECKING, Any

import comtypes
import comtypes.client

from ...core.elements import Element
from ...core.matching import ACCEPT, normalise, score
from ..base import PlatformError
from . import classic, slider
from .press import Delivered, flip, press_without_hanging
from .win32 import rect_of, shows_web

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

COM_ERRORS = (comtypes.COMError, OSError, ValueError)  # ValueError: a NULL pointer from comtypes
_LIST_WAIT = 0.6  # seconds; browsers fill a drop-down list a moment after it opens
_APPLY_WAIT, _STEP = 0.3, 0.02  # seconds; browsers take a new text, and the focus, a moment after they are told to
_CLIMB_IN = 25  # parents to climb from the focus, looking for the box around it
_BOXES = {"combobox", "spinner"}  # these hand the focus on to a text box inside them
_SCROLLERS = 8  # areas that scroll, one inside the other


class Acting:
    auto: Any
    cache: Any
    _scrollable: Any

    if TYPE_CHECKING:  # given by Uia

        def _is(self, prop: int, value: Any) -> Any: ...
        def window_of(self, raw: Any) -> int: ...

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
        """Whether it has the focus, or gets it within _APPLY_WAIT."""
        return _soon(lambda: self._has_focus(element))

    def _has_focus(self, element: Element) -> bool:
        try:
            focus = self.auto.GetFocusedElement()
            if self.auto.CompareElements(focus, element.handle):
                return True
            return element.role in _BOXES and self._inside(focus, element.handle, _CLIMB_IN)
        except COM_ERRORS:
            return False

    def _inside(self, raw: Any, container: Any, climb: int) -> bool:
        """Whether `container` is one of the first `climb` parents of `raw`. Raises COM errors."""
        walker, above = self.auto.RawViewWalker, raw
        for _ in range(climb):
            above = walker.GetParentElement(above)
            if not above:
                return False
            if self.auto.CompareElements(above, container):
                return True
        return False

    def set_value(self, element: Element, text: str) -> bool:
        """Replace the content directly, then read it back until it shows. False means: type it instead."""
        raw = element.handle
        pattern = self._pattern(raw, U.UIA_ValuePatternId, U.IUIAutomationValuePattern)
        if pattern is None:
            return False
        try:
            if classic.is_edit(raw.CachedClassName, raw.CachedNativeWindowHandle):
                classic.replace_text(raw.CachedNativeWindowHandle, text)
            else:
                pattern.SetValue(text)
        except COM_ERRORS:
            return False
        return _soon(lambda: self.holds(element, text))

    def holds(self, element: Element, text: str) -> bool:
        """Whether the field says exactly this now."""
        pattern = self._pattern(element.handle, U.UIA_ValuePatternId, U.IUIAutomationValuePattern)
        try:
            return pattern is not None and _same_text(pattern.CurrentValue or "", text)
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
        """Pick an option in a drop-down list by name. False means that it takes free text, and that nothing was
        done. A wrong name in a fixed list reports the real options.

        A box to type in, such as a search box, is left to the caller: what it lists are suggestions, and picking one
        could start a search that nobody asked for."""
        raw = element.handle
        if classic.is_list_only(raw.CachedClassName, raw.CachedNativeWindowHandle):
            names = classic.options(raw.CachedNativeWindowHandle)
            if not classic.select(raw.CachedNativeWindowHandle, names.index(_best_option(text, names))):
                raise PlatformError("the app refused that choice")
            return True
        free = self._writable(raw)
        if free and self._pattern(raw, U.UIA_TextPatternId, U.IUIAutomationTextPattern):
            return False
        try:
            # a browser says of every list that it can be written to. One without text to select is a fixed list
            free = free and raw.CurrentFrameworkId != "Chrome"
            if free:
                options = self._options(raw)
                if same := next((o for name, o in options.items() if normalise(name) == normalise(text)), None):
                    return self._select(same)
                if self.set_value(element, text):
                    return True
            return self._choose_opened(raw, text, free)
        except COM_ERRORS as exc:
            raise PlatformError("the app refused that choice") from exc

    def _choose_opened(self, raw: Any, text: str, free: bool) -> bool:
        box = self._pattern(raw, U.UIA_ExpandCollapsePatternId, U.IUIAutomationExpandCollapsePattern)
        try:
            if box:
                box.Expand()
            deadline = time.monotonic() + _LIST_WAIT
            while not (options := self._options(raw)) and box and time.monotonic() < deadline:
                time.sleep(0.03)
            if free and not options:
                return False
            return self._select(options[_best_option(text, list(options))])
        finally:
            if box:
                try:
                    box.Collapse()
                except COM_ERRORS:
                    pass

    def _writable(self, raw: Any) -> bool:
        pattern = self._pattern(raw, U.UIA_ValuePatternId, U.IUIAutomationValuePattern)
        try:
            return pattern is not None and not pattern.CurrentIsReadOnly
        except COM_ERRORS:
            return False

    def _options(self, raw: Any) -> dict[str, Any]:
        items = self._is(U.UIA_ControlTypePropertyId, U.UIA_ListItemControlTypeId)
        found = raw.FindAllBuildCache(U.TreeScope_Descendants, items, self.cache)
        return {(o := found.GetElement(i)).CachedName or "": o for i in range(found.Length)}

    def _select(self, option: Any) -> bool:
        pattern = self._pattern(option, U.UIA_SelectionItemPatternId, U.IUIAutomationSelectionItemPattern)
        if pattern is None:
            raise PlatformError("that list does not let me choose an option")
        pattern.Select()
        return True

    def scroll(self, hwnd: int, element: Element | None, direction: str, amount: int) -> bool:
        pattern = self._pattern(element.handle, U.UIA_ScrollPatternId, U.IUIAutomationScrollPattern) if element else None
        if pattern is None:
            upright = direction not in {"left", "right"}
            pattern = self._scroller_in_the_middle(hwnd, upright) if shows_web(hwnd) else self._largest_scroller(hwnd, upright)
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
        return self._largest(candidates, vertical)

    def _scroller_in_the_middle(self, hwnd: int, vertical: bool) -> Any | None:
        """For a web page: the largest area around the middle of the window that scrolls. Searching all of a long page
        for one takes seconds, see visible.py, and going up from one place does not depend on its length."""
        found = []
        try:
            raw = self.auto.ElementFromPointBuildCache(POINT(*rect_of(hwnd).center), self.cache)
            if self.window_of(raw) != hwnd:
                return None  # another window lies over it
            walker = self.auto.CreateTreeWalker(self._scrollable)
            raw = walker.NormalizeElementBuildCache(raw, self.cache)  # itself, or the nearest one around it
            while raw and len(found) < _SCROLLERS:
                found.append(raw)
                raw = walker.GetParentElementBuildCache(raw, self.cache)
        except COM_ERRORS:
            pass  # what was found so far will do
        return self._largest(found, vertical)

    def _largest(self, candidates: list[Any], vertical: bool) -> Any | None:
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


def _soon(test: Callable[[], bool]) -> bool:
    """Whether it is true now, or within _APPLY_WAIT."""
    deadline = time.monotonic() + _APPLY_WAIT
    while not test():
        if time.monotonic() > deadline:
            return False
        time.sleep(_STEP)
    return True


def _same_text(left: str, right: str) -> bool:
    return left.replace("\r\n", "\n").replace("\r", "\n").rstrip() == right.replace("\r\n", "\n").rstrip()
