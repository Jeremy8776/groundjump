"""From the microphone to orders.

In open mode the microphone stays open until it is muted, and `accept` decides what was meant
for us. In push mode it is only open while the talk key is held. Audio stays in memory and is
dropped after recognition.

A pause ends a piece, not always a sentence. `patience` says how long to wait for more after the
words so far. When more comes, the sound of both is recognised again as one, because a speech model
hears a whole sentence better than its halves. Waiting is counted in sound, not on a clock, so that
slow recognition cannot use up the time the user has to go on.

Two threads. The voice thread cuts the sound and decides, all of it here. The recognise thread runs the speech model, see
recogniser.py. Recognition may start early in a pause, see early.py.

Starting before the end
-----------------------
With `begins`, the first step of a longer sentence can run while the user is still speaking: see ahead.py. Every
sentence for which `begins` said yes ends either in `on_order` or in `on_nothing`.

The risk that is left: a hesitation of 300 to 450 ms after an order that is complete by itself,
such as "press save ... as" or "scroll down ... to the bottom". The first part then runs before
the rest is heard. The rest still arrives, and `goes_on` in control joins "as ..." or "to ..." to
the last order, but the first action has already happened. With 450 ms the same is true of longer
hesitations, so this only widens a risk that was there before.

Dropping
--------
`drop` forgets everything that was said up to that moment: sound that waits in the queue, words that are being
recognised, a sentence that is held, and the rest of one that is still being said, up to a full pause or the release
of the key. Any thread may call it. It raises `generation` at once and puts that number
in the queue behind the old sound. Until the voice thread reaches it, whatever it has in hand is `_stale`, and
nothing stale is handed on. `on_order` and `begins` run under the lock that `drop` takes, so `generation` still
belongs to the words there. Whoever passes the words on to another thread compares it again on that side.
Old sound still goes through the segmenter, which has to know whether the user was speaking at the moment of the drop.

Muted
-----
`wanted` is the only answer to "may the microphone be open". Set it first, on any thread, and call `apply` or `talk` after
that. Every way to open it asks `wanted` under the lock that opening and closing take. So a mute counts at once, also while
another thread is looking for microphones, and a late open cannot undo it.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any

import numpy as np

from ..core.fastpath import is_stop
from .ahead import Ahead
from .attention import is_chatter
from .base import SAMPLE_RATE, Transcriber, VoiceError
from .early import EarlyTries, EarlyTry
from .endings import unfinished
from .recogniser import Recogniser
from .segmenter import Piece, Segmenter

LONGEST = 25.0  # seconds. Whisper hears 30 at a time

log = logging.getLogger("groundjump")
_FLUSH, _DROP = "flush", "drop"


class Listener:
    """`on_order(text, recognition_ms)` and `on_state(listening)` run on the voice thread."""

    def __init__(
        self,
        transcriber: Transcriber,
        on_order: Callable[[str, float], None],
        on_state: Callable[[bool], None],
        *,
        hints: Callable[[], list[str]] = list,
        accept: Callable[[str], str | None] = lambda text: text,
        preview: Callable[[str], str | None] = lambda text: text,
        on_speech: Callable[[], None] = lambda: None,
        patience: Callable[[str], float] = lambda order: 0.0,
        starts_over: Callable[[str], bool] = lambda text: False,
        on_waiting: Callable[[str], None] = lambda order: None,
        begins: Callable[[str], bool] | None = None,
        ready: Callable[[], bool] = lambda: True,
        on_nothing: Callable[[], None] = lambda: None,
        on_dropped: Callable[[], None] = lambda: None,
        on_trouble: Callable[[str], None] = lambda text: None,
        device: int | None = None,
        early: bool = True,
    ) -> None:
        """`preview` is `accept` without side effects. It may be asked about words that are thrown away.
        `begins`, `ready` and `on_nothing`: see "Starting before the end". All three run on the voice thread.
        `on_dropped`: a whole order was forgotten because of `drop`. `on_trouble`: words for the user, from any thread."""
        self._on_order, self._on_state, self._hints = on_order, on_state, hints
        self._accept, self._on_speech = accept, on_speech
        self._patience, self._starts_over, self._on_waiting = patience, starts_over, on_waiting
        self._held: np.ndarray | None = None  # the sound of a sentence that may go on
        self._order = ""  # what it says so far
        self._took = 0.0
        self._wait = 0.0  # seconds of sound still to wait
        self._device = device
        self._stream: Any = None
        self.receiving = False  # has any sound arrived since the microphone was opened?
        self.heard_at = 0.0  # when sound last came in. An open microphone also sends silence
        self._sound: queue.Queue[np.ndarray | str | int | None] = queue.Queue()  # a number is a drop
        self.generation = 0  # how often everything was dropped
        self._reached = 0  # the drop that the voice thread has come to
        self._handing = threading.RLock()  # held while words are handed on, and while they are dropped
        self.wanted = False  # see "Muted"
        self._microphone = threading.RLock()  # opening and closing take a while, and come from several threads
        self._on_dropped = on_dropped
        self._segmenter = Segmenter(early_ms=150 if early else 0)
        self._recogniser = Recogniser(transcriber, on_trouble)
        self._tries = EarlyTries(self._segmenter, self._recogniser, hints, preview, patience, on_speech)
        self._on_nothing = on_nothing
        self._begins = begins
        self._ahead = Ahead(self._hear_soon, preview, self._begin, ready, on_speech) if begins else None
        self._thread = threading.Thread(target=self._run, name="voice", daemon=True)

    @property
    def transcriber(self) -> Transcriber:
        return self._recogniser.transcriber

    @transcriber.setter
    def transcriber(self, transcriber: Transcriber) -> None:
        self._recogniser.transcriber = transcriber

    @property
    def last_ms(self) -> float:
        """How long the last recognition took."""
        return self._recogniser.last_ms

    @last_ms.setter
    def last_ms(self, ms: float) -> None:
        self._recogniser.last_ms = ms

    @property
    def _early(self) -> EarlyTry | None:
        return self._tries.now

    def start(self) -> None:
        """Load the speech model. The microphone stays closed until `listen` or `talk`."""
        self._recogniser.transcriber.prepare()
        self._thread.start()

    def listen(self, on: bool) -> None:
        """Open mode: start listening, or mute."""
        self.wanted = on
        self.apply()

    def apply(self) -> bool:
        """Open or close the microphone, as `wanted` says by now. Returns whether it is open."""
        with self._microphone:
            if self.wanted:
                self._open()
            else:
                self._shut()
                self.drop()
                self._sound.put(_FLUSH)  # whatever comes after opening it again is new
            return self.is_open

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def use(self, device: Callable[[], int | None]) -> None:
        """Change microphone. `device` runs while nothing is open, so it may look for new ones."""
        with self._microphone:
            self._shut()
            try:
                self._device = device()
            finally:
                if self.wanted:
                    self._open()

    def talk(self, down: bool) -> None:
        """The talk key went down or up, and `wanted` says how it is now. May take a while, and raises VoiceError when
        the microphone does not open."""
        with self._microphone:
            try:
                if not down:
                    self._shut()
                    self._sound.put(_FLUSH)
                elif self.wanted:
                    self._open()
            except VoiceError:
                self._on_state(False)
                raise
            self._on_state(self.is_open)

    def drop(self) -> None:
        """Forget all that was said so far, also what is being recognised now. Any thread, and quick."""
        with self._handing:
            self.generation += 1
            self._sound.put(self.generation)

    def cut_off(self) -> None:
        """The microphone went away: what was said so far is all there will be."""
        self._sound.put(_FLUSH)

    def close(self) -> None:
        self._recogniser.closing()
        self.wanted = False
        with self._microphone:
            self._shut()
        self._sound.put(None)
        if self._thread.is_alive():
            self._thread.join(2)
        self._recogniser.close()

    def feed(self, audio: np.ndarray) -> None:
        """Sound in, from the microphone callback or from a test."""
        self.receiving, self.heard_at = True, time.monotonic()
        self._sound.put(audio)

    def _open(self) -> None:
        if self._stream:
            return
        import sounddevice as sd

        self.receiving, self.heard_at = False, time.monotonic()

        try:
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=480, device=self._device,
                callback=lambda data, *_: self.feed(data[:, 0].copy()),
            )  # fmt: skip
            self._stream.start()
        except Exception as exc:
            self._stream = None
            raise VoiceError(f"could not open the microphone: {exc}") from exc

    def _shut(self) -> None:
        stream, self._stream = self._stream, None
        if stream:
            stream.stop()
            stream.close()

    def _run(self) -> None:
        while (item := self._sound.get()) is not None:
            if isinstance(item, int):
                self._reached, item = item, _DROP
            elif self._stale:
                self._segmenter.end() if isinstance(item, str) else self._segmenter.cut(item)
                continue
            if isinstance(item, str) and item == _DROP:
                self._segmenter.forget()
                self._tries.now = None
                pieces = []
            elif isinstance(item, str):
                tail = self._segmenter.end()
                pieces = [] if tail is None else [tail]
            else:
                pieces = self._segmenter.cut(item)
            finals = []
            for piece in pieces:
                if not piece.final:
                    self._tries.start(piece)
                    continue
                finals.append(piece)
                try:
                    self._recognise(piece)
                except Exception:  # one bad piece must not end listening
                    log.exception("speech recognition failed")
                    self._failed()
            if not finals and not isinstance(item, str):
                try:
                    if (sooner := self._tries.hurry(self._held is not None)) is not None:
                        finals.append(sooner)
                        self._recognise(sooner)
                except Exception:
                    log.exception("speech recognition failed")
                    self._failed()
            if self._held is not None:
                if isinstance(item, str):
                    self._let_go(item != _DROP, dropped=item == _DROP)  # the key was released, or all was dropped
                elif not finals:
                    self._wait -= len(item) / SAMPLE_RATE
                    if self._wait <= 0 and not self._segmenter.hearing:
                        self._let_go()
            if self._ahead:
                try:
                    self._look_ahead(self._ahead)
                except Exception:
                    log.exception("could not start early")

    @property
    def _stale(self) -> bool:
        """What the voice thread has in hand is from before a drop."""
        return self._reached != self.generation

    def _failed(self) -> None:
        self._held, self._order = None, ""  # the rest of that sentence is lost, and half of it is no order
        self._recogniser.lost()

    def _begin(self, order: str) -> bool:
        assert self._begins
        with self._handing:
            return not self._stale and self._begins(order)

    def _hear_soon(self, piece: Piece) -> Future[tuple[bool, str]]:
        return self._recogniser.soon(piece.sound, self._hints())

    def _look_ahead(self, ahead: Ahead) -> None:
        if not self._segmenter.hearing:
            if self._held is None and ahead.over():
                self._on_nothing()  # else `_give` would have ended the sentence
            return
        early, before = self._tries.now, self._order if self._held is not None else ""
        if early and not early.judged and early.piece.serial == self._segmenter.serial and early.result.done():
            early.judged = True
            if (heard := early.words()) is not None:
                ahead.judge(*heard, before)
        ahead.listen(self._segmenter, self.last_ms, before)

    def _give(self, order: str) -> None:
        with self._handing:
            if self._stale:
                self._on_dropped()
                return  # the drop is still in the queue, and ends the sentence
            if self._ahead:
                self._ahead.over()
            self._on_order(order, self._took)

    def _let_go(self, give: bool = True, *, dropped: bool = False) -> None:
        """The sentence is complete, or the user has had time enough."""
        order, held, self._held, self._order = self._order, self._held is not None, None, ""
        if give:
            self._give(order)
        elif held and dropped:
            self._on_dropped()

    # --------------------------------------------------------------------- pieces

    def _recognise(self, piece: Piece) -> None:
        # Starts when the pause has ended, so the trace shows only what the user really waited for.
        started = time.perf_counter()
        sound = piece.sound
        early = self._tries.take(piece)
        if early is not None:
            speech, text, told = early
            if not speech:
                return
            if not told:
                self._on_speech()
        else:
            if not self._recogniser.is_speech(sound):
                return
            self._on_speech()
            text = self._recogniser.words(sound, self._hints())
        if self._stale or not re.search(r"\w", text):
            return
        if self._held is not None and is_chatter(text):
            return  # breathing while they think is not the rest of the sentence
        if self._held is not None and (is_stop(text) or self._starts_over(text)):
            self._let_go(give=not is_stop(text) and not unfinished(self._order))
        before = self._order
        if self._held is not None:
            sound = np.concatenate([self._held, sound])
            whole = self._recogniser.words(sound, self._hints())
            if self._stale:
                return
            order = self._accept(whole) if re.search(r"\w", whole) else None
            order = order or f"{before.rstrip(' .,!?…-')} {text}"  # the name was lost, so keep what was heard
        else:
            order = self._accept(text)
        self._took = (time.perf_counter() - started) * 1000
        if not order or not re.search(r"\w", order):
            return
        self._wait = self._patience(order)
        if self._wait <= 0 or len(sound) > LONGEST * SAMPLE_RATE:
            self._held, self._order = None, ""
            self._give(order)
            return
        self._held, self._order = sound, order
        if not self._stale:
            self._on_waiting(order)
