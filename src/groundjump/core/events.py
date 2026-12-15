"""Events from the engine to whatever shows them (overlay, terminal, tests)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from .elements import Rect

log = logging.getLogger("groundjump")
Sink = Callable[[dict[str, Any]], None]


class Events:
    """Fan-out. A sink that fails is logged and skipped: showing things must not stop work."""

    def __init__(self, *sinks: Sink) -> None:
        self.sinks = list(sinks)

    def emit(self, kind: str, **data: Any) -> None:
        event = {"type": kind, **data}
        for sink in self.sinks:
            try:
                sink(event)
            except Exception:  # noqa: BLE001
                log.exception("event sink failed")

    def status(self, state: str, text: str = "", *, yours: bool = False) -> None:
        """state: idle, listening, thinking, acting, confirm, asking, stopped, error.
        `yours`: the text is what the user said, not something Groundjump has to say."""
        self.emit("status", state=state, text=text, **({"yours": True} if yours else {}))

    def highlight(self, rect: Rect | None, text: str) -> None:
        if rect is not None:
            self.emit("highlight", rect=[rect.x, rect.y, rect.w, rect.h], text=text)

    def pointer(self, at: tuple[int, int] | None, act: str = "") -> None:
        """Send the drawn pointer to a place. act: "" to go there, or left, right, double for a click."""
        if at is not None:
            self.emit("pointer", at=list(at), act=act)
