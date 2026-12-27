"""A one-minute check of the macOS backend on a real Mac: `uv run python -m groundjump.platform.macos_check`.

It opens a small window of its own (Tk, from the standard library) and only ever touches that window. It
checks the things the fake in tests/mac_fake.py cannot: that macOS answers as its documentation says.
Each line says PASS, FAIL or NOTE. NOTE is something worth knowing that is not a defect, such as Tk
not reporting a value change. The exit code is the number of failures.
Needs the Accessibility and Screen Recording permissions for the terminal it runs in.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

TITLE = "Groundjump Mac check"
WINDOW = """
import json, sys, tkinter as tk
state, root = {"clicks": 0, "text": ""}, tk.Tk()
root.title(sys.argv[2]); root.geometry("420x220+200+200")
def save(*_):
    state["text"] = entry.get(); open(sys.argv[1], "w").write(json.dumps({**state, "button": [
        button.winfo_rootx(), button.winfo_rooty(), button.winfo_width(), button.winfo_height()], "entry": [
        entry.winfo_rootx(), entry.winfo_rooty(), entry.winfo_width(), entry.winfo_height()]}))
def press():
    state["clicks"] += 1; save()
button = tk.Button(root, text="Press me", command=press); button.pack(pady=20)
entry = tk.Entry(root, width=30); entry.pack(); entry.bind("<KeyRelease>", save)
root.after(300, save); root.lift(); root.attributes("-topmost", True); root.focus_force(); root.mainloop()
"""


class Check:
    def __init__(self) -> None:
        self.failures = 0

    def report(self, ok: bool | None, what: str, detail: Any = "") -> None:
        word = "NOTE" if ok is None else "PASS" if ok else "FAIL"
        self.failures += ok is False
        print(f"{word}  {what}{f': {detail}' if detail != '' else ''}", flush=True)

    def step(self, what: str, action: Callable[[], Any]) -> Any:
        try:
            return action()
        except Exception as exc:  # noqa: BLE001  a check reports every failure and goes on
            self.report(False, what, f"{type(exc).__name__}: {exc}")
            return None


def _wait(test: Callable[[], Any], seconds: float = 3) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if found := test():
            return found
        time.sleep(0.05)
    return None


def run() -> int:
    from ..core.cancel import CancelToken
    from .base import KeyBindings, KeyHandlers
    from .macos import MacPlatform

    check, token = Check(), CancelToken()
    platform = MacPlatform()
    platform.use_terminal_as_host()
    platform.start()
    missing = platform.missing_permissions()
    check.report(not missing, "the permissions", "; ".join(missing))
    keys = platform.hotkeys()
    problems = check.step("listen for the stop key", lambda: keys.start(KeyBindings(), KeyHandlers(stop=lambda: None)))
    check.report(problems == [], "the stop key is listened for")
    keys.close()
    folder = tempfile.TemporaryDirectory(prefix="groundjump-mac-")
    state_file = Path(folder.name) / "state.json"
    child = subprocess.Popen([sys.executable, "-c", WINDOW, str(state_file), TITLE])

    def state() -> dict[str, Any]:
        try:
            return json.loads(state_file.read_text())
        except (OSError, ValueError):
            return {}

    try:
        check.report(bool(_wait(state, 10)), "the check window opened")
        screens = check.step("screens", platform.screens) or []
        main = next((s for s in screens if s.main), None)
        check.report(bool(main and (main.rect.x, main.rect.y) == (0, 0)), "the main screen is at 0, 0", screens)
        check.report(bool(main and main.work.y > 0), "the work area leaves out the menu bar", main and main.work)
        mine = [w for w in (check.step("list windows", lambda: platform.snapshot().windows) or []) if w.pid == child.pid]
        check.report(bool(mine) and mine[0].id > 0, "the window has a window server id", mine)
        if mine:
            check.step("focus the check window", lambda: platform.focus_window(mine[0]))
        started = time.perf_counter()
        snap = check.step("snapshot", platform.snapshot)
        took = round((time.perf_counter() - started) * 1000)
        check.report(bool(snap and snap.window and snap.window.pid == child.pid), "the check window is the target")
        check.report(None, "snapshot", f"{took} ms, {len(snap.elements) if snap else 0} elements")
        where = state().get("button")
        if where and snap and snap.window:
            x, y = where[0] + where[2] // 2, where[1] + where[3] // 2  # Tk gives points from the top left, as AX does
            seen = check.step("element_at", lambda: platform.element_at(x, y))
            check.report(None, "element_at on the button", seen and seen.describe())
            check.step("click_at", lambda: platform.click_at(x, y, "left", token))
            check.report(bool(_wait(lambda: state().get("clicks") == 1)), "a click by position pressed the button")
            pointer = platform.pointer()
            check.report(bool(pointer and pointer[:2] == (x, y)), "the pointer is where it clicked", pointer)
        entry = state().get("entry")
        if entry:
            check.step("click the field", lambda: platform.click_at(entry[0] + 20, entry[1] + entry[3] // 2, "left", token))
            platform.watch()
            check.step("type", lambda: platform.type_text("héllo 1-2", token))
            check.report(bool(_wait(lambda: state().get("text") == "héllo 1-2")), "typed text arrived", state().get("text"))
            noticed = check.step("changed", lambda: platform.changed(1.0, token))
            check.report(True if noticed else None, "the AX observer noticed the typing", noticed)
            check.step("press", lambda: platform.press("cmd+a", 1, token))
            check.step("press", lambda: platform.press("backspace", 1, token))
            check.report(bool(_wait(lambda: state().get("text") == "")), "cmd+a and backspace cleared the field")
        if snap and snap.window and main:
            check.step("arrange", lambda: platform.arrange_window(snap.window, "left", main))
            moved = platform.current_window()
            wanted = (main.work.x, main.work.y)
            check.report(bool(moved and moved.rect and (moved.rect.x, moved.rect.y) == wanted), "moved to the left half", moved)
        shot = check.step("capture", platform.capture)
        if shot:
            check.report(None, "picture", f"{shot.image.size} pixels for {shot.rect.w} x {shot.rect.h} points")
    finally:
        child.terminate()
        child.wait(5)
        platform.close()
        folder.cleanup()
    print(f"{check.failures} failed", flush=True)
    return check.failures


if __name__ == "__main__":
    if sys.platform != "darwin":
        sys.exit("this check is for macOS")
    sys.exit(run())
