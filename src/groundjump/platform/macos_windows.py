"""Windows and screens on macOS: which windows there are, a stable number for each, screens, and moving windows.

The window list comes from CGWindowListCopyWindowInfo: one call, front to back, live, and with a stable
CGWindowID per window. AX has no public window number, so an AX window is matched to its CGWindowID by its
app, its bounds and its title. Both use points from the top left of the main screen.

Screens: CGDisplayBounds is live and already top left. Only NSScreen knows the work area without the menu bar
and the Dock, and NSScreen counts from the bottom left of the main screen, so its rectangles are turned over.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..core.arrange import PARTS, carried, placed
from ..core.elements import Rect, Window
from ..core.screens import Screen, after, ordered, screen_at
from .base import PlatformError
from .macos_ax import SUCCESS, Reader, constant

MAX_DISPLAYS = 16


@dataclass(frozen=True)
class Entry:
    """One window from the window server."""

    id: int
    pid: int
    app: str
    title: str
    rect: Rect

    def window(self) -> Window:
        return Window(self.id, self.title or self.app, self.app.casefold(), self.pid, self.rect)


def entries(quartz: Any, skip: set[int]) -> list[Entry]:
    """Ordinary app windows on screen, front to back, without those of the apps in `skip`."""
    options = quartz.kCGWindowListOptionOnScreenOnly | quartz.kCGWindowListExcludeDesktopElements
    found = []
    for info in quartz.CGWindowListCopyWindowInfo(options, quartz.kCGNullWindowID) or []:
        pid = int(info.get("kCGWindowOwnerPID", 0))
        bounds = info.get("kCGWindowBounds") or {}
        rect = Rect(*(round(float(bounds.get(k, 0))) for k in ("X", "Y", "Width", "Height")))
        if info.get("kCGWindowLayer", 0) != 0 or pid in skip or float(info.get("kCGWindowAlpha", 1)) == 0:
            continue
        if rect.w < 40 or rect.h < 40:  # tool tips and drag images also live on layer 0
            continue
        # kCGWindowName needs the Screen Recording permission since macOS 10.15, so it may be missing
        title = str(info.get("kCGWindowName") or "")
        found.append(Entry(int(info["kCGWindowNumber"]), pid, str(info.get("kCGWindowOwnerName") or ""), title, rect))
    return found


def may_take_pictures(quartz: Any) -> bool:
    """The Screen Recording permission. Before macOS 10.15 there was none."""
    return not hasattr(quartz, "CGPreflightScreenCaptureAccess") or bool(quartz.CGPreflightScreenCaptureAccess())


def match(pid: int, title: str, rect: Rect | None, known: list[Entry]) -> Entry | None:
    """The window server's entry for an AX window. None when it is not clear."""
    mine = [e for e in known if e.pid == pid]
    if rect is not None:
        placed_there = [e for e in mine if e.rect == rect]
        if len(placed_there) > 1 and title:
            placed_there = [e for e in placed_there if e.title == title] or placed_there
        if placed_there:
            return placed_there[0]
    return mine[0] if len(mine) == 1 else None


def fallback_id(cf: Any, ref: Any) -> int:
    """A number for an AX window the window server did not show: negative, so it never meets a CGWindowID.
    CFHash agrees with CFEqual, so it stays the same for the same window."""
    return -1 - (int(cf.CFHash(ref)) & 0x7FFFFFFF)


# ------------------------------------------------------------------ screens


def screens(quartz: Any, appkit: Any) -> list[Screen]:
    error, ids, count = quartz.CGGetActiveDisplayList(MAX_DISPLAYS, None, None)
    if error != SUCCESS:
        return []
    main = quartz.CGMainDisplayID()
    work = _work_areas(appkit, quartz.CGDisplayBounds(main).size.height)
    found = []
    for display in list(ids)[:count]:
        box = quartz.CGDisplayBounds(display)
        rect = Rect(round(box.origin.x), round(box.origin.y), round(box.size.width), round(box.size.height))
        mode = quartz.CGDisplayCopyDisplayMode(display)
        points = quartz.CGDisplayModeGetWidth(mode) if mode is not None else 0
        scale = quartz.CGDisplayModeGetPixelWidth(mode) / points if points else 1.0
        found.append(Screen(rect, work.get(int(display), rect), display == main, scale, int(display)))
    return ordered(found)


