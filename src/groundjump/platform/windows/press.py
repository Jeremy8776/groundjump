"""Pressing through UI Automation without hanging, and telling a refusal from a press that landed.

Invariants:
- A press runs on a thread of its own and is never waited for longer than PRESS_WAIT.
- Only a clear refusal raises. Anything unclear counts as delivered, so nothing presses twice.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any, Protocol

import comtypes

from ..base import PlatformError

PRESS_WAIT = 0.25  # seconds; a press that opens a dialog may not return until it is closed


class Delivered(Protocol):
    """Waits for proof that the app took a press. See watch.Delivery."""

    def wait(self, seconds: float, done: Callable[[], bool]) -> bool: ...

    def wake(self) -> None: ...


def press_without_hanging(call: Callable[[], None], delivered: Delivered | None = None) -> None:
    """Run the press on a thread of its own. Some apps only return from it when the dialog it
    opened is closed, and by then the press has long been delivered. So wait until it returns, or
    until the app shows a change (proof that it took the press), or at most PRESS_WAIT.

    Only a clear refusal raises. A press that timed out or failed in an unclear way may still
    have landed, so it counts as delivered: a second press could do the thing twice."""
    errors: list[Exception] = []
    finished = threading.Event()

    def run() -> None:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        try:
            call()
        except Exception as exc:  # noqa: BLE001  (reported below when it was quick enough)
            errors.append(exc)
        finally:
            finished.set()
            if delivered is not None:
                delivered.wake()
            comtypes.CoUninitialize()

    thread = threading.Thread(target=run, name="press", daemon=True)
    thread.start()
    if delivered is None:
        finished.wait(PRESS_WAIT)
    else:
        delivered.wait(PRESS_WAIT, finished.is_set)
    if errors and finished.is_set() and _refused(errors[0]):
        raise PlatformError("the app refused that press") from errors[0]


_REFUSALS = {
    -2147220992,  # UIA_E_ELEMENTNOTENABLED
    -2147220991,  # UIA_E_ELEMENTNOTAVAILABLE
    -2147220990,  # UIA_E_NOCLICKABLEPOINT
    -2147220989,  # UIA_E_PROXYASSEMBLYNOTLOADED
    -2146233079,  # UIA_E_INVALIDOPERATION
    -2147467263,  # E_NOTIMPL
    -2147024809,  # E_INVALIDARG
}  # fmt: skip


def _refused(error: Exception) -> bool:
    """True only when the app clearly did not take the press. Timeouts and lost connections are unclear."""
    return isinstance(error, comtypes.COMError) and error.hresult in _REFUSALS


def flip(pattern: Any) -> None:
    if pattern.CurrentExpandCollapseState == 0:
        pattern.Expand()
    else:
        pattern.Collapse()
