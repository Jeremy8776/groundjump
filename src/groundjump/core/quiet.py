"""Waits for the user's hands before using the real keyboard or mouse.

Most steps go through accessibility and disturb nobody. The ones in HANDS do not: keys pressed while the user
is typing end up mixed with theirs. So these wait until the user has been still for STILL_S. A run in which
the user touches nothing is never delayed, because the order itself (Enter, the talk key, a yes) does not count.

Invariants: needs `Platform.last_input`, and does nothing on a backend that cannot tell. Runs on the worker
thread and before the target is read again, so whatever the user did meanwhile is seen.
"""

from __future__ import annotations

import time

from ..platform.base import Platform, PlatformError
from .cancel import CancelToken

HANDS = frozenset({"type", "key", "click_at", "drag", "paint"})
STILL_S = 0.4
PATIENCE_S = 5.0
GRACE_S = 0.2  # letting go of the key that gave the order


def wait(platform: Platform, since: float, cancel: CancelToken) -> None:
    """`since`: when the user last told us something. What they pressed for that does not count."""
    started = time.monotonic()
    while True:
        last = platform.last_input()
        now = time.monotonic()
        if last is None or last <= since + GRACE_S or now - last >= STILL_S:
            return
        if now - started > PATIENCE_S:
            raise PlatformError("the user is using the keyboard or mouse, so nothing was pressed")
        cancel.sleep(min(0.05, STILL_S))
