"""Waiting for words on the screen, with no model call per look: "tell me when the download is finished".

`{"do":"wait","until":"Download complete"}` ends when these words show in the window it started in, and
`{"do":"wait","gone":"Downloading"}` when these have gone. With both, whichever comes first. Then the model gets the
new screen once, and tells the user.

Invariants:
- It only looks. No window comes to the front, and nothing is pressed or moved, also when the user works in another
  window meanwhile. A window behind others is read with `Platform.snapshot_of`. Where that does not work, the user is
  told once, and the wait goes on when the window is in front again.
- It costs little: the platform's sign of a change says when to look, with a slow look beside it because some apps tell
  nobody. After each look it rests REST times as long as that took.
- Whole words count, never a likeness: "complete" is not "incomplete". The value of a secret field is never looked at.
- `gone` needs two looks in a row, and a window with nothing in it does not count: a busy app looks empty for a moment.
- Something new from the user ends it at once, and a stop cancels the task. MAX_S is the longest it lasts, and TOTAL_S the
  longest for all of them in one task. Then the task ends, because each one costs a model call.
- The same words are waited for in the same window, also when the user has another one in front by then.
- Another tab in a browser is another page. That the `gone` words are not on it says nothing about the one that is watched.
- `task.watching` is true meanwhile, and until the task touches the desktop again. A plain Esc, the mouse and talk in the
  room then do not belong to the task.
"""

from __future__ import annotations

import asyncio
import re
import time
from contextlib import suppress
from typing import TYPE_CHECKING

from ..models.base import ModelError
from ..platform.base import Platform, PlatformError
from .actions import Action
from .cancel import CancelToken
from .editing import address
from .elements import Snapshot, Window, clip, quote
from .everyday import in_browser
from .evidence import timeless
from .matching import normalise
from .task import Outcome, Task

if TYPE_CHECKING:
    from .executor import Executor

MAX_S, TOTAL_S = 30 * 60, 2 * 60 * 60
STEP_S = 0.5  # between two questions whether anything has changed, with the window in front
TOLD_S, UNTOLD_S = 5.0, 2.0  # a look without a sign of change, where the platform can give one and where it cannot
BEHIND_S = 3.0  # between two looks at a window that is not in front, or cannot be read
AGAIN_S = 1.0  # until the second look that confirms `gone`
UNSEEN_S = 5.0  # that long without a look at it, and the user is told
REST, MAX_REST_S = 10, 30.0
_COUNTS = re.compile(r" and \d+ more pages?\b|\d+")


async def wait(ex: Executor, task: Task, action: Action, snap: Snapshot) -> Outcome:
    known = None if task.touched else await _still_open(ex, task.watched.get(_words(action)))
    window = known or snap.window
    if known is None and (task.touched or window is None):  # a line before this one may have opened another
        window = await ex.worker.run(ex.platform.current_window)
    if window is None:
        return task.trouble(f"{action.short()} -> not done: there is no window to watch", "no_window")
    task.watched[_words(action)] = window
    watch = _Watch(ex, task, action, window, again=known is not None)
    ex.events.status("waiting", watch.caption())
    task.watching, before = True, task.watching
    try:
        with task.trace.span("wait"):
            return await watch.run()
    finally:
        task.watching = before or watch.waited


def _words(action: Action) -> str:
    return f"{normalise(action.until)}|{normalise(action.gone)}"


async def _still_open(ex: Executor, window: Window | None) -> Window | None:
    if window is None:
        return None
    with suppress(PlatformError):
        _, _, snap = await ex.worker.run(_see, ex.platform, window, True, 0.0)
        return None if snap is not None and snap.window is None else window
    return window


