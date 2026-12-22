"""Read and move sliders through UI Automation, without the mouse.

Invariants:
- Used on the worker thread only, like the rest of UI Automation.
- `move` reports success only after the slider itself says that it moved. It never falls back to keys or the mouse.
- A classic Win32 or WinForms slider is read and moved with its own messages, see classic.scale.
"""

from __future__ import annotations

import time
from typing import Any

import comtypes
import comtypes.client

from ...core.ranges import Range, plain
from ..base import PlatformError
from . import classic

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as U  # noqa: E402

ROLES = frozenset({"slider", "spinner"})
PROPERTIES = (
    U.UIA_IsRangeValuePatternAvailablePropertyId, U.UIA_RangeValueValuePropertyId, U.UIA_RangeValueIsReadOnlyPropertyId,
    U.UIA_RangeValueMinimumPropertyId, U.UIA_RangeValueMaximumPropertyId, U.UIA_RangeValueSmallChangePropertyId,
)  # fmt: skip
_ERRORS = (comtypes.COMError, OSError, ValueError)  # ValueError: a NULL pointer from comtypes
_SHOWS_S, _STEP_S = 0.5, 0.02  # browsers move a slider a moment after they are told to


class Stuck(PlatformError):
    """It was told to move and did not. Some that a web page draws itself only listen to the keyboard."""


def read(raw: Any, label: str = "") -> tuple[Range, bool] | None:
    """(where it stands, whether it can be moved) from the cached properties, or None when it has no scale."""
    get = raw.GetCachedPropertyValue
    if not get(U.UIA_IsRangeValuePatternAvailablePropertyId):
        return None
    if classic.is_slider(raw.CachedClassName, raw.CachedNativeWindowHandle):
        try:
            found = Range(*classic.scale(raw.CachedNativeWindowHandle), 1)
        except PlatformError:
            return None  # the app does not answer
        return (found, True) if found.usable else None
    try:
        value, low, high, step = (float(get(prop)) for prop in (
            U.UIA_RangeValueValuePropertyId, U.UIA_RangeValueMinimumPropertyId,
            U.UIA_RangeValueMaximumPropertyId, U.UIA_RangeValueSmallChangePropertyId,
        ))  # fmt: skip
    except (TypeError, ValueError):
        return None
    found = Range(value, low, high, step, label)
    return (found, not get(U.UIA_RangeValueIsReadOnlyPropertyId)) if found.usable else None


def move(raw: Any, label: str, text: str) -> None:
    """Put it on the number in `text`. Raises PlatformError when that is no place on it, and Stuck when it did not move."""
    hwnd = raw.CachedNativeWindowHandle
    old = classic.is_slider(raw.CachedClassName, hwnd)
    try:
        if old:
            now = Range(*classic.scale(hwnd), 1)
        else:
            pattern = raw.GetCurrentPattern(U.UIA_RangeValuePatternId).QueryInterface(U.IUIAutomationRangeValuePattern)
            now = Range(pattern.CurrentValue, pattern.CurrentMinimum, pattern.CurrentMaximum, pattern.CurrentSmallChange, label)
    except _ERRORS as exc:
        raise PlatformError("that slider does not let me move it") from exc
    if not now.usable:
        raise PlatformError("that slider does not say how far it goes")
    try:
        goal = now.wanted(text)
    except ValueError as exc:
        raise PlatformError(f"that slider is not moved: {exc}") from exc
    if goal == now.value:
        return
    try:
        if old:
            classic.slide(hwnd, round(goal))
        else:
            pattern.SetValue(goal)
        ends = time.monotonic() + _SHOWS_S
        while (stands := classic.scale(hwnd)[0] if old else pattern.CurrentValue) == now.value and time.monotonic() < ends:
            time.sleep(_STEP_S)
    except _ERRORS as exc:
        raise PlatformError("the app refused to move that slider") from exc
    # less than one step away, staying put is right: 41 on a slider that goes in fives
    if stands == now.value and abs(goal - stands) >= now.step:
        raise Stuck(f"that slider stayed at {plain(stands)}")
