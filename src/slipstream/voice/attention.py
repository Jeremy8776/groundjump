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


_OPENERS = {"hey", "hay", "hi", "hello", "yo", "ok", "okay", "oh", "so", "um", "uh", "and", "now", "right", "please"}


def _skeleton(text: str) -> str:
    """How a word sounds, roughly: no vowels, and no difference between letters that get mixed up."""
    letters = re.sub(r"[aeiouyhw\W_]", "", text.casefold()).translate(str.maketrans("dbzcq", "tpskk"))
    return re.sub(r"(.)\1+", r"\1", letters)


def addressed(text: str, name: str) -> str | None:
    """What was said after the name, "" for only the name, or None when the name is missing.

    Compares sounds, not spelling, because Whisper also writes "Sleepstream", "slip stream" or, for
    "hey Slipstream", "Hayslipstream" and "Hase lips dream"."""
    words = list(re.finditer(r"\w+", text))
    while words and words[0][0].casefold() in _OPENERS:
        words = words[1:]
    wanted = _skeleton(name)
    by_sound = len(wanted) > 4
    best, end = 0.84, None
    for count in range(1, min(4, len(words)) + 1):
        joined = "".join(word[0] for word in words[:count])
        if by_sound:
            heard, target = _skeleton(joined), wanted
        else:  # too short to go by sound: "Mary" and "more" would be the same
            heard, target = joined.casefold(), "".join(re.findall(r"\w+", name.casefold()))
        ratio = SequenceMatcher(None, heard, target).ratio()
        if ratio > best and abs(len(heard) - len(target)) < 2:
            best, end = ratio, words[count - 1].end()
    return None if end is None else text[end:].lstrip(" ,.:;!?-").strip()


def only_a_misheard_name(text: str, name: str) -> bool:
    """ "TipStream" on its own. Looser than `addressed`, so it may only prevent an order, never give one."""
    heard, target = _skeleton(text), _skeleton(name)
    close = SequenceMatcher(None, heard, target).ratio() > 0.7 and abs(len(heard) - len(target)) < 2
    return len(target) > 4 and len(text.split()) < 3 and close


class Attention:
    def __init__(
        self,
        name: str,
        clock: Callable[[], float] = time.monotonic,
        *,
        on_wake: Callable[[], None] = lambda: None,
        on_ignored: Callable[[str], None] = lambda text: None,
    ) -> None:
        """`on_wake`: only the name was said. `on_ignored`: this was said without the name."""
        self.name = name
        self._on_wake, self._on_ignored = on_wake, on_ignored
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
            if not named:
                self._on_wake()
            return named or None
        if normalise_words(text) in _NOISE:
            return None
        if self._clock() > self._until or (confirming and not (is_yes(text) or is_no(text))):
            self._on_ignored(text)
            return None
        if only_a_misheard_name(text, self.name):
            self.wake()
            self._on_wake()
            return None
        self.wake()
        return text
