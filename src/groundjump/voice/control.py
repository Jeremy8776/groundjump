"""Connects the microphone to the engine: listening, muting, choosing a microphone.

Methods marked "loop" run on the event loop. The listener calls back on its own thread, and
`soon` brings those calls over. Saying nothing to `Attention` from a typed order matters: only
spoken tasks may be continued without the name.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import threading
import time
from collections.abc import Callable
from typing import Any

from ..config import Config
from ..core.answers import reply
from ..core.engine import Engine
from ..core.events import Events
from ..core.fastpath import is_stop, opens_an_order
from ..core.latency import Trace
from ..itself import CALLED, asked
from .attention import Attention, addressed
from .base import Transcriber, VoiceError
from .endings import A_MOMENT, goes_on, only_an_opening, patience
from .listener import Listener
from .microphones import listing, microphones, pick, remember

SILENT_SECONDS = 3.0
HELD_SECONDS = 1.0  # the talk key was down for so long that some sound must have come
LOST_SECONDS = 2.0  # without any sound, not even silence, the microphone is gone
GOES_ON_SECONDS = 6.0  # after an order, "using Markdown" still belongs to it for this long
_COMMAND = re.compile(r"^(?:mic|microphone)(?:\s+(?P<what>.+))?$", re.I)


class VoiceControl:
    def __init__(
        self, config: Config, engine: Engine, events: Events, soon: Callable[..., None], transcriber: Transcriber
    ) -> None:
        self.engine, self.events, self._soon = engine, events, soon
        self.talk_key = config.keys.talk
        self.open_mic = config.voice.listen == "open"
        self.attention = Attention(
            config.voice.name,
            on_wake=lambda: soon(self._say, CALLED),
            on_ignored=lambda text: soon(self._ignored, text),
        )
        self.microphone = config.voice.microphone  # a name, or "" for the system default
        self.itself: Callable[[str], bool] = lambda text: False  # takes orders about Groundjump, see itself.py
        self.ready = False
        self.on = False  # open mode: is it listening now?
        self._spoken = False  # did the running task come from speech?
        self._chosen = self.microphone  # the one to look for when the sound stops
        self._changing = asyncio.Lock()  # one change of the microphone at a time, in the order they were asked for
        self._pressed_at: float | None = None  # the talk key, once the microphone is open
        self._speaking = 0  # the thread on which spoken words are given to the engine right now
        self._watching: asyncio.Task[None] | None = None
        self._jobs: set[asyncio.Future[Any]] = set()
        self._begun = False  # a step of the sentence that is being said has been started
        self._last, self._last_at = "", 0.0  # the order that was spoken last, and when
        self.listener = Listener(
            transcriber,
            on_order=lambda text, ms: soon(self._heard, text, ms, self.listener.generation),
            on_state=lambda on: soon(self._talking, on),
            # Given noise and hints, Whisper writes out the hints: "Groundjump, New game, Send". With an
            # open microphone that would be an order nobody gave, so hints are for the talk key only.
            # Only the name is safe: written out for noise, it opens the short window and orders nothing.
            hints=(lambda: [self.attention.name] if transcriber.knows_names else []) if self.open_mic else engine.screen_names,
            accept=self._accept if self.open_mic else lambda text: text,
            preview=self._preview if self.open_mic else lambda text: text,
            # Reading the window now saves time later: recognition takes longer than reading.
            on_speech=(lambda: soon(engine.prewarm)) if self.open_mic else lambda: None,
            patience=self._patience,
            starts_over=self._starts_over,
            on_waiting=lambda order: soon(self._waiting, order),
            begins=self._begins,
            ready=lambda: not engine.busy and not engine.config.careful,
            on_nothing=lambda: soon(self._nothing),
            on_dropped=lambda: soon(self._dropped),
            on_trouble=lambda text: soon(self._say, text),
        )
        events.sinks.append(self._follow)
        engine.on_stop = self.drop

    async def start(self) -> None:
        """Raises VoiceError when there is no speech model."""
        await asyncio.to_thread(self.listener.start)
        self.ready, self.listener.wanted = True, self.open_mic  # from here on the user can mute, also during the search
        if self.microphone:
            try:
                await self._use(self.microphone)
            except VoiceError as exc:
                print(f"  note: {exc}. Using the system default. Type mic to choose another")
        if self.open_mic:
            await self._follow_wanted()
        else:
            print(f"  voice is ready: hold {self.talk_key} to talk")
            self._show_listening()

    def close(self) -> None:
        self.listener.close()

    def rename(self, name: str) -> None:
        """Loop. The new name counts from the next thing that is said."""
        self.attention.name = name
        if self.open_mic and self.ready:
            self._show_listening()

    # ----------------------------------------------------------- microphone

    def key(self, down: bool) -> None:
        """Loop. The talk key: mute in open mode, push to talk otherwise."""
        if not self.ready:
            if down:
                self.events.emit("say", text="The speech model is not ready yet.")
        elif not self.open_mic:
            if down:
                self.engine.prewarm()
            self.listener.wanted = down
            self._later(self._talk(down))
        elif down:
            self.switch(not self.on)

    def switch(self, on: bool) -> None:
        """Loop. Open mode: listen, or stop listening."""
        self._want(on)
        self._later(self._follow_wanted())

    def _want(self, on: bool) -> None:
        """Loop. At once, whatever another thread is doing with the microphone. What was said before a mute is dropped."""
        self.listener.wanted = on
        if not on:
            self.on = False
            self.listener.drop()

    def command(self, text: str) -> bool:
        """Loop. Handles a typed "mic", "mic 2", "mic default", "mic off" or "mic on"."""
        match = _COMMAND.match(text.strip())
        if not match:
            return False
        self._later(self._command((match["what"] or "").strip()))
        return True

    async def _command(self, what: str) -> None:
        try:
            if what.casefold() in {"on", "off"}:
                if self.open_mic and self.ready:
                    await self._listen(what.casefold() == "on")
                return
            if what:
                await self._use("" if what.casefold() == "default" else what)
                self._chosen = self.microphone
                await asyncio.to_thread(remember, self.microphone)
                self.events.emit("say", text=f"Microphone: {self.microphone or 'the system default'}")
                if self.open_mic and self.listener.wanted:  # it may not have been listening, because the one before did not open
                    await self._listen(True)
                return
            found = await asyncio.to_thread(microphones)
            self.events.emit("say", text="Microphones:\n" + listing(found, self.microphone) + "\nType mic and a number to change it.")
        except VoiceError as exc:
            self.events.emit("say", text=f"Microphone problem: {exc}")

    async def _use(self, wanted: str) -> None:
        """Looks for new microphones too. If `wanted` is not there or does not open, the old one stays."""
        async with self._changing:
            before = name = self.microphone
            problem: VoiceError | None = None

            def find(wanted: str = wanted) -> int | None:
                nonlocal problem, name
                found = microphones(refresh=True)
                try:
                    mic = pick(wanted, found) if wanted else None
                except VoiceError as exc:
                    problem = problem or exc  # device numbers may have changed, so look the old one up again
                    mic = next((m for m in found if m.name == before), None)
                name = mic.name if mic else ""
                return mic.device if mic else None

            def change() -> None:
                nonlocal problem
                try:
                    self.listener.use(find)
                except VoiceError as exc:
                    if name == before:
                        raise
                    problem = exc
                    with contextlib.suppress(VoiceError):
                        self.listener.use(lambda: find(before))

            await asyncio.to_thread(change)
            self.microphone = name
            if problem:
                raise problem

    async def _talk(self, down: bool) -> None:
        """Opening a microphone takes a while, so never on the event loop."""
        async with self._changing:
            pressed_at, self._pressed_at = self._pressed_at, None
            try:
                await asyncio.to_thread(self.listener.talk, down)
            except VoiceError as exc:
                self._say(f"{exc}. Type mic to choose another microphone.")
                return
            if down:
                self._pressed_at = time.monotonic() if self.listener.is_open else None
            elif pressed_at and time.monotonic() - pressed_at > HELD_SECONDS and not self.listener.receiving:
                self._say("No sound comes from this microphone. Type mic to choose another.")

    async def _listen(self, on: bool) -> None:
        self._want(on)
        await self._follow_wanted()

    async def _follow_wanted(self) -> None:
        """Open or close the microphone, as the user wants it by now."""
        opened = False
        try:
            opened = await asyncio.to_thread(self.listener.apply)
        except VoiceError as exc:
            self.events.emit("say", text=f"{exc}. Type mic to choose another microphone.")
        self.on = opened and self.listener.wanted  # it may have been muted meanwhile
        self._show_listening()
        if self.on:
            print(f'  listening on {self.microphone or "the default microphone"}. Say "{self.attention.name}" first')
            await asyncio.sleep(SILENT_SECONDS)
            if self.on and not self.listener.receiving:
                self.events.emit("say", text="No sound comes from this microphone. Type mic to choose another.")
            if self.on and (self._watching is None or self._watching.done()):
                self._watching = asyncio.ensure_future(self._watch())
        else:
            print("  the microphone is off")

    async def _watch(self) -> None:
        """Unplugging a microphone gives no error, only no more sound. Find another one, or the same one again."""
        told, me = False, asyncio.current_task()
        while self.on and self._watching is me:
            await asyncio.sleep(LOST_SECONDS / 2)
            if not self.on:
                return
            if not told and self.listener.is_open and not self.listener.receiving:
                continue  # silent since it was opened, which `_listen` has said. Opening it again would not help
            if time.monotonic() - self.listener.heard_at < LOST_SECONDS:
                if told:
                    self._say(f"I can hear you again, through {self.microphone or 'the default microphone'}.")
                    told = False
                continue
            if not told:
                self.listener.cut_off()
                self._say("The microphone stopped sending sound. I am looking for it.")
                told = True
            with contextlib.suppress(VoiceError):
                await self._use(self._chosen)
            with contextlib.suppress(VoiceError):  # it may not have been open any more
                await asyncio.to_thread(self.listener.apply)
            await asyncio.sleep(LOST_SECONDS)

    def _show_listening(self) -> None:
        """mode: "open", "muted", or "push" when it listens while the talk key is held."""
        mode = "push" if not self.open_mic else "open" if self.on else "muted"
        self.events.emit("voice", mode=mode, name=self.attention.name)

    # --------------------------------------------------------------- orders

    def typed(self) -> None:
        """Loop. A typed order came in, so talk in the room no longer belongs to this task."""
        self._spoken = False

    def _accept(self, text: str) -> str | None:
        if self._spoken and self.engine.busy and not self.engine.watching:  # "no, the other one" while it works needs no name
            self.attention.wake()
        waiting = self.engine.waiting_for
        return self.attention.order(text, confirming=waiting == "confirm", asking=waiting == "question")

    def _preview(self, text: str) -> str | None:
        """Voice thread. What `_accept` would give, without waking anything: for an early guess."""
        waiting = self.engine.waiting_for
        awake = self._spoken and self.engine.busy and not self.engine.watching
        return self.attention.peek(text, confirming=waiting == "confirm", asking=waiting == "question", awake=awake)

    def drop(self) -> None:
        """Forget what was said and has not run yet, for a stop from a key, the mouse or the command box. Any thread.

        A spoken "stop" comes through here as well, and drops nothing: the words before it are gone already, and the
        user may be saying the next order."""
        if self._speaking != threading.get_ident():
            self.listener.drop()

    def _dropped(self) -> None:
        if self.listener.wanted or not self.open_mic:  # muting shows by itself
            self._say("OK, I will not do that.")

    def _starts_over(self, text: str) -> bool:
        """After half a sentence: "Groundjump, ..." or "no, open Notepad" is a new order, not the rest of it."""
        corrected = re.match(r"(?:no|actually|sorry)\W+(\w+)", text.strip(), re.I)
        fresh = bool(corrected and opens_an_order(corrected[1].casefold()))
        return fresh or (self.open_mic and addressed(text, self.attention.name) is not None)

    def _patience(self, order: str) -> float:
        """Voice thread. An answer that was asked for is not a sentence of its own kind: "to", "the blue one"."""
        waiting = self.engine.waiting_for
        if is_stop(order) or (waiting == "confirm" and reply(order, self.attention.name) is not None):
            return 0.0
        if waiting == "question":
            return A_MOMENT
        if asked(order, self.attention.name) not in {"", "quit"}:  # "quit" may be the start of "quit Spotify"
            return A_MOMENT
        return patience(order, self.engine.knows(order))

    def _waiting(self, order: str) -> None:
        """Shows what was heard so far, so the user can see that it waits for the rest."""
        self.events.emit("hearing", text=f"{order.rstrip(' .,…')} ...")

    def _say(self, text: str) -> None:
        self.events.emit("say", text=text)

    def _ignored(self, text: str) -> None:
        """Only shown on screen for a moment, so the user can see why nothing happened."""
        self.events.emit("ignored", text=f'Not for me: "{text[:80]}". Say "{self.attention.name}" first.')

    def _begins(self, order: str) -> bool:
        """Voice thread. The words so far of a sentence that is still going on: start its first step if that is safe."""
        step = self.engine.could_begin(order)
        if step:
            self._soon(self._begin, step, self.listener.generation)
        return bool(step)

    def _begin(self, step: str, generation: int) -> None:
        if generation != self.listener.generation:
            return
        self._begun = self.engine.begin(step)
        if self._begun:
            self._spoken = True
            self._waiting(step)

    def _nothing(self) -> None:
        if self._begun:
            self._begun = False
            self.engine.nothing_more()

    def _heard(self, text: str, recognition_ms: float, generation: int | None = None) -> None:
        if generation is not None and generation != self.listener.generation:  # dropped on the way here
            self._nothing()
            self._dropped()
            return
        self._spoken = True
        begun, self._begun = self._begun, False
        self.events.emit("heard", text=text)
        if self.itself(text):
            if begun:
                self.engine.nothing_more()
            return
        if only_an_opening(text) and self.engine.waiting_for != "question":
            if begun:
                self.engine.nothing_more()
            self._say(CALLED)
            return
        now = time.monotonic()
        if self.engine.working and goes_on(text) and now < self._last_at + GOES_ON_SECONDS:
            text = f"{self._last.rstrip(' .,!?…')} {text}"  # a pause had cut the sentence after all
        self._last, self._last_at = text, now
        trace = Trace()
        trace.add("speech_recognition", recognition_ms)
        self._speaking = threading.get_ident()
        try:
            self.engine.submit(text, trace=trace, begun=begun)
        finally:
            self._speaking = 0

    def _follow(self, event: dict[str, Any]) -> None:
        """A spoken task asked something or ended, so the user may go on without the name."""
        if self._spoken and event["type"] in {"confirm", "question", "finished"}:
            self.attention.wake()

    def _talking(self, on: bool) -> None:
        if on:
            self.events.status("listening")
        elif not self.engine.busy:
            self.events.status("idle")

    def _later(self, work: Any) -> None:
        job = asyncio.ensure_future(work)
        self._jobs.add(job)  # a task that nobody holds may be thrown away before it has run
        job.add_done_callback(self._jobs.discard)
