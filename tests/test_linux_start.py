"""A start that fails on Linux, without Linux: the user has to read what to install, not a traceback."""

from types import SimpleNamespace as NS

import pytest

from groundjump.core.worker import Worker
from groundjump.platform import linux
from groundjump.platform.base import PlatformError
from groundjump.platform.linux import LinuxPlatform


async def start_and_close(platform: LinuxPlatform) -> None:
    """As the app does it: whatever happens, everything is closed."""
    worker = Worker(platform)
    try:
        await worker.start()
    finally:
        await worker.close()


async def test_a_missing_package_is_what_the_user_reads(monkeypatch):
    def missing():
        raise PlatformError("install python3-gi")

    monkeypatch.setattr(linux, "Bus", missing)
    with pytest.raises(PlatformError, match="install python3-gi"):
        await start_and_close(LinuxPlatform())


async def test_what_did_start_is_closed_when_the_screen_cannot_be_reached(monkeypatch):
    closed = []

    def no_screen():
        raise PlatformError("I cannot reach the X display")

    monkeypatch.setattr(linux, "Bus", lambda: NS(close=lambda: closed.append("bus"), variant=lambda *_: None))
    monkeypatch.setattr(linux, "X11", no_screen)
    monkeypatch.setattr(linux, "on_wayland", lambda: False)
    with pytest.raises(PlatformError, match="X display"):
        await start_and_close(LinuxPlatform())
    assert closed == ["bus"]
