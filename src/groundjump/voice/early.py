"""Recognising early: the speech model starts on a sentence while the pause after it is still running.

150 ms into a pause the segmenter
hands on the sound so far, and the recognise thread starts on it while the voice thread goes on
listening. When the pause completes, that early result is used if it is for the same sound:

- same stretch of speech, and no voiced frame since (`Piece.serial` and `Piece.spoken`);
- the final sound starts with exactly the early sound, and what was added is no louder than it, so
  Whisper's volume step (`louder`) treats both the same. Whisper fills any sound up to 30 seconds
  with silence, so a little more quiet at the end does not change the words;
- the same hints.

Anything else is thrown away and recognised again. If the user goes on talking, the early try only
costs time on the recognise thread. It calls nothing the user can see: no `accept`, no orders, no
"hearing" text. Only `on_speech` (reading the screen early) may run for it, which is harmless, and `begins`.

At most one early try per pause, none while the last one is still running, and none at all while
the last recognition took more than SLOWEST_MS. A thrown-away try can hold up the next real
recognition. The next piece can end at the earliest about 600 ms later (some speech, then a full
pause), so a try under about 600 ms never holds anything up. Up to 1 s, the rare hold-up is under
0.4 s, against a saving of up to 0.3 s on every order. Beyond that a slow processor would lose more
than it gains.

A shorter pause
---------------
When the early result is a complete order that the engine can carry out as it is (`patience` is
0), the piece ends after SHORT_MS of quiet instead of 450 ms. "Stop" ends as soon as it is known.

Why 300 ms: in fluent speech the gaps inside a phrase, including the silent closure before a "t"
or "k", are mostly under 200 ms. So 300 ms of quiet after a complete order means the speaker has
stopped, or is hesitating. Not for dictation, which waits longer anyway, and not when the piece goes
on a sentence that is held.

Why "stop" may be faster: stopping by mistake is cheap, and stopping late is not.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass

import numpy as np

from ..core.fastpath import is_stop
from .recogniser import Recogniser
from .segmenter import Piece, Segmenter

SHORT_MS = 300  # the pause after a complete, known order. See the header
SLOWEST_MS = 1000.0  # no early tries while recognition is slower than this

log = logging.getLogger("groundjump")


@dataclass(eq=False)
class EarlyTry:
    """One early try, tied to the sound and hints it was made from."""

    piece: Piece
    hints: list[str]
    result: Future[tuple[bool, str]]
    told: bool = False  # on_speech has run for it
    order: str | None = None
    previewed: bool = False
    judged: bool = False  # ahead.py has seen the words

    def words(self) -> tuple[bool, str] | None:
        """(is speech, words). May have to wait for the end of it."""
        try:
            return self.result.result()
        except Exception:  # recognised again when the pause completes
            log.info("early speech recognition failed", exc_info=True)
            return None


class EarlyTries:
    """Lives on the voice thread. `now`: the last try, until it is used."""

    def __init__(
        self, segmenter: Segmenter, recogniser: Recogniser, hints: Callable[[], list[str]],
        preview: Callable[[str], str | None], patience: Callable[[str], float], on_speech: Callable[[], None],
    ) -> None:  # fmt: skip
        self._segmenter, self._recogniser, self._hints = segmenter, recogniser, hints
        self._preview, self._patience, self._on_speech = preview, patience, on_speech
        self.now: EarlyTry | None = None

    def start(self, piece: Piece) -> None:
        if self.now is not None and not self.now.result.done():
            return  # one job at a time, so tries never pile up
        if self._recogniser.last_ms > SLOWEST_MS:
            self.now = None
            return
        hints = self._hints()
        self.now = EarlyTry(piece, hints, self._recogniser.soon(piece.sound, hints))

    def hurry(self, held: bool) -> Piece | None:
        """End the pause sooner when the early result is a complete, known order. Never shows anything.
        `held`: it goes on a sentence that waits for more."""
        early = self.now
        if early is None or not early.result.done() or not self._segmenter.still(early.piece):
            return None
        heard = early.words()
        if heard is None or not heard[0]:
            return None
        if not early.told:
            early.told = True
            self._on_speech()
        if not early.previewed:
            early.previewed = True
            early.order = self._preview(heard[1]) if re.search(r"\w", heard[1]) else None
        order = early.order
        if not order:
            return None
        if is_stop(order):
            need = 0
        elif not held and self._patience(order) <= 0:
            need = SHORT_MS
        else:
            return None
        return self._segmenter.cut_now() if self._segmenter.quiet_ms >= need else None

    def take(self, piece: Piece) -> tuple[bool, str, bool] | None:
        """(is speech, text, on_speech ran) from the early try, if it was made from this very sound."""
        early, self.now = self.now, None
        if early is None or early.piece.serial != piece.serial or early.piece.spoken != piece.spoken:
            return None
        before, sound = early.piece.sound, piece.sound
        if len(sound) < len(before) or not np.array_equal(sound[: len(before)], before):
            return None
        added = sound[len(before) :]
        if len(added) and float(np.abs(added).max()) > float(np.abs(before).max(initial=0)):
            return None
        if early.hints != self._hints():
            return None
        heard = early.words()  # may still have to wait for the end of it
        return None if heard is None else (*heard, early.told)
