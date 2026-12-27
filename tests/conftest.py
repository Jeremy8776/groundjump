"""No test may open the real microphone, whatever it forgets to replace."""

import sys

import pytest


class NoMicrophone:
    def __getattr__(self, name):
        raise RuntimeError(f"a test tried to use the real sound devices ({name})")


@pytest.fixture(autouse=True)
def no_microphone(monkeypatch):
    monkeypatch.setitem(sys.modules, "sounddevice", NoMicrophone())
