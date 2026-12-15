"""Starts and stops the test window, and reads what really happened in it."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

_NO_WINDOW = 0x08000000


class DemoWindow:
    def __init__(self, *, background: bool = False) -> None:
        """`background` shows it without taking the keyboard focus from the user."""
        self._folder = tempfile.TemporaryDirectory(prefix="slipstream-")
        self._file = Path(self._folder.name) / "state.json"
        script = Path(__file__).with_name("testwindow.ps1")
        command = ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(script)]
        command += ["-StateFile", str(self._file)]
        if background:
            command.append("-Background")
        self._process = subprocess.Popen(command, creationflags=_NO_WINDOW)
        try:
            self.hwnd = int(self.wait_for(lambda s: s.get("ready"), 20)["hwnd"])
        except BaseException:
            self.close()
            raise

    def state(self) -> dict[str, Any]:
        try:
            return json.loads(self._file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):  # not there yet, or being replaced right now
            return {}

    def wait_for(self, test, seconds: float = 3) -> dict[str, Any]:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if (state := self.state()) and test(state):
                return state
            time.sleep(0.02)
        raise TimeoutError(f"the test window did not get there: {self.state()}")

    def close(self) -> None:
        self._process.terminate()
        self._process.wait(5)
        self._folder.cleanup()

    def __enter__(self) -> DemoWindow:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
