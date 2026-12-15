"""Starts the overlay process and passes events to it. The engine works the same without it."""

from __future__ import annotations

import json
import logging
import queue
import subprocess
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

log = logging.getLogger("groundjump")
_SHOWN = {"status", "highlight", "label", "say", "heard", "clear", "keys", "voice", "ignored", "command_bar",
          "card", "hide", "text_size", "hearing", "pointer", "mark", "draw", "erase"}  # fmt: skip
LEAVE_OUT_SECONDS = 0.15  # the longest a picture waits for the overlay. It normally takes a few milliseconds


class OverlayClient:
    """`on_text` is called on a reader thread with orders typed into the command bar."""

    def __init__(self, on_text: Callable[[str], None]) -> None:
        self._on_text = on_text
        self._outbox: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=500)
        self._ready = threading.Event()
        self._left_out = threading.Condition()
        self._closing = False
        self._asked, self._answered = 0, 0  # numbers of the pictures to be left out of
        self.pids: set[int] = set()
        self._process = subprocess.Popen(
            [sys.executable, "-m", "groundjump.overlay"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
        )  # fmt: skip
        self.pids.add(self._process.pid)
        threading.Thread(target=self._write, name="overlay-write", daemon=True).start()
        threading.Thread(target=self._read, name="overlay-read", daemon=True).start()

    def wait_ready(self, seconds: float = 8) -> bool:
        return self._ready.wait(seconds) and self._process.poll() is None

    def __call__(self, event: dict[str, Any]) -> None:
        """An event sink. Drops events rather than ever making the engine wait."""
        if event["type"] in _SHOWN:
            self._order(event)

    @contextmanager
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
        try:
            self._outbox.put_nowait(event)
        except queue.Full:
            return False
        return True

    def close(self) -> None:
        self._closing = True
        try:
            self._outbox.put_nowait(None)
        except queue.Full:  # nobody reads it any more
            self._process.kill()
        try:
            self._process.wait(2)
        except subprocess.TimeoutExpired:
            self._process.kill()

    def _write(self) -> None:
        assert self._process.stdin
        try:
            while (event := self._outbox.get()) is not None:
                self._process.stdin.write(json.dumps(event) + "\n")
                self._process.stdin.flush()
            self._process.stdin.close()
        except (OSError, ValueError):
            log.warning("the overlay closed")

    def _read(self) -> None:
        assert self._process.stdout
        for line in self._process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if message.get("type") == "ready":
                self.pids.add(message["pid"])
                self._ready.set()
            elif message.get("type") == "left_out":
                with self._left_out:
                    self._answered = message["number"]
                    self._left_out.notify_all()
            elif message.get("type") == "text":
                self._on_text(message["text"])
        if self._ready.is_set() and not self._closing:
            print("  note: the overlay stopped, so status is only shown here. Start Groundjump again to get it back")
        self._ready.set()  # the process ended: do not keep anyone waiting