def _work_areas(appkit: Any, main_height: float) -> dict[int, Rect]:
    """Display id -> visible frame, turned to count from the top. NSScreen is only refreshed by the main run
    loop, so after a screen change this can be out of date: then the whole screen is used."""
    areas = {}
    for screen in appkit.NSScreen.screens() or []:
        number = screen.deviceDescription().get("NSScreenNumber")
        frame = screen.visibleFrame()
        top = main_height - (frame.origin.y + frame.size.height)
        areas[int(number)] = Rect(round(frame.origin.x), round(top), round(frame.size.width), round(frame.size.height))
    return {n: r for n, r in areas.items() if r.w > 0 and r.h > 0}


# ------------------------------------------------------------------ arranging


class Mover:
    """Moves one AX window, and checks that it really went."""

    def __init__(self, reader: Reader, ref: Any) -> None:
        self.reader, self.ref, self.ax = reader, ref, reader.fw.ax

    def frame(self) -> Rect | None:
        got = self.reader.many(self.ref, ["AXPosition", "AXSize"])
        return self.reader.rect(got["AXPosition"], got["AXSize"]) if got else None

    def flag(self, name: str) -> bool:
        return bool(self.reader.get(self.ref, name))

    def set_flag(self, name: str, on: bool, what: str) -> None:
        if self.flag(name) == on:
            return
        self.ax.AXUIElementSetAttributeValue(self.ref, name, on)
        until(lambda: self.flag(name) == on, what)

    def put(self, to: Rect) -> None:
        """Size, place, then size again: macOS keeps a window inside the screen it is on, so a size that only
        fits on the new screen is cut short the first time."""
        point = constant(self.ax, "kAXValueTypeCGPoint", "kAXValueCGPointType")
        size = constant(self.ax, "kAXValueTypeCGSize", "kAXValueCGSizeType")
        before = self.frame()
        if before == to:
            return
        where = self.ax.AXValueCreate(point, (float(to.x), float(to.y)))
        extent = self.ax.AXValueCreate(size, (float(to.w), float(to.h)))
        for name, value in (("AXSize", extent), ("AXPosition", where), ("AXSize", extent)):
            if self.ax.AXUIElementSetAttributeValue(self.ref, name, value) != SUCCESS and name == "AXPosition":
                raise PlatformError("macOS did not let me move that window")
        until(lambda: (now := self.frame()) is not None and abs(now.x - to.x) <= 2 and abs(now.y - to.y) <= 2, "move")


def until(test: Callable[[], bool], what: str, seconds: float = 1.0) -> None:
    deadline = time.monotonic() + seconds
    while not test():
        if time.monotonic() > deadline:
            raise PlatformError(f"that window did not {what}")
        time.sleep(0.01)


def arrange(mover: Mover, place: str, screen: Screen | None, now: list[Screen]) -> None:
    """Following core.arrange, like the Windows backend. A maximised window here fills the work area: the green
    button's full screen opens a Space of its own, which nothing else can share."""
    if place == "minimise":
        return mover.set_flag("AXMinimized", True, "minimise")
    if place == "restore":
        mover.set_flag("AXFullScreen", False, "leave full screen")
        return mover.set_flag("AXMinimized", False, "come back")
    mover.set_flag("AXMinimized", False, "come back")
    frame = mover.frame()
    here = screen_at(frame, now)
    if frame is None or here is None:
        raise PlatformError("I cannot tell which screen that window is on")
    there = after(here, now) if place == "next_screen" else screen or here
    if there is None:
        raise PlatformError("there is only one screen")
    if there not in now:
        raise PlatformError("that screen has changed or is not connected any more")
    if place in PARTS:
        return mover.put(placed(there.work, place))
    full = frame == here.work
    if place == "maximise" or full:
        return mover.put(there.work)
    if there != here:
        mover.put(carried(frame, here.work, there.work))
