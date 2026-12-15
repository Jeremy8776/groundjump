"""Starts the overlay process and passes events to it. The engine works the same without it."""

from __future__ import annotations

import json
import logging
import queue
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger("slipstream")
_SHOWN = {"status", "highlight", "label", "say", "heard", "clear", "keys", "voice", "ignored", "command_bar",
          "card", "hide", "pointer"}  # fmt: skip


class OverlayClient:
    """`on_text` is called on a reader thread with orders typed into the command bar."""

    def __init__(self, on_text: Callable[[str], None]) -> None:
        self._on_text = on_text
        self._outbox: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=500)
        self._ready = threading.Event()
        self.pids: set[int] = set()
        self._process = subprocess.Popen(
            [sys.executable, "-m", "slipstream.overlay"],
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
            try:
                self._outbox.put_nowait(event)
            except queue.Full:
                pass

    def close(self) -> None:
        self._outbox.put(None)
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
            elif message.get("type") == "text":
                self._on_text(message["text"])
        self._ready.set()  # the process ended: do not keep anyone waiting
