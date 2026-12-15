"""Picks the backend for this operating system."""

from __future__ import annotations

import sys

from .base import Platform, PlatformError


def create_platform(*, pin: int = 0) -> Platform:
    if sys.platform == "win32":
        from .windows.backend import WindowsPlatform

        return WindowsPlatform(pin=pin)
    if pin:
        raise PlatformError("limiting Groundjump to one window only works on Windows so far")
    if sys.platform == "darwin":
        from .macos import MacPlatform

        return MacPlatform()
    from .linux import LinuxPlatform

    return LinuxPlatform()
