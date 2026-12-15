"""The macOS backend on a real Mac. Skipped unless asked for, because it opens and drives a window:

    GROUNDJUMP_MAC_CHECK=1 uv run pytest tests/test_macos_real.py -s

or, with a line per check, `uv run python -m groundjump.platform.macos_check`.
"""

from __future__ import annotations

import os
import sys

import pytest


@pytest.mark.skipif(
    sys.platform != "darwin" or os.environ.get("GROUNDJUMP_MAC_CHECK") != "1",
    reason="opens a window on a real Mac: set GROUNDJUMP_MAC_CHECK=1 on a Mac",
)
def test_the_basics_on_a_real_mac() -> None:
    from groundjump.platform.macos_check import run

    assert run() == 0
