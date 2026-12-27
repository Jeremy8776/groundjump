"""Notice changes in the target app the moment it announces them, without polling.

A thread of its own holds out-of-context WinEvent hooks and pumps their messages. Out of context
means Windows posts each event to this thread's queue: nothing runs inside the app, and an app
that hangs only goes quiet, it cannot hold this thread up. Apps built on UI Automation only
announce changes to UI Automation listeners, so the same thread also keeps one of those on the
target window (see uia_events).

Measured on the test window: a press to `changed()` returning took 0.7 to 2.5 ms, a toggle in a
WPF window about 1 ms once UI Automation listened. Idle, the watcher used no measurable processor time.

Invariants:
- Only events from the followed process count, plus a new window in front that is not ours. A child window
  of the followed one may belong to another process (Settings, web views): of that, only what is in this window. Events
  from Groundjump's own processes (the overlay among them) never count, nor do caret and pointer moves.
- `mark()` is cheap. WinEvents that Windows stamped before the mark, still on their way, do not count.
- Every hook is made and removed on the hook thread itself, and `close()` waits for that.
"""

from __future__ import annotations

import ctypes
import threading
import time
from collections.abc import Callable
from ctypes import wintypes as w

from ...core.cancel import CancelToken
from .win32 import drawn_by, root, shows_web

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_HOOK_PROC = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
_user32.SetWinEventHook.restype = w.HANDLE
_user32.SetWinEventHook.argtypes = [w.DWORD, w.DWORD, w.HMODULE, _HOOK_PROC, w.DWORD, w.DWORD, w.DWORD]
_user32.UnhookWinEvent.argtypes = [w.HANDLE]
_user32.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
_user32.PeekMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]
_user32.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]
_user32.PostThreadMessageW.argtypes = [w.DWORD, w.UINT, w.WPARAM, w.LPARAM]
_user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
_kernel32.GetTickCount.restype = w.DWORD

_OUT_OF_CONTEXT, _SKIP_OWN_PROCESS = 0x0, 0x2
_WM_QUIT, _WM_FOLLOW, _WM_FLUSH = 0x0012, 0x8001, 0x8002  # WM_APP + 1 and + 2
_FIRST_SYSTEM, _LAST_SYSTEM, _FIRST_OBJECT, _LAST_OBJECT = 0x0003, 0x0017, 0x8000, 0x8017
_FOREGROUND, _MENU_START, _MENU_END, _DIALOG_START = 0x0003, 0x0006, 0x0007, 0x0010
_SHOW, _HIDE, _REORDER, _FOCUS = 0x8002, 0x8003, 0x8004, 0x8005
_SELECTION, _SELECTION_ADD, _SELECTION_REMOVE, _SELECTION_WITHIN = 0x8006, 0x8007, 0x8008, 0x8009
_STATE, _NAME, _VALUE = 0x800A, 0x800C, 0x800E
COUNTED = {
    _FOREGROUND, _MENU_START, _MENU_END, _DIALOG_START, _SHOW, _HIDE, _REORDER, _FOCUS, _SELECTION,
    _SELECTION_ADD, _SELECTION_REMOVE, _SELECTION_WITHIN, _STATE, _NAME, _VALUE,
}  # fmt: skip
_CARET, _CURSOR = -8, -9
_FRONTS = 8  # how many windows that were in front it remembers


def _pid_of(hwnd: int) -> int:
    pid = w.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


