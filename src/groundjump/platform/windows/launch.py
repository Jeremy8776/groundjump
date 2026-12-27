"""Start an app or a web page, and wait for the window that comes of it.

Windows does not say which window that is, and others change in the meantime: a message arrives and Discord changes its
title. So a sign only counts at once when it can hardly come from elsewhere:
- a new window comes to the front;
- a window of this very app comes to the front or changes its title.
After GRACE seconds without one, the app was most likely open already and Windows kept it as it was. Then its window is
brought forward, or else a new window that opened behind, or else the window that the start put in front is taken. That
last one is no sign when the window in front has closed itself, as the command box does: then the one behind it is next.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import PureWindowsPath

from ...core.appnames import named
from ...core.elements import Window
from ...core.matching import normalise
from ...core.safety_words import BROWSERS
from ..base import PlatformError
from . import focus, win32

GRACE, LIMIT, _STEP = 1.5, 8.0, 0.05  # seconds
_PARTS = re.compile(r"\s[-\u2013\u2014|]\s")  # "Report - Word": the app comes last

Belongs = Callable[[Window], bool]


def windows_of(name: str, app_id: str) -> Belongs:
    """Tells the windows of an installed app by their program, or by the name at the end of the title."""
    installed = {normalise(name), normalise(re.sub(r"\(.*?\)", "", name))} - {""}  # "Outlook (new)" calls itself Outlook
    program = PureWindowsPath(app_id).stem.casefold() if app_id.casefold().endswith(".exe") else ""

    def test(window: Window) -> bool:
        if program and window.app == program:
            return True
        return any(named(normalise(text), installed) for text in (window.app, _PARTS.split(window.title)[-1]))

    return test


def browsers() -> Belongs:
    """Tells the windows of a browser: a well-known one, or the one that opens web pages on this computer."""
    known = BROWSERS | {win32.default_browser()} - {""}
    return lambda window: window.app in known


def launch(start: Callable[[], None], name: str, belongs: Belongs, ours: Callable[[int], bool]) -> None:
    """Returns once its window is in front. `ours` tells Groundjump's own windows."""
    before = {h: win32.title_of(h) for h in win32.top_level()}
    front = win32.foreground()
    behind = [h for h in before if h != front and win32.is_app_window(h) and not ours(h)]
    behind = {*behind[:1], *[h for h in behind if not win32.is_topmost(h)][:1]}  # either may be next
    try:
        start()
    except OSError as exc:
        raise PlatformError(f"could not open {name}: {exc}") from exc
    began, kept_behind = time.monotonic(), False
    while (passed := time.monotonic() - began) < LIMIT:
        now = win32.foreground()
        apps = [h for h in win32.top_level() if win32.is_app_window(h, minimised=True) and not ours(h)]
        if now in apps and now not in before:
            return
        of_app = [h for h in apps if belongs(win32.describe(h))]
        if now != front and now in of_app:
            return
        wanted = [h for h in of_app if h not in before or win32.title_of(h) != before[h]]
        if passed >= GRACE:
            wanted += sorted(of_app, key=lambda h: h != now)  # the one in front first
            wanted += [h for h in apps if h not in before]
            if now != front and now in apps and front and (now not in behind or win32.is_app_window(front)):
                wanted.append(now)
        if wanted:
            if focus.reach(wanted[0]):
                return
            kept_behind = True
        time.sleep(_STEP)
    if kept_behind:
        raise PlatformError(f"{name} is open, but Windows did not let me bring it to the front. Click it on the taskbar")
    raise PlatformError(f"{name} did not open a window. It may be open already, under another name")
