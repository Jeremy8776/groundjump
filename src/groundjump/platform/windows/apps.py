"""Installed apps, from the Start menu list. Only apps Windows lists can be started: there is
no path from a model to an arbitrary command line."""

from __future__ import annotations

import json
import logging
import subprocess
import threading

from ...core.matching import normalise, score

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
        """Exact names only, and never waits: used by the fast path."""
        return normalise(name) in self._apps

    def find(self, name: str) -> tuple[str, str] | None:
        self._loaded.wait(10)
        wanted = normalise(name)
        if exact := self._apps.get(wanted):
            return exact
        ranked = sorted(((score(wanted, known), known) for known in self._apps), reverse=True)
        return self._apps[ranked[0][1]] if ranked and ranked[0][0] >= 0.8 else None

    @staticmethod
    def launch(app_id: str) -> None:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], creationflags=_NO_WINDOW)
