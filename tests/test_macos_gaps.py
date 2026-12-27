"""macOS, on the same fake as test_macos.py: permissions, apps that hide their elements until asked, held modifiers, and
opening apps."""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest
from mac_fake import Desktop, callback_for, node

from groundjump.core import fastpath
from groundjump.core.cancel import CancelToken
from groundjump.platform import macos
from groundjump.platform.base import PlatformError
from groundjump.platform.macos import MacPlatform
from groundjump.platform.macos_ax import Frameworks
from groundjump.platform.macos_input import split_keys

PID, GO = 501, CancelToken()
CTRL_ALT = (1 << 18) | (1 << 19)


def electron(d: Desktop, folder: Path) -> None:
    """Makes the app one of those."""
    (folder / macos.ELECTRON).mkdir(parents=True)
    d.bundles[PID] = str(folder)


def desk(may_see: bool = True) -> tuple[Desktop, MacPlatform]:
    """A window that shows only its own three buttons."""
    d = Desktop()
    d.may_see = may_see
    window = node(PID, "AXWindow", (0, 0, 600, 400), AXTitle="Chat")
    window.add(*(node(PID, "AXButton", (10 * n, 5, 8, 8), AXTitle=name) for n, name in enumerate(("close", "minimise", "zoom"))))
    d.app(PID, "Code", window)
    d.window_entry(41, PID, "Google Chrome", (0, 0, 600, 400))
    d.front = PID
    d.display(1, (0, 0, 1440, 900), (0, 0, 1440, 875), 2880)
    d.on_top[(300, 200)] = window
    platform = MacPlatform(Frameworks(d.ax, d.quartz, d.appkit, d.cf, callback_for))
    platform.start()
    return d, platform


# ------------------------------------------------------------ permissions


def test_without_screen_recording_there_is_no_picture_and_the_model_can_say_why():
    d, platform = desk(may_see=False)
    assert d.asked_to_see == 1 and not platform.caps.capture and "Screen Recording" in platform.caps.notes
    with pytest.raises(PlatformError, match="Screen Recording"):
        platform.capture()
    assert len(platform.missing_permissions()) == 1 and d.asked_to_see == 1  # looking asks nothing


def test_with_it_nobody_is_asked():
    d, platform = desk()
    assert d.asked_to_see == 0 and platform.caps.capture and not platform.caps.notes and platform.missing_permissions() == []


def test_an_old_mac_that_has_no_such_permission_still_takes_pictures():
    d = Desktop()
    del d.quartz.CGPreflightScreenCaptureAccess
    platform = MacPlatform(Frameworks(d.ax, d.quartz, d.appkit, d.cf, callback_for))
    platform.start()
    assert platform.caps.capture


# ------------------------------------------- apps that hide their elements


def test_an_electron_app_is_asked_once_to_show_its_elements_and_gets_a_moment(tmp_path):
    d, platform = desk()
    electron(d, tmp_path)
    app = d.apps[PID]
    more = [node(PID, "AXButton", (10, 50 + 30 * n, 80, 20), AXTitle=f"Channel {n}") for n in range(4)]
    app.on_asked = lambda: threading.Timer(0.1, lambda: app.children[0].add(*more)).start()
    assert "Channel 3" in [e.name for e in platform.snapshot().elements]
    platform.snapshot()
    assert app.asked == 1


def test_an_app_that_has_no_more_to_show_is_waited_for_only_once(monkeypatch, tmp_path):
    monkeypatch.setattr(macos, "SHOWS_S", 0.2)
    d, platform = desk()
    electron(d, tmp_path)
    platform.snapshot()
    reads = d.calls["AXUIElementCopyMultipleAttributeValues"]
    assert reads > 5
    platform.snapshot()
    assert d.calls["AXUIElementCopyMultipleAttributeValues"] - reads == 5  # the window for its place, then it and its buttons


@pytest.mark.parametrize("made_with_it", [True, False])
def test_only_an_electron_app_that_shows_little_is_waited_for(tmp_path, made_with_it):
    d, platform = desk()
    if made_with_it:
        electron(d, tmp_path)
        d.apps[PID].children[0].add(*(node(PID, "AXButton", (10, 50 + 30 * n, 80, 20), AXTitle=f"B{n}") for n in range(4)))
    platform.snapshot()
    assert d.calls["AXUIElementCopyMultipleAttributeValues"] == (9 if made_with_it else 5)  # one look


# ----------------------------------------------------------- the mouse


def test_keys_that_the_user_still_holds_do_not_change_a_click_a_drag_or_the_wheel():
    d, platform = desk()
    d.held = CTRL_ALT  # just said yes with Ctrl+Alt+Y. With Ctrl, a click is a right click
    platform.click_at(300, 200, "left", GO)
    platform.drag(300, 200, 310, 200, GO)
    platform.scroll("down", 1, None, GO)
    assert {e.kind for e in d.posted} >= {1, 2, 5, 6, "scroll"} and all(e.flags == 0 for e in d.posted)


# ---------------------------------------------------- zoom, plus and apps


@pytest.mark.parametrize(("order", "keys"), [("zoom in", "cmd+="), ("zoom out", "cmd+-"), ("reset zoom", "cmd+0")])
def test_zoom_needs_no_model(order, keys):
    _, platform = desk()
    actions = fastpath.plan(order, platform.snapshot(), platform.shortcuts, platform.has_app)
    assert actions and (actions[0].do, actions[0].keys) == ("key", keys)
    platform.press(keys, 1, GO)


def test_a_plus_is_shift_and_the_equals_key():
    assert split_keys("cmd+plus") == split_keys("cmd++") == (["cmd", "shift"], "=") and split_keys("+") == (["shift"], "=")
    d, platform = desk()
    platform.press("cmd+plus", 1, GO)
    assert [(e.code, e.flags) for e in d.posted if e.down] == [(24, (1 << 20) | (1 << 17))]


@pytest.fixture
def apps(monkeypatch, tmp_path):
    """Only the Finder is there, and `open` answers what the test wants."""
    finder = tmp_path / "CoreServices" / "Finder.app"
    finder.mkdir(parents=True)
    monkeypatch.setattr(macos, "APP_FOLDERS", (tmp_path / "Applications",))
    monkeypatch.setattr(macos, "MORE_APPS", (finder, tmp_path / "Safari.app"))
    monkeypatch.setattr(macos.Path, "home", lambda: tmp_path)
    ran: list[list[str]] = []

    def opens(result):
        def run(command, **how):
            ran.append(command)
            if isinstance(result, Exception):
                raise result
            done = subprocess.CompletedProcess(command, result)
            if how.get("check"):
                done.check_returncode()
            return done

        monkeypatch.setattr(macos.subprocess, "run", run)
        return ran

    return opens


def test_the_finder_can_be_opened(apps):
    ran = apps(0)
    _, platform = desk()
    assert platform.has_app("Finder") and not platform.has_app("Safari")
    platform.open_app("finder")
    assert Path(ran[0][-1]).name == "Finder.app"


@pytest.mark.parametrize("result", [1, subprocess.TimeoutExpired("open", 10), FileNotFoundError("open")])
def test_an_app_that_did_not_open_is_not_called_open(apps, result):
    apps(result)
    _, platform = desk()
    with pytest.raises(PlatformError, match="could not open Finder"):
        platform.open_app("Finder")
