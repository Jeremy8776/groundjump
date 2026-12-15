"""Screens from RandR, and moving windows with EWMH messages to the window manager, on X11.

Follows platform/windows/layout.py: the window manager is asked, then Groundjump waits until the window
really is where it should be. X11 has one scaling for the whole desktop, so every screen gets the same scale.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from ..core.arrange import PARTS, carried, placed
from ..core.elements import Rect
from ..core.screens import Screen, after, ordered, screen_at
from .base import PlatformError
from .linux_x11 import X11

_ADD, _REMOVE = 1, 0
_MAXIMISED = ("_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ")


def screens(x: X11) -> list[Screen]:
    from Xlib.ext import randr

    with x.lock:
        try:
            found = randr.get_monitors(x.root, True).monitors
        except x.error.XError:
            found = []
        work = x.prop(x.root.id, "_NET_WORKAREA")
        scale = _scale(x)
    desktop = Rect(*work[:4]) if work and len(work) >= 4 else None
    if not found:  # no RandR: the whole screen
        geometry = x.root.get_geometry()
        whole = Rect(0, 0, geometry.width, geometry.height)
        return [Screen(whole, (desktop and whole.shared(desktop)) or whole, True, scale, 0)]
    made = []
    for monitor in found:
        whole = Rect(monitor.x, monitor.y, monitor.width_in_pixels, monitor.height_in_pixels)
        made.append(Screen(whole, (desktop and whole.shared(desktop)) or whole, bool(monitor.primary), scale, monitor.name))
    if not any(s.main for s in made):  # no primary set: the one at the top left counts as the main one
        first = min(made, key=lambda s: (s.rect.x, s.rect.y))
        made = [Screen(s.rect, s.work, s is first, s.scale, s.id) for s in made]
    return ordered(made)


def _scale(x: X11) -> float:
    """From Xft.dpi, which desktops set for the scaling of everything."""
    for line in (x.root.get_full_property(x.atom("RESOURCE_MANAGER"), x.X.AnyPropertyType) or _Empty).value.splitlines():
        name, _, value = (line.decode("latin-1") if isinstance(line, bytes) else line).partition(":")
        if name.strip() == "Xft.dpi":
            try:
                return round(float(value) / 96, 2)
            except ValueError:
                return 1.0
    return 1.0


class _Empty:
    value = b""


def _until(test: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + 1
    while not test():
        if time.monotonic() > deadline:
            raise PlatformError(f"that window did not {what}")
        time.sleep(0.01)


def _maximised(x: X11, wid: int) -> bool:
    return all(state in x.states(wid) for state in _MAXIMISED)


def _minimised(x: X11, wid: int) -> bool:
    return "_NET_WM_STATE_HIDDEN" in x.states(wid)


def _restore(x: X11, wid: int) -> None:
    if _minimised(x, wid):
        x.activate(wid)
        _until(lambda: not _minimised(x, wid), "come back")
    if any(state in x.states(wid) for state in _MAXIMISED):
        x.message(wid, "_NET_WM_STATE", [_REMOVE, x.atom(_MAXIMISED[0]), x.atom(_MAXIMISED[1]), 2])
        _until(lambda: not any(state in x.states(wid) for state in _MAXIMISED), "go back to its normal size")


def _move(x: X11, wid: int, to: Rect) -> None:
    """`to` is the frame. EWMH takes the place of the frame but the size of the inside, so allow for borders."""
    before = x.frame(wid)
    if before == to:
        return
    left, right, top, bottom = (x.prop(wid, "_NET_FRAME_EXTENTS") or [0, 0, 0, 0])[:4]
    flags = 1 | (0xF << 8) | (2 << 12)  # north west gravity, x y w h given, sent by a tool
    x.message(wid, "_NET_MOVERESIZE_WINDOW", [flags, to.x, to.y, max(to.w - left - right, 1), max(to.h - top - bottom, 1)])
    _until(lambda: x.frame(wid) != before, "move")


def arrange(x: X11, wid: int, place: str, screen: Screen | None = None) -> None:
    if place == "minimise":
        x.message(wid, "WM_CHANGE_STATE", [3])  # iconic
        return _until(lambda: _minimised(x, wid), "minimise")
    if place == "restore":
        return _restore(x, wid)
    now = screens(x)
    here = screen_at(x.frame(wid), now)
    if here is None:
        raise PlatformError("the screens are changing just now")
    there = after(here, now) if place == "next_screen" else screen or here
    if there is None:
        raise PlatformError("there is only one screen")
    if there not in now:
        raise PlatformError("that screen has changed or is not connected any more")
    if place in PARTS:
        _restore(x, wid)
        return _move(x, wid, placed(there.work, place))
    full = _maximised(x, wid)
    if there != here:
        _restore(x, wid)
        frame = x.frame(wid)
        if frame:
            _move(x, wid, carried(frame, here.work, there.work))
    if full or place == "maximise":
        x.message(wid, "_NET_WM_STATE", [_ADD, x.atom(_MAXIMISED[0]), x.atom(_MAXIMISED[1]), 2])
        _until(lambda: _maximised(x, wid), "maximise")
