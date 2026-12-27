"""The system's own sound, for a question that waits. Without one, nothing happens: it is only an extra."""

from __future__ import annotations

import contextlib
import shutil
import subprocess
import sys
import threading
from typing import Any

_COMMANDS = {"darwin": ["osascript", "-e", "beep"], "linux": ["canberra-gtk-play", "-i", "dialog-question"]}


def on_question(event: dict[str, Any]) -> None:
    """An event sink. Never keeps the engine waiting."""
    if event["type"] in {"confirm", "question"}:
        threading.Thread(target=play, name="sound", daemon=True).start()


def play() -> None:
    with contextlib.suppress(Exception):  # no sound card, no sounds chosen: all the same
        if sys.platform == "win32":
            import winsound

            winsound.MessageBeep(winsound.MB_ICONASTERISK)  # MB_ICONQUESTION has no sound unless the user chose one
        elif (command := _COMMANDS.get(sys.platform)) and shutil.which(command[0]):
            subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
