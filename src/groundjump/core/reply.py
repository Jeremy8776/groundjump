"""Reads one model reply while it is being written, and says how that is going.

A line only runs once it is complete, so a long one looks like a freeze: nothing is done until it
ends. That is why a reply has a limit in length and in silence, and why `waiting` puts into words
what is being waited for.
"""

from __future__ import annotations

import asyncio
import contextlib
import time

from ..models.base import Model, ModelError, ReplyCut, Request
from .actions import ActionStream
from .latency import Trace

END = object()
CHARS_PER_TOKEN = 5  # generous, so that only a reply far over its limit is cut
FIRST_LOAD, RELOAD = "This happens once", "It was not used for a while"
PATIENT_SECONDS = 3.0  # a shorter wait needs no explanation


class Cut:
    """The reply went over its limit. `drawing`: in the middle of a path."""

    def __init__(self, drawing: bool) -> None:
        self.drawing = drawing

    @property
    def advice(self) -> str:
        how = "Draw with fewer points, in several short lines" if self.drawing else "Write fewer and shorter lines"
        return f"your reply was far too long and was cut off. {how}"


class Reply:
    """`items` receives actions, ActionErrors, and at the end END, a Cut or the exception that ended it.
    `loading`: FIRST_LOAD or RELOAD when the model has to be loaded before it can answer, else ""."""

    def __init__(self, model: Model, request: Request, trace: Trace, first_s: float, next_s: float, loading: str = "") -> None:
        self.items: asyncio.Queue[object] = asyncio.Queue()
        self._model, self._request, self._trace = model, request, trace
        self._first_s, self._next_s, self._loading = first_s, next_s, loading
        self._parser = ActionStream()
        self._idle_since = time.monotonic()  # when the last line was complete
        self.started_writing = False
        self.wrote_at = 0.0  # when the last piece came, because its lines may take long to carry out

    def waiting(self) -> str:
        """What the user is waiting for, or "" when it has only just begun."""
        seconds = int(time.monotonic() - self._idle_since)
        if seconds < PATIENT_SECONDS:
            return ""
        if not self.started_writing and self._loading:
            return f"Loading {self._model.name}, {seconds} s. {self._loading}"
        if not self.started_writing:
            return f"Waiting for {self._model.name}, {seconds} s"
        return f"{'Planning the next line to draw' if self._parser.drawing else 'Writing the next step'}, {seconds} s"

    def ran(self) -> None:
        """A line has been carried out, so the waiting starts again."""
        self._idle_since = time.monotonic()

    async def read(self) -> None:
        trace, parser, started = self._trace, self._parser, self._trace.now_ms()
        first_action = False
        left = self._request.max_tokens * CHARS_PER_TOKEN  # not every provider keeps to max_tokens
        try:
            async with contextlib.aclosing(self._model.stream(self._request)) as chunks:
                while left > 0:
                    try:
                        async with asyncio.timeout(self._next_s if self.started_writing else self._first_s):
                            chunk = await anext(chunks, None)
                    except TimeoutError as exc:
                        raise ModelError("The model stopped answering, so I stopped. Please try again.") from exc
                    if chunk is None:
                        break
                    left -= len(chunk)
                    self.wrote_at = time.monotonic()
                    if not self.started_writing:
                        self.started_writing = True
                        trace.add("model_first_token", trace.now_ms() - started)
                    for item in parser.feed(chunk):
                        if not first_action:
                            first_action = True
                            trace.add("model_first_action", trace.now_ms() - started)
                        self.items.put_nowait(item)
            self.items.put_nowait(END if left > 0 else Cut(parser.drawing))
        except ReplyCut:
            self.items.put_nowait(Cut(parser.drawing))
        except Exception as exc:  # noqa: BLE001  (handed to the consumer, which raises it)
            self.items.put_nowait(exc)
        finally:
            trace.add("model_reply", trace.now_ms() - started)
