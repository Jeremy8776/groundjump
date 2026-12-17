"""Hearing the first step of a sentence while the user is still saying the rest.

In a longer sentence without a pause, the words so far are recognised every TRY_MS, on the same thread as
everything else. The short pauses inside a sentence give words as well, from the early tries of the listener.
Both are only shown to `begins`, which says whether a step has begun. Once per sentence is enough.

What it may cost, and why it stays small:
- A try can hold up the early try in the pause after the sentence by at most its own length. So there are no
  tries in the middle of speech while recognition takes longer than QUICK_MS. A slow computer still has the pauses.
- Tries stop when the sentence turns out not to be for Groundjump, so that a television does not keep the speech model
  busy: after MISSES tries without an order in them.
- None while `begins` could not say yes anyway, which `ready` knows: a task is running, for example.

Nothing here is shown to the user or kept. The whole sentence is still recognised at its end, as always.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from concurrent.futures import Future

from .segmenter import Piece, Segmenter

FIRST_MS, TRY_MS = 900, 450  # of speech: the shortest first step with a word after it, and then this often
QUICK_MS = 400.0
MISSES = 2


class Ahead:
    """Lives on the voice thread. `hear(piece)` starts recognising, `preview(text)` gives the order in it or None."""

    def __init__(
        self,
        hear: Callable[[Piece], Future[tuple[bool, str]]],
        preview: Callable[[str], str | None],
        begins: Callable[[str], bool],
        ready: Callable[[], bool],
        on_order: Callable[[], None],
    ) -> None:
        self._hear, self._preview, self._begins, self._ready, self._on_order = hear, preview, begins, ready, on_order
        self.begun = False  # a step of this sentence is running or has run
        self._job: Future[tuple[bool, str]] | None = None
        self._serial = -1  # the stretch of speech that the rest is about
        self._next_ms = FIRST_MS
        self._misses = 0
        self._told = False

    def over(self) -> bool:
        """The sentence has ended. Returns whether a step of it had begun."""
        begun, self.begun, self._job = self.begun, False, None
        return begun

    def listen(self, segmenter: Segmenter, last_ms: float, before: str) -> None:
        """Called for each bit of sound. `before`: the first part of the sentence, when a pause has cut it."""
        if self._job and self._job.done():
            job, self._job = self._job, None
            if not job.cancelled() and not job.exception() and segmenter.serial == self._serial:
                self.judge(*job.result(), before)
        if segmenter.serial != self._serial:
            self._serial, self._next_ms, self._misses, self._told = segmenter.serial, FIRST_MS, 0, False
        if self.begun or self._job or self._misses >= MISSES or not 0 < last_ms <= QUICK_MS:
            return
        if segmenter.quiet_ms or segmenter.spoken_ms < self._next_ms or not self._ready():
            return  # in a pause, the listener has a try of its own
        if piece := segmenter.so_far():
            self._next_ms = segmenter.spoken_ms + TRY_MS
            self._job = self._hear(piece)

    def judge(self, speech: bool, text: str, before: str) -> None:
        """Words from the middle of a sentence. Start its first step if that is clear by now."""
        if self.begun or not speech or not re.search(r"\w", text):
            return
        order = f"{before.rstrip(' .,!?…-')}, {text}" if before else self._preview(text)
        if not order:
            self._misses += 1
            return
        self._misses = 0
        if not self._told:
            self._told = True
            self._on_order()
        self.begun = self._begins(order)
