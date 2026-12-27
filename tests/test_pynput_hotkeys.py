"""The global keys of macOS and Linux, with a stand-in for pynput that follows its source (1.8.2)."""

import sys
import threading
import time
from types import SimpleNamespace as NS

import pytest

from groundjump.core.cancel import CancelToken
from groundjump.platform import pynput_hotkeys
from groundjump.platform.base import KeyBindings, KeyHandlers, PlatformError
from groundjump.platform.linux import LinuxPlatform
from groundjump.platform.pynput_hotkeys import OwnKeys, PynputHotkeys

ESC, GO = "<esc>", CancelToken()


class HotKey:
    def __init__(self, keys, call) -> None:
        self.keys, self.call, self.down = set(keys), call, set()

    @staticmethod
    def parse(keys: str) -> list[str]:
        return keys.split("+")

    def press(self, key) -> None:
        if key in self.keys - self.down:
            self.down.add(key)
            if self.down == self.keys:
                self.call()

    def release(self, key) -> None:
        self.down.discard(key)


class Listener(threading.Thread):
    how = "works"

    def __init__(self, on_press, on_release) -> None:
        super().__init__(daemon=True)
        self.on_press, self.on_release, self.running = on_press, on_release, False
        self.ready, self.end = threading.Event(), threading.Event()

    def canonical(self, key):
        return key

    def run(self) -> None:
        self.running = True
        if self.how == "dies":  # xorg: no RECORD extension, so it raises before it is ready
            return
        self.ready.set()
        if self.how == "refused":  # darwin: no event tap. It says ready, and `running` stays true
            return
        self.end.wait()

    def wait(self) -> None:
        self.ready.wait()

    def stop(self) -> None:
        self.end.set()


@pytest.fixture
def clock(monkeypatch):
    now = NS(now=100.0)
    now.monotonic = lambda: now.now
    now.later = lambda: setattr(now, "now", now.now + pynput_hotkeys.OWN_S + 0.05)
    monkeypatch.setattr(pynput_hotkeys, "time", now)
    return now


@pytest.fixture
def keys(monkeypatch):
    """Starts the hotkeys, and gives what they did."""
    monkeypatch.setitem(sys.modules, "pynput", NS(keyboard=NS(Key=NS(esc=ESC), HotKey=HotKey, Listener=Listener)))
    monkeypatch.setattr(pynput_hotkeys, "READY_S", 0.2)
    monkeypatch.setattr(pynput_hotkeys, "DIES_S", 0.05)
    made = []

    def start(own: OwnKeys | None = None, system: str = "linux"):
        monkeypatch.setattr(sys, "platform", system)
        did: list[str] = []
        made.append(hotkeys := PynputHotkeys(own))
        handlers = KeyHandlers(stop=lambda: did.append("stop"), talk=lambda down: did.append(f"talk {down}"), busy=lambda: True)
        assert hotkeys.start(KeyBindings(), handlers) == []
        return hotkeys._listener, did

    yield start
    for hotkeys in made:
        hotkeys.close()


@pytest.mark.parametrize(("how", "system", "advice"), [("refused", "darwin", "Input Monitoring"), ("dies", "linux", "RECORD")])
def test_it_does_not_start_without_a_stop_key_that_works(keys, monkeypatch, how, system, advice):
    monkeypatch.setattr(Listener, "how", how)
    started = time.monotonic()
    with pytest.raises(PlatformError, match=advice):
        keys(system=system)
    assert time.monotonic() - started < 2


def test_the_users_own_keys_stop_and_talk(keys):
    listener, did = keys()
    listener.on_press(ESC)
    for key in ("<ctrl>", "<alt>", "<backspace>"):
        listener.on_press(key)
    listener.on_press("<f9>")
    listener.on_press("<f9>")  # repeated while it is held
    listener.on_release("<f9>")
    assert did == ["stop", "stop", "talk True", "talk False"]


@pytest.mark.parametrize("chord", ["esc", "Escape", "ctrl+shift+esc"])
def test_an_esc_that_groundjump_sends_does_not_stop_its_own_task(keys, clock, chord):
    """Also when it had to wait first until the user let go of the keys that said yes."""
    platform = LinuxPlatform()
    listener, did = keys(platform._own)

    def chord_sent(_keys, times, _cancel, guard) -> None:
        clock.later()
        for _ in range(times):
            guard()
            listener.on_press(ESC)

    platform.x = NS(chord=chord_sent)
    platform._bring_to_front, platform._guard = lambda: (None, None), lambda _window: lambda: None
    platform.press(chord, 2, GO)
    assert did == []
    clock.later()
    listener.on_press(ESC)
    assert did == ["stop"]


def test_a_talk_key_that_groundjump_sends_does_not_open_the_microphone(keys, clock):
    own = OwnKeys()
    listener, did = keys(own)
    own.marking("f9", lambda: None)()
    listener.on_press("<f9>")
    listener.on_release("<f9>")
    assert did == []
    own.marking("enter", lambda: None)()  # another key says nothing about this one
    clock.later()
    listener.on_press("<f9>")
    own.marking("f9", lambda: None)()
    listener.on_release("<f9>")  # a microphone never stays open because of it
    assert did == ["talk True", "talk False"]


def test_a_mac_tells_the_users_esc_from_one_that_groundjump_sends(keys, clock):
    own = OwnKeys()
    listener, did = keys(own, "darwin")
    own.marking("esc", lambda: None)()
    listener.on_press(ESC, True)
    assert did == []
    listener.on_press(ESC, False)
    assert did == ["stop"]
    clock.later()
    listener.on_press(ESC, True)  # from somewhere else, such as screen sharing: that counts as the user's
    assert did == ["stop", "stop"]


def test_a_press_that_was_refused_is_not_noted():
    own = OwnKeys()

    def refuse() -> None:
        raise PlatformError("another window came to the front")

    with pytest.raises(PlatformError):
        own.marking("esc", refuse)()
    assert not own.sends("esc")
