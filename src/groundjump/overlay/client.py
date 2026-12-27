"""Starts the overlay process and passes events to it. The engine works the same without it.

When the process ends by itself, it is started again, once. The new one is told what it has to know: the keys, the
microphone, the text size and what is going on now, so that a question which is still open shows again. When that one
ends too, or does not start, `on_change` says that there is no overlay any more.
"""

from __future__ import annotations

import contextlib
import json
import logging
import queue
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from typing import Any

from . import problems

log = logging.getLogger("groundjump")
_SHOWN = {"status", "highlight", "label", "say", "heard", "clear", "keys", "voice", "ignored", "command_bar",
          "card", "hide", "text_size", "hearing", "pointer", "mark", "draw", "erase"}  # fmt: skip
_KEPT = {"keys", "voice", "text_size", "status"}  # the last one of each is what a new process has to know
_OVER = {"idle", "stopped", "error"}  # what was said with these has been read already
START_SECONDS = 8.0
LEAVE_OUT_SECONDS = 0.15  # the longest a picture waits for the overlay. It normally takes a few milliseconds


class OverlayClient:
    """`on_text` is called on a reader thread with orders typed into the command bar. `on_change` is called on one too:
    True when another process has taken over, so that `pids` has changed, and False when the overlay is gone for good.
    `on_bar` as well: whether the command box is open, told again while its text changes. It also closes when its process ends."""

    def __init__(
        self,
        on_text: Callable[[str], None],
        on_change: Callable[[bool], None] = lambda there: None,
        on_bar: Callable[[bool], None] = lambda there: None,
    ) -> None:
        self._on_text, self._on_change, self._on_bar = on_text, on_change, on_bar
        self._ready = threading.Event()
        self._left_out = threading.Condition()
        self._launching = threading.Lock()  # so that nothing is started after close()
        self._telling = threading.Lock()  # so that a new process hears of everything, and in the right order
        self._closing = self._gone = self._restarted = self._up = False
        self._asked, self._answered = 0, 0  # numbers of the pictures to be left out of
        self._state: dict[str, dict[str, Any]] = {}
        self.pids: set[int] = set()
        self._launch()

    def _launch(self) -> None:
        self._ready.clear()
        self._up = False
        with self._telling:
            self._outbox: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=500)
            for event in self._state.values():
                self._order({**event, "text": ""} if event.get("state") in _OVER else event)
        # A file and not a pipe, which would stop the process when nobody reads it. Gone when it is closed.
        self._errors = tempfile.TemporaryFile()
        self._process = subprocess.Popen(
            [sys.executable, "-m", "groundjump.overlay"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._errors, text=True, encoding="utf-8",
        )  # fmt: skip
        self.pids.add(self._process.pid)
        threading.Thread(target=self._write, name="overlay-write", daemon=True).start()
        threading.Thread(target=self._read, name="overlay-read", daemon=True).start()

    def wait_ready(self, seconds: float = START_SECONDS) -> bool:
        return self._ready.wait(seconds) and self._up and self._process.poll() is None

    def __call__(self, event: dict[str, Any]) -> None:
        """An event sink. Drops events rather than ever making the engine wait."""
        if event["type"] not in _SHOWN:
            return
        with self._telling:
            if event["type"] in _KEPT:
                self._state[event["type"]] = event
            self._order(event)

    @contextlib.contextmanager
    def left_out(self) -> Iterator[None]:
        """While this lasts, captures do not show the overlay. The user still sees it.

        For the engine's own pictures. Without an answer in time the picture is taken anyway: a drawing
        on it is better than a task that waits."""
        with self._left_out:
            self._asked += 1
            number = self._asked
        asked = self._order({"type": "leave_out", "on": True, "number": number})
        try:
            if asked and self._process.poll() is None:
                with self._left_out:
                    if not self._left_out.wait_for(lambda: self._answered >= number, LEAVE_OUT_SECONDS):
                        log.warning("the overlay was slow, so it may show in a picture for the model")
            yield
        finally:
            if asked:
                self._order({"type": "leave_out", "on": False, "number": number})

    def _order(self, event: dict[str, Any]) -> bool:
        if self._gone:
            return False
        try:
            self._outbox.put_nowait(event)
        except queue.Full:
            return False
        return True

    def why(self) -> str:
        """Why the process ended or did not start. Also kept in a file for `groundjump doctor`."""
        try:
            self._errors.seek(0)
            printed = self._errors.read().decode("utf-8", "replace")
        except (OSError, ValueError):
            printed = ""
        reason = problems.ended(self._process.poll(), printed)
        problems.write(f"the overlay stopped: {reason}")
        return reason

    def close(self) -> None:
        with self._launching:
            self._closing = self._gone = True
        self._end()

    def _end(self) -> None:
        try:
            self._outbox.put_nowait(None)
        except queue.Full:  # nobody reads it any more
            self._process.kill()
        try:
            self._process.wait(2)
        except subprocess.TimeoutExpired:
            self._process.kill()
        self._errors.close()

    def _write(self) -> None:
        process, outbox = self._process, self._outbox
        assert process.stdin
        try:
            while (event := outbox.get()) is not None:
                process.stdin.write(json.dumps(event) + "\n")
                process.stdin.flush()
            process.stdin.close()
        except (OSError, ValueError):
            log.info("the overlay closed")  # _read says it

    def _read(self) -> None:
        assert self._process.stdout
        came_up = bar = False
        for line in self._process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("type") == "ready":
                self.pids.add(message["pid"])
                came_up = self._up = True
                self._ready.set()
            elif message.get("type") == "left_out":
                with self._left_out:
                    self._answered = message["number"]
                    self._left_out.notify_all()
            elif message.get("type") == "text":
                self._on_text(message["text"])
            elif message.get("type") == "bar":
                bar = message["open"]
                self._on_bar(bar)
        if bar:
            self._on_bar(False)
        self._ready.set()  # the process ended: do not keep anyone waiting
        if came_up:  # one that never did is up to whoever waits for it
            self._ended()

    def _ended(self) -> None:
        """Reader thread. The process has stopped, and perhaps by itself."""
        if self._closing:
            return
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._process.wait(2)  # its output ends a moment before it does
        why = self.why()
        if not self._restarted and self._again():
            print(f"  note: the bubble stopped ({why}), so I started it again")
            self._on_change(True)
        elif not self._closing:
            print(f"  note: the bubble stopped ({why}). Status and questions are only shown here now. Start Groundjump again to get it back")
            self._gone = True
            self._on_change(False)

    def _again(self) -> bool:
        with self._launching:
            if self._closing:
                return False
            self._restarted = True
            with contextlib.suppress(queue.Full):
                self._outbox.put_nowait(None)  # lets the old writer end
            self._errors.close()
            try:
                self._launch()
            except OSError:
                return False
        if self.wait_ready():
            return True
        if not self._closing:
            self.why()
            self._end()
        return False
