"""Installed apps, from the Start menu list. Only apps Windows lists can be started: there is
no path from a model to an arbitrary command line."""

from __future__ import annotations

import json
import logging
import subprocess
import threading

from ...core.appnames import closest, named
from ...core.matching import normalise

log = logging.getLogger("groundjump")
_NO_WINDOW = 0x08000000


class StartMenu:
    """Loads in the background, because asking Windows takes about a second."""

    def __init__(self) -> None:
        self._apps: dict[str, tuple[str, str]] = {}  # normalised name -> (name, app id)
        self._loaded = threading.Event()

    def load(self) -> None:
        threading.Thread(target=self._load, name="start-menu", daemon=True).start()

    def _load(self) -> None:
        command = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"
        try:
            done = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True, timeout=20, creationflags=_NO_WINDOW, check=True,
            )  # fmt: skip
            entries = json.loads(done.stdout.decode("utf-8"))
            for entry in entries if isinstance(entries, list) else [entries]:
                self._apps.setdefault(normalise(entry["Name"]), (entry["Name"], entry["AppID"]))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            log.warning("could not read the list of installed apps")
        finally:
            self._loaded.set()

    def knows(self, name: str) -> bool:
        """Full and short names only, and never waits: used by the fast path."""
        return bool(named(normalise(name), self._apps))

    def find(self, name: str) -> tuple[str, str] | None:
        self._loaded.wait(10)
        return self._apps.get(closest(normalise(name), self._apps))

    @staticmethod
    def launch(app_id: str) -> None:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], creationflags=_NO_WINDOW)