class ChangeWatch:
    """`ours(pid)` says which processes belong to Groundjump, and `our_window(hwnd)` which windows, because the terminal
    that it was started from can have others. Both are called on the hook thread."""

    def __init__(self, ours: Callable[[int], bool], our_window: Callable[[int], bool] = lambda hwnd: False, uia: bool = True) -> None:
        self._ours, self._our_window = ours, our_window
        self._uia = uia
        self._seen = threading.Condition()
        self.count = 0  # events that counted, ever. Grows only
        self._since = 0  # tick count of the mark
        self._pid = 0
        self._hwnd = 0
        self._drawn_by: frozenset[int] = frozenset()  # the processes that draw it, its own among them
        self._hooked: set[int] = set()
        self.fronts: tuple[int, ...] = ()  # windows that were in front, not ours, the last one first. Any kind: a new one has no title yet
        self._pinned = False
        self._hooks: list[int] = []
        self._followed = threading.Event()
        self._flushed = threading.Event()
        self.epoch = 0  # grows each time the hooked process changes: events from before may be missing
        self.on_event: Callable[[int, int, int], None] | None = None  # (event, hwnd, object), on the hook thread
        self._proc = _HOOK_PROC(self._on_event)  # kept, so it is not collected while Windows calls it
        self._thread_id = 0
        ready = threading.Event()
        self._thread = threading.Thread(target=self._pump, args=(ready,), name="change-watch", daemon=True)
        self._thread.start()
        if not ready.wait(2) or not self._thread_id:
            raise OSError("the change watcher did not start")

    # ------------------------------------------------------------ worker side

    def follow(self, hwnd: int, pinned: bool) -> None:
        """Listen to this window and its process. Waits briefly for the hooks, so that nothing is missed."""
        self._pinned = pinned
        if not hwnd:
            return
        drawn = drawn_by(hwnd)  # asked each time, because a web view may come later
        if hwnd == self._hwnd and drawn <= self._drawn_by:
            return
        self._drawn_by = drawn | self._drawn_by if hwnd == self._hwnd else drawn
        self._hwnd = hwnd
        self._followed.clear()
        _user32.PostThreadMessageW(self._thread_id, _WM_FOLLOW, hwnd, 0)
        self._followed.wait(0.2)

    def flush(self, seconds: float = 0.05) -> bool:
        """Wait until the hook thread has handled every event Windows queued for it so far."""
        if not self._thread.is_alive():
            return False
        self._flushed.clear()
        _user32.PostThreadMessageW(self._thread_id, _WM_FLUSH, 0, 0)
        return self._flushed.wait(seconds)

    def mark(self) -> int:
        """Forget what came before. Returns the count to wait beyond."""
        with self._seen:
            self._since = _kernel32.GetTickCount()
            return self.count

    def wait(
        self, beyond: int, seconds: float, cancel: CancelToken | None = None, until: Callable[[], bool] | None = None
    ) -> bool:
        """True as soon as an event counted after `beyond`, or `until()` is true. Raises Cancelled when
        stopped. The wait is on a condition, in slices, so that a stop is seen within about 10 ms."""
        deadline = time.monotonic() + seconds
        with self._seen:
            while self.count <= beyond:
                if cancel is not None:
                    cancel.check()
                if until is not None and until():
                    return True
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._seen.wait(min(left, 0.01))
            return True

    def wake(self) -> None:
        """Make a `wait` look at its `until` now."""
        with self._seen:
            self._seen.notify_all()

    def delivery(self) -> Delivery:
        return Delivery(self, self.count)

    def close(self) -> None:
        if self._thread.is_alive():
            _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            self._thread.join(2)

    # ------------------------------------------------------------ hook thread

    def _pump(self, ready: threading.Event) -> None:
        msg = w.MSG()
        _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # gives this thread its message queue
        self._thread_id = _kernel32.GetCurrentThreadId()
        # the window in front, of any process, because a press may open another app. Hooks report to the
        # thread that made them, so all of them are made here.
        flags = _OUT_OF_CONTEXT | _SKIP_OWN_PROCESS
        front = _user32.SetWinEventHook(_FOREGROUND, _FOREGROUND, None, self._proc, 0, 0, flags)
        listener = None
        if self._uia:
            import comtypes

            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            from .uia_events import UiaListener

            listener = UiaListener(self._tick)
        ready.set()
        try:
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if not msg.hWnd and msg.message == _WM_FLUSH:
                    self._flushed.set()
                    continue
                if not msg.hWnd and msg.message == _WM_FOLLOW:
                    hwnd = int(msg.wParam)
                    drawn = self._drawn_by
                    self._hook(_pid_of(hwnd), drawn)
                    self._followed.set()
                    if listener:  # may take a while for an app that does not answer
                        listener.listen(hwnd, hosts=len(drawn) > 1 and not shows_web(hwnd))
                    continue
                _user32.DispatchMessageW(ctypes.byref(msg))  # this is where Windows calls _on_event
        finally:
            self._unhook()
            if front:
                _user32.UnhookWinEvent(front)
            if listener:
                listener.close()
                del listener
                import comtypes

                comtypes.CoUninitialize()

    def _hook(self, pid: int, drawn_by: frozenset[int]) -> None:
        if pid != self._pid:
            self._unhook()
            self._pid = pid
        new = {pid, *drawn_by} - self._hooked
        flags = _OUT_OF_CONTEXT | _SKIP_OWN_PROCESS
        for process in new:
            for low, high in ((_FIRST_SYSTEM, _LAST_SYSTEM), (_FIRST_OBJECT, _LAST_OBJECT)):
                if hook := _user32.SetWinEventHook(low, high, None, self._proc, process, 0, flags):
                    self._hooks.append(hook)
        self._hooked |= new
        self.epoch += bool(new)

    def _unhook(self) -> None:
        while self._hooks:
            _user32.UnhookWinEvent(self._hooks.pop())
        self._hooked.clear()

    def _in_target(self, hwnd: int, pid: int) -> bool:
        """`pid` is the process of `hwnd`. Another process than the target's only counts inside the target window."""
        if not pid:
            return False  # it has gone already, and before the first `follow` there is no target either
        return pid == self._pid or (pid in self._drawn_by and root(hwnd) == self._hwnd)

    def _on_event(self, _hook: int, event: int, hwnd: int, obj: int, _child: int, _thread: int, stamp: int) -> None:
        if obj in (_CARET, _CURSOR):
            return
        pid = _pid_of(hwnd) if hwnd else self._pid
        if event == _FOREGROUND and hwnd and not self._our_window(hwnd):
            self.fronts = (hwnd, *(h for h in self.fronts if h != hwnd))[:_FRONTS]
        inside = self._in_target(hwnd, pid) if hwnd else event != _FOREGROUND
        if self.on_event is not None and (event == _FOREGROUND or (hwnd and inside)):
            self.on_event(event, hwnd or 0, obj)
        if event not in COUNTED:
            return
        if ((stamp - self._since) & 0xFFFFFFFF) > 0x7FFFFFFF:
            return  # stamped before the mark, and only now arriving
        if not inside and (event != _FOREGROUND or self._pinned or not pid or self._ours(pid)):
            return
        self._tick()

    def _tick(self) -> None:
        with self._seen:
            self.count += 1
            self._seen.notify_all()


class Delivery:
    """Proof that an app took a press: a change in it from now on."""

    def __init__(self, watch: ChangeWatch, before: int) -> None:
        self._watch, self._before = watch, before

    def wait(self, seconds: float, done: Callable[[], bool]) -> bool:
        """Until the app changes or `done()`. Call `wake()` when `done()` becomes true."""
        return self._watch.wait(self._before, seconds, until=done)

    def wake(self) -> None:
        self._watch.wake()
