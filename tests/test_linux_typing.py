"""Typing and keys on Linux, without Linux: a made-up X server, and an app that reads its keys late, as one on a busy
computer does. It reads each key with the keyboard layout of that moment, which is how characters went missing."""

import threading
import time
from types import SimpleNamespace as NS

import pytest

from groundjump.core.cancel import Cancelled, CancelToken
from groundjump.platform.base import PlatformError
from groundjump.platform.linux import LinuxPlatform
from groundjump.platform.linux_x11 import X11

SHIFT, CAPS, SPARE = 50, 66, (200, 201)
SHIFT_SYM, CAPS_SYM = 0xFFE1, 0xFFE5
KEYS = {38: "aA", 43: "hH", 26: "eE", 46: "lL", 32: "oO", 10: "1!", 65: "  "}


def char_of(sym: int) -> str:
    return chr(sym - 0x01000000 if sym >= 0x01000000 else sym)


class Server:
    """The X server and the app in one: the parts of python-xlib's Display that typing uses."""

    def __init__(self, lag: float = 0.0, caps: bool = False) -> None:
        self.rows = {code: [ord(c) for c in chars] for code, chars in KEYS.items()}
        self.rows |= {SHIFT: [SHIFT_SYM, 0], CAPS: [CAPS_SYM, 0]} | {code: [0, 0] for code in SPARE}
        self.lag, self.caps, self.shift = lag, caps, False
        self.keys: list[tuple[float, int, bool, bool]] = []  # when, which key, with Shift, with Caps Lock
        self.text, self.read = "", 0
        self.display = NS(info=NS(min_keycode=8, max_keycode=255))

    def fake_input(self, _display, kind: int, code: int) -> None:
        if code == SHIFT:
            self.shift = kind == 2
        elif code == CAPS:
            self.caps = self.caps != (kind == 2)
        elif kind == 2:
            self.keys.append((time.monotonic(), code, self.shift, self.caps))

    def app_reads(self) -> int:
        while self.keys and time.monotonic() - self.keys[0][0] >= self.lag:
            _, code, shift, caps = self.keys.pop(0)
            low, high = self.rows[code][:2]
            letters = low and char_of(low).isalpha()
            pair = letters and low != high
            sym = high if shift != (caps and bool(pair)) else low
            self.text += "" if not sym else char_of(sym).upper() if caps and letters and not pair else char_of(sym)
            self.read += bool(sym)
        return self.read

    def change_keyboard_mapping(self, code: int, rows) -> None:
        self.app_reads()
        self.rows[code] = list(rows[0])

    def get_keyboard_mapping(self, first: int, count: int):
        return [self.rows.get(code, [1, 1]) for code in range(first, first + count)]

    def query_keymap(self):
        return [0] * 32

    def keysym_to_keycode(self, _sym: int) -> int:
        return 0

    def pending_events(self) -> int:
        return 0

    def sync(self) -> None: ...

    def flush(self) -> None: ...


class Reports:
    """Stands in for linux_events.Watcher: the app says how many characters it has taken in, or never says anything."""

    def __init__(self, server: Server, says: bool) -> None:
        self.server, self.says = server, says

    def count_typing(self, _app: str) -> int:
        return self.server.app_reads() if self.says else 0

    def keep_pace(self, app_has: int, cancel: CancelToken, seconds: float) -> bool:
        deadline = time.monotonic() + (seconds if self.says else 0.01)
        while not self.says or self.server.app_reads() < app_has:
            if time.monotonic() > deadline:
                return False
            cancel.sleep(0.002)
        return True


def desk(server: Server, says: bool = True) -> LinuxPlatform:
    x = X11.__new__(X11)
    x.lock, x.display = threading.RLock(), server
    x.X = NS(KeyPress=2, KeyRelease=3, LockMask=2)
    x.XK = NS(string_to_keysym={"Shift_L": SHIFT_SYM, "Caps_Lock": CAPS_SYM}.get)
    x.xtest = NS(fake_input=server.fake_input)
    x.root = NS(query_pointer=lambda: NS(mask=2 if server.caps else 0))
    platform = LinuxPlatform()
    platform.x, platform.watcher = x, Reports(server, says)
    return platform


def typed(server: Server, text: str, says: bool = True, cancel: CancelToken | None = None) -> str:
    desk(server, says)._type(text, cancel or CancelToken(), lambda: None, "app")
    left = dict(server.rows)
    time.sleep(server.lag)
    server.app_reads()
    assert left[SPARE[0]] == left[SPARE[1]] == [0, 0]  # the layout is as it was
    return server.text


@pytest.mark.parametrize("says", [True, False])
def test_characters_that_are_not_on_the_keyboard_wait_for_a_slow_app(says):
    assert typed(Server(lag=0.12), "Héllo €", says) == "Héllo €"


def test_a_spare_key_is_only_used_again_once_the_app_has_read_it():
    assert typed(Server(lag=0.12), "é€ü é") == "é€ü é"  # four characters, two spare keys


def test_a_stop_does_not_wait_for_the_app_and_still_puts_the_layout_back():
    server, token = Server(lag=5), CancelToken()
    threading.Timer(0.1, token.cancel).start()
    started = time.monotonic()
    with pytest.raises(Cancelled):
        desk(server)._type("é" * 5, token, lambda: None, "app")
    assert time.monotonic() - started < 0.6 and server.rows[SPARE[0]] == [0, 0]


@pytest.mark.parametrize("says", [True, False])
def test_caps_lock_does_not_turn_letters_round_and_is_put_back(says):
    server = Server(caps=True)
    assert typed(server, "Hello é 1!", says) == "Hello é 1!" and server.caps


def test_caps_lock_comes_back_after_a_stop():
    server, token = Server(caps=True), CancelToken()

    def guard() -> None:
        if len(server.keys) == 2:
            token.cancel()

    with pytest.raises(Cancelled):
        desk(server)._type("hello", token, guard, "")
    assert server.caps and not server.shift


def test_caps_lock_that_no_key_turns_off_is_the_users_to_turn_off():
    server = Server(caps=True)
    del server.rows[CAPS]
    with pytest.raises(PlatformError, match="Caps Lock"):
        desk(server)._type("hello", CancelToken(), lambda: None, "app")
    assert not server.keys