class _Watch:
    def __init__(self, ex: Executor, task: Task, action: Action, window: Window, *, again: bool) -> None:
        """`again`: it was watched before in this task, so it may well be behind another one, or on another tab."""
        self.ex, self.task, self.action, self.window, self.again = ex, task, action, window, again
        self.waited = False
        self.tabs = bool(action.gone) and in_browser(Snapshot(window))
        self.address: str | None = None  # of the page that is watched
        self.other_tab = False
        self.started = self.seen_at = self.looked_at = time.monotonic()
        self.front = True  # whether the window was in front at the last look
        self.took = 0.0  # seconds, for that look
        self.blind = False  # it could not be read at the last look
        self.told = False  # the user knows that it cannot be read now
        self.missing = False  # the `gone` words were not there at the last look

    def caption(self) -> str:
        what = [f"until \u201c{clip(self.action.until, 60)}\u201d shows"] if self.action.until else []
        what += [f"until \u201c{clip(self.action.gone, 60)}\u201d is gone"] if self.action.gone else []
        return f"Waiting {' or '.join(what)}"

    async def run(self) -> Outcome:
        snap = await self._look(first=True)
        if snap is None and self.again:
            snap = Snapshot(self.window)
        elif snap is None or (snap.window and not snap.elements and not self._over(snap, first=True)):
            return self._trouble("the words in this window cannot be read, so it cannot be watched. Tell the user", "unreadable")
        if why := self._over(snap, first=True):
            return self._end(why, snap)
        if self._attempt(snap) in self.task.tried:
            return self._trouble('not repeated: you waited for that already and nothing has changed. Tell the user in "done"', "repeated")
        last, self.waited, before = snap, True, self.task.waited
        while time.monotonic() - self.started < MAX_S:
            await _pause(self.task, self._rest())
            self.task.waited = before + time.monotonic() - self.started
            if self.task.waited >= TOTAL_S:
                raise ModelError(f"I waited for 2 hours in all and it has not happened, so I stopped. It was: {self.caption()}. "
                                 "Say \u201ccontinue\u201d to wait longer.")  # fmt: skip
            if self.task.redirected.is_set():
                self.task.waits += 1
                self.task.note(f"{self.action.short()} -> interrupted by the user after {self._lasted()}, in the window {quote(self.window.title, 60)}. "
                               "It had not happened yet. The same line goes on with that window")  # fmt: skip
                return Outcome.LOOK
            snap = await self._look()
            if snap is None:
                continue
            last = snap
            if why := self._over(snap):
                self.task.waits += 1
                self.task.troubles = 0
                return self._end(why, snap)
        self.task.tried.add(self._attempt(last))
        return self._end("it has not happened yet" + ", but the window cannot be read now" * self.blind, last)

    def _rest(self) -> float:
        pause = AGAIN_S if self.missing else STEP_S if self.front and not self.blind else BEHIND_S
        return max(pause, min(REST * self.took, MAX_REST_S) - (time.monotonic() - self.looked_at))

    async def _look(self, *, first: bool = False) -> Snapshot | None:
        """None when there is nothing new to see, or when it cannot be read now."""
        now = time.monotonic()
        try:
            front, news, snap = await self.ex.worker.run(
                _see, self.ex.platform, self.window, first or self.missing or self.blind or not self.front, now - self.looked_at
            )
        except PlatformError:  # an app that does not answer for a moment
            front, news, snap = self.front, True, None
        self.front = front
        if not news:
            self.seen_at = now
            return None
        self.looked_at = time.monotonic()
        self.took = self.looked_at - now
        self.other_tab = snap is not None and self._another_page(snap)
        if self.other_tab:
            snap = None
        self.blind = snap is None
        if snap is not None:
            self.seen_at = self.looked_at
        elif not self.told and not first and self.looked_at - self.seen_at >= UNSEEN_S:
            self.told = True
            why = ("while another page is open there" if self.other_tab else "while its app does not answer" if self.front
                   else "while it is minimised or behind other windows")  # fmt: skip
            self.ex.events.emit("say", text=f"I cannot read \u201c{clip(self.window.title, 60)}\u201d {why}. I go on as soon as I can.")
        return snap

    def _another_page(self, snap: Snapshot) -> bool:
        """A page may change its own title too, but then mostly in a number: "45% done", "(2) Inbox". Else its address tells."""
        if not self.tabs or snap.window is None or (self.action.until and _showing(self.action.until, snap, ready=True)):
            return False
        now, then = (normalise(_COUNTS.sub(" ", timeless(title))) for title in (snap.window.title, self.window.title))
        here = address(snap)
        if now == then:
            self.address = here or self.address
            return False
        return not (here and here == self.address)

    def _over(self, snap: Snapshot, *, first: bool = False) -> str:
        """Why the wait is over, or ""."""
        action = self.action
        if snap.window is None:
            return "the window has been closed"
        if action.until and (found := _showing(action.until, snap, ready=True)):
            return f"it shows. Data from the screen: {quote(found, 200)}"
        if not action.gone or not snap.elements:
            return ""
        before, self.missing = self.missing, not _showing(action.gone, snap)
        if first and self.missing:
            return f"{quote(action.gone, 80)} is not on the screen"
        if before and self.missing:
            return f"{quote(action.gone, 80)} has gone" + (". But the list is cut short, so check" if snap.truncated else "")
        return ""

    def _attempt(self, snap: Snapshot) -> tuple[str, int]:
        return f"wait|{_words(self.action)}", snap.signature()

    def _lasted(self) -> str:
        seconds = round(time.monotonic() - self.started)
        return f"{seconds} s" if seconds < 120 else f"{seconds // 60} min"

    def _trouble(self, why: str, word: str) -> Outcome:
        return self.task.trouble(f"{self.action.short()} -> {why}", word)

    def _end(self, why: str, snap: Snapshot) -> Outcome:
        line = f"{self.action.short()} -> after {self._lasted()}, in the window {quote(self.window.title, 60)}: {why}"
        if snap.window and not self.front:
            line += ". The user has another window in front now. Leave it there, unless the order needs this one"
        self.task.note(line)
        return Outcome.LOOK


async def _pause(task: Task, seconds: float) -> None:
    with suppress(TimeoutError):  # something new from the user ends it
        async with asyncio.timeout(seconds):
            await task.redirected.wait()


def _see(platform: Platform, window: Window, at_once: bool, since: float) -> tuple[bool, bool, Snapshot | None]:
    """Worker thread. Whether the window is in front, whether there was a reason to look, and what it shows: None when it
    cannot be read, and a Snapshot without a window when it has been closed."""
    current = platform.current_window()
    if current is None or current.id != window.id:
        return False, True, platform.snapshot_of(window)
    if not at_once:
        sign = platform.changed(0.0, CancelToken())
        if not sign and since < (UNTOLD_S if sign is None else TOLD_S):
            return True, False, None
    platform.watch()  # before the look, so that nothing after it is missed
    snap = platform.snapshot()
    if snap.window is None or snap.window.id != window.id:  # another one came to the front just now
        return False, True, platform.snapshot_of(window)
    return True, True, snap


def _showing(words: str, snap: Snapshot, *, ready: bool = False) -> str:
    """The text on the screen that has these words in it, or "". `ready`: not on a button that is greyed out, because a
    "Finish" is often there from the start."""
    texts = [snap.window.title] if snap.window else []
    for e in snap.elements:
        if not (ready and e.clickable and not e.enabled):
            texts += [e.name, "" if e.secret else e.value]
    return next((text for text in texts if _has(words, text)), "")


def _has(words: str, text: str) -> bool:
    return bool(text) and f" {normalise(words)} " in f" {normalise(text)} "
