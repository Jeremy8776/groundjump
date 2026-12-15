"""Decides whether speech from an open microphone was meant for Slipstream.

An order starts with the name. After that there is a short window in which the name can be left
out, so a conversation feels natural: "Slipstream, press Save" ... "and scroll down". The window
also opens when Slipstream asks something. It always closes by itself, so talk in the room (or a
"yes" to somebody else) cannot steer a task or approve an action later on.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from difflib import SequenceMatcher

from ..core.fastpath import is_no, is_stop, is_yes, normalise_words

WINDOW_SECONDS = 10.0
# What Whisper tends to write for breathing, clicks and music.
_NOISE = {"you", "thank you", "thanks", "thanks for watching", "thank you for watching", "bye", "bye bye", "so", "oh", "um", "uh", "hmm", "mm"}  # fmt: skip


def addressed(text: str, name: str) -> str | None:
    """What was said after the name, "" for only the name, or None when the name is missing.

    Small spelling differences count, because Whisper also writes "Sleepstream" or "slip stream"."""
    words = list(re.finditer(r"\w+", text))
    if words and words[0][0].casefold() in {"hey", "hay", "ok", "okay"}:
        words = words[1:]
    wanted = "".join(re.findall(r"\w+", name.casefold()))
    for count in (1, 2):
        heard = "".join(word[0] for word in words[:count]).casefold()
        close = abs(len(heard) - len(wanted)) < 2 and SequenceMatcher(None, heard, wanted).ratio() > 0.84
        if len(words) >= count and close:
            return text[words[count - 1].end() :].lstrip(" ,.:;!?-").strip()
    return None


class Attention:
    def __init__(self, name: str, clock: Callable[[], float] = time.monotonic) -> None:
        self.name = name
        self._clock = clock
        self._until = 0.0

    def wake(self) -> None:
        """For the next few seconds the name is not needed."""
        self._until = self._clock() + WINDOW_SECONDS

    def order(self, text: str, *, confirming: bool = False) -> str | None:
        """The order in `text`, or None. `confirming` means a yes or no is being waited for."""
        if is_stop(text):  # always counts, because stopping by mistake is cheap
            return text
        named = addressed(text, self.name)
        if named is not None:
            self.wake()
            return named or None
        if self._clock() > self._until or normalise_words(text) in _NOISE:
            return None
        if confirming and not (is_yes(text) or is_no(text)):
            return None
        self.wake()
        return text
