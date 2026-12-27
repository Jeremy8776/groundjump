"""From the microphone to orders.

In open mode the microphone stays open until it is muted, and `accept` decides what was meant
for us. In push mode it is only open while the talk key is held. Audio stays in memory and is
dropped after recognition.

A pause ends a piece, not always a sentence. `patience` says how long to wait for more after the
words so far. When more comes, the sound of both is recognised again as one, because a speech model
hears a whole sentence better than its halves. Waiting is counted in sound, not on a clock, so that
slow recognition cannot use up the time the user has to go on.

Recognising early
-----------------
Two threads. The voice thread cuts the sound and decides. The recognise thread runs every call to
the speech model, one at a time, so model calls never overlap. 150 ms into a pause the segmenter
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
recognised and a sentence that is held. Any thread may call it. It raises `generation` at once and puts that number
in the queue behind the old sound. Until the voice thread reaches it, whatever it has in hand is `_stale`, and
nothing stale is handed on. `on_order` and `begins` run under the lock that `drop` takes, so `generation` still
belongs to the words there. Whoever passes the words on to another thread compares it again on that side.

When recognition fails
----------------------
The same sound gets one more try, because a graphics card is often full for a moment only. Then `fall_back` loads the
next model down, for that sound too, so the order is not lost. When nothing works, `on_trouble` says so once, until
recognition works again.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..core.fastpath import is_stop
from .ahead import Ahead
from .attention import is_chatter
from .base import SAMPLE_RATE, Transcriber, VoiceError
from .endings import unfinished
from .segmenter import Piece, Segmenter

LONGEST = 25.0  # seconds. Whisper hears 30 at a time
SHORT_MS = 300  # the pause after a complete, known order. See the header
SLOWEST_MS = 1000.0  # no early tries while recognition is slower than this

log = logging.getLogger("groundjump")
_FLUSH, _DROP = "flush", "drop"


@dataclass(eq=False)
class _Early:
    """One early try, tied to the sound and hints it was made from."""

    piece: Piece
    hints: list[str]
    result: Future[tuple[bool, str]]
    told: bool = False  # on_speech has run for it
    order: str | None = None
    previewed: bool = False
    judged: bool = False  # ahead.py has seen the words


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
        self.transcriber = transcriber
        self._on_order, self._on_state, self._hints = on_order, on_state, hints
        self._accept, self._preview, self._on_speech = accept, preview, on_speech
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
        self._microphone = threading.RLock()  # opening and closing take a while, and come from several threads
        self._on_dropped, self._on_trouble = on_dropped, on_trouble
        self._told = self._closed = False
        self._segmenter = Segmenter(early_ms=150 if early else 0)
        self._early: _Early | None = None
        self.last_ms = 0.0  # how long the last recognition took
        self._worker = ThreadPoolExecutor(1, thread_name_prefix="recognise")
        self._on_nothing = on_nothing
        self._begins = begins
        self._ahead = Ahead(self._hear_soon, preview, self._begin, ready, on_speech) if begins else None
        self._thread = threading.Thread(target=self._run, name="voice", daemon=True)

    def start(self) -> None:
        """Load the speech model. The microphone stays closed until `listen` or `talk`."""
        self.transcriber.prepare()
        self._thread.start()

    def listen(self, on: bool) -> None:
        """Open mode: start listening, or mute."""
        with self._microphone:
            if on:
                self._open()
            else:
                self._shut()
                self.drop()

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def use(self, device: Callable[[], int | None], *, listen: bool = False) -> None:
        """Change microphone. `device` runs while nothing is open, so it may look for new ones. It is opened when the
        one before was open, or with `listen`."""
        with self._microphone:
            listen = listen or self.is_open
            self._shut()
            try:
                self._device = device()
            finally:
                if listen:
                    self._open()

    def talk(self, down: bool) -> None:
        """The talk key went down or up. May take a while, and raises VoiceError when the microphone does not open."""
        with self._microphone:
            try:
                if down:
                    self._open()
                elif self._stream:
                    self._shut()
                    self._sound.put(_FLUSH)
            except VoiceError:
                self._on_state(False)
                raise
            self._on_state(down)

    def drop(self) -> None:
        """Forget all that was said so far, also what is being recognised now. Any thread, and quick."""
        with self._handing:
            self.generation += 1
            self._sound.put(self.generation)

    def cut_off(self) -> None:
        """The microphone went away: what was said so far is all there will be."""
        self._sound.put(_FLUSH)

    def close(self) -> None:
        self._closed = True
        with self._microphone:
            self._shut()
        self._sound.put(None)
        if self._thread.is_alive():
            self._thread.join(2)
        self._worker.shutdown(wait=False, cancel_futures=True)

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
                continue
            if isinstance(item, str):
                tail = self._segmenter.end()
                pieces = [] if tail is None or item == _DROP else [tail]
                if item == _DROP:
                    self._early = None
            else:
                pieces = self._segmenter.cut(item)
            finals = []
            for piece in pieces:
                if not piece.final:
                    self._try_early(piece)
                    continue
                finals.append(piece)
                try:
                    self._recognise(piece)
                except Exception:  # one bad piece must not end listening
                    log.exception("speech recognition failed")
                    self._failed()
            if not finals and not isinstance(item, str):
                try:
                    if (sooner := self._hurry()) is not None:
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
        if not self._told and not self._closed:
            self._told = True
            self._on_trouble("I could not turn your speech into text, because the speech model failed. Type your order, or start Groundjump again.")

    def _begin(self, order: str) -> bool:
        assert self._begins
        with self._handing:
            return not self._stale and self._begins(order)

    def _look_ahead(self, ahead: Ahead) -> None:
        if not self._segmenter.hearing:
            if self._held is None and ahead.over():
                self._on_nothing()  # else `_give` would have ended the sentence
            return
        early, before = self._early, self._order if self._held is not None else ""
        if early and not early.judged and early.piece.serial == self._segmenter.serial and early.result.done():
            early.judged = True
            if (heard := self._ready(early)) is not None:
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

    # ------------------------------------------------------------ recognise thread

    def _is_speech(self, sound: np.ndarray) -> bool:
        return self.transcriber.is_speech(sound)

    def _transcribe(self, sound: np.ndarray, hints: list[str]) -> str:
        started = time.perf_counter()
        try:
            return self.transcriber.transcribe(sound, hints)
        finally:
            self.last_ms = (time.perf_counter() - started) * 1000

    def _surely(self, sound: np.ndarray, hints: list[str]) -> str:
        """See "When recognition fails"."""
        again, fell = False, False
        while True:
            try:
                text = self._transcribe(sound, hints)
            except Exception:
                log.warning("speech recognition failed", exc_info=True)
                if again:
                    if not self.transcriber.fall_back():
                        raise
                    fell = True
                again = True
                continue
            self._told = False
            if fell:
                self._on_trouble(f"Speech recognition failed, so I now use another model: {self.transcriber.name}.")
            return text

    def _hear(self, sound: np.ndarray, hints: list[str]) -> tuple[bool, str]:
        if not self._is_speech(sound):
            return False, ""
        return True, self._transcribe(sound, hints)

    def _hear_soon(self, piece: Piece) -> Future[tuple[bool, str]]:
        return self._worker.submit(self._hear, piece.sound, self._hints())

    # ----------------------------------------------------------------- early tries

    def _try_early(self, piece: Piece) -> None:
        if self._early is not None and not self._early.result.done():
            return  # one job at a time, so tries never pile up
        if self.last_ms > SLOWEST_MS:
            self._early = None
            return
        hints = self._hints()
        self._early = _Early(piece, hints, self._worker.submit(self._hear, piece.sound, hints))

    def _ready(self, early: _Early) -> tuple[bool, str] | None:
        try:
            return early.result.result()
        except Exception:  # recognised again when the pause completes
            log.info("early speech recognition failed", exc_info=True)
            return None

    def _hurry(self) -> Piece | None:
        """End the pause sooner when the early result is a complete, known order. Never shows anything."""
        early = self._early
        if early is None or not early.result.done() or not self._segmenter.still(early.piece):
            return None
        heard = self._ready(early)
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
        elif self._held is None and self._patience(order) <= 0:
            need = SHORT_MS
        else:
            return None
        return self._segmenter.cut_now() if self._segmenter.quiet_ms >= need else None

    def _take_early(self, piece: Piece) -> tuple[bool, str, bool] | None:
        """(is speech, text, on_speech ran) from the early try, if it was made from this very sound."""
        early, self._early = self._early, None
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
        heard = self._ready(early)  # may still have to wait for the end of it
        return None if heard is None else (*heard, early.told)

    # --------------------------------------------------------------------- pieces

    def _recognise(self, piece: Piece) -> None:
        # Starts when the pause has ended, so the trace shows only what the user really waited for.
        started = time.perf_counter()
        sound = piece.sound
        early = self._take_early(piece)
        if early is not None:
            speech, text, told = early
            if not speech:
                return
            if not told:
                self._on_speech()
        else:
            if not self._worker.submit(self._is_speech, sound).result():
                return
            self._on_speech()
            text = self._worker.submit(self._surely, sound, self._hints()).result()
        if self._stale or not re.search(r"\w", text):
            return
        if self._held is not None and is_chatter(text):
            return  # breathing while they think is not the rest of the sentence
        if self._held is not None and (is_stop(text) or self._starts_over(text)):
            self._let_go(give=not is_stop(text) and not unfinished(self._order))
        before = self._order
        if self._held is not None:
            sound = np.concatenate([self._held, sound])
            whole = self._worker.submit(self._surely, sound, self._hints()).result()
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
