"""Orders about Groundjump itself: its microphone, leaving it, help, the last answer again, and what it did.

One table for all that is typed, spoken or written in the command box. None of it needs a model or touches an app.

Invariants:
- The whole order has to match. "Help Andrew with the form" and "quit Spotify" are for the app in front.
- A running task goes on and an open question stays open, except that quitting stops the task first.
- What it did is only kept in memory, and only as the captions the bubble has shown. Those name the button or the
  field, never the text that was typed into it.
"""

from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .core.fastpath import clean, normalise_words

if TYPE_CHECKING:
    from .core.engine import Engine
    from .platform.base import KeyBindings
    from .voice.control import VoiceControl

CALLED = "Yes?"  # what it says when only its name was called. Not worth showing again
REMEMBERED, LISTED, WIDEST = 200, 12, 90
_MIC = r"(?:the |your )?(?:mic|microphone)"  # "my microphone" is the one in the call
_TABLE = {
    "mic off": rf"{_MIC} off|(?:turn|switch) (?:off {_MIC}|{_MIC} off)|stop listening(?: to me)?|mute yourself",
    "mic on": rf"{_MIC} on|(?:turn|switch) (?:on {_MIC}|{_MIC} on)|start listening(?: again| to me)?|unmute yourself",
    "quit": r"quit|exit|(?:quit|exit|close) yourself",
    "help": r"help(?: me)?|i need help|what (?:else )?can i (?:say|ask you)(?: to you)?|what (?:else )?can you do(?: for me)?|"
            r"what are your (?:orders|commands)",
    "again": r"(?:show|say) (?:me )?(?:that|it) again|show (?:me )?(?:(?:the|your) last answer|your last message)(?: again)?|what did you (?:just )?say",
    "did": r"what (?:did you (?:just )?do|have you (?:just )?done(?: so far)?|have you been doing)|(?:show|tell) me what you (?:did|have done)",
}  # fmt: skip
_ORDERS = {what: re.compile(words) for what, words in _TABLE.items()}
_ANSWERS = {"quit", "exit", "help"}  # may well be the answer to "Which button?"
_SIMPLE = ("open Chrome and go to YouTube", "press Save", "scroll down")
_WITH_A_MODEL = ("reply that I will be there at five", "what does this page say about prices?")
_DRAWN = {"draw": "Draw on the screen", "mark": "Mark something on the screen", "label": "Point something out"}
_ENDED = {"stopped": ", then it was stopped", "error": ", then something went wrong"}


def asked(text: str, name: str = "", *, asking: bool = False) -> str:
    """Which of these orders this is, or "" for any other. `asking`: a question is open that takes any answer."""
    words = normalise_words(clean(text))
    if asking and words in _ANSWERS:
        return ""
    if name and re.fullmatch(rf"(?:quit|exit|close){re.escape(_joined(name))}", words.replace(" ", "")):
        return "quit"
    return next((what for what, order in _ORDERS.items() if order.fullmatch(words)), "")


def _joined(name: str) -> str:
    return normalise_words(name).replace(" ", "")  # speech recognition also writes "ground jump"


class Session:
    """An event sink that remembers the last thing it said and the steps it took."""

    def __init__(self) -> None:
        self.last = ""
        self._steps: deque[tuple[str, int]] = deque(maxlen=REMEMBERED)  # a caption, and how often in a row
        self._older = 0  # steps that are no longer remembered
        self._busy = False  # has the running task done something?
        self._open = False  # was the last step begun, and nothing said yet about how it went?

    def __call__(self, event: dict[str, Any]) -> None:
        kind, text = event["type"], event.get("text", "").strip()
        if kind == "status" and event["state"] == "acting" and text:
            self._step(text)
        elif kind in _DRAWN:
            if not self._steps or self._steps[-1][0] != _DRAWN[kind]:  # one drawing is many lines
                self._step(_DRAWN[kind])
        elif kind == "tried":  # also comes for a step that was refused before it began
            if self._open and not event["ok"]:
                self._busy = False  # what comes of the task says nothing more about this step
                self._add_to_last(", but that did not work")
            self._open = False
        elif kind == "finished":
            if self._busy and event["state"] in _ENDED:
                self._add_to_last(_ENDED[event["state"]])
            self._busy = self._open = False
        if kind in {"card", "say"} or (kind == "finished" and event["state"] != "stopped"):
            self.last = self.last if text in {"", CALLED, "Done."} else text

    def _step(self, caption: str) -> None:
        self._busy = self._open = True
        self._append(caption if len(caption) <= WIDEST else caption[:WIDEST] + "…")

    def _add_to_last(self, words: str) -> None:
        """About the last time only, when it did the same several times."""
        step, times = self._steps.pop()
        if times > 1:
            self._steps.append((step, times - 1))
        self._append(f"{step}{words}")

    def _append(self, caption: str) -> None:
        if self._steps and self._steps[-1][0] == caption:
            self._steps.append((caption, self._steps.pop()[1] + 1))
            return
        self._older += len(self._steps) == REMEMBERED
        self._steps.append((caption, 1))

    def told(self) -> str:
        if not self._steps:
            return "I have not done anything in your apps yet."
        older = self._older + max(len(self._steps) - LISTED, 0)
        lines = [f"{step}{f' ({times} times)' if times > 1 else ''}" for step, times in list(self._steps)[-LISTED:]]
        start = f"My last {LISTED} steps, after {older} earlier {'one' if older == 1 else 'ones'}:" if older else "My steps so far:"
        return "\n".join([start, *lines])


class Itself:
    """Carries these orders out. Called on the event loop."""

    def __init__(self, engine: Engine, voice: VoiceControl | None, keys: KeyBindings, leave: Callable[[], None]) -> None:
        self.engine, self.voice, self.keys, self._leave = engine, voice, keys, leave
        self.session = Session()
        engine.events.sinks.append(self.session)

    def __call__(self, text: str) -> bool:
        """True when this was one of them, and has been done."""
        what = asked(text, self.engine.called, asking=self.engine.waiting_for == "question")
        if what in {"mic off", "mic on"}:
            self._microphone(what == "mic on")
        elif what == "quit":
            self.engine.stop()
            self._leave()
        elif what == "help":
            self._show(self.help())
        elif what == "again":
            if self.session.last:
                self._show(self.session.last)
            else:
                self._say("I have not said anything yet.")
        elif what == "did":
            self._show(self.session.told())
        return bool(what)

    def _microphone(self, on: bool) -> None:
        voice, key = self.voice, self.keys.talk.upper()
        if voice is None:
            self._say("Voice is off. To talk to me, start Groundjump with --listen open.")
        elif not voice.open_mic:
            self._say(f"I only listen while you hold {key}.")
        elif not voice.ready:
            self._say("The speech model is not ready yet.")
        else:
            voice.switch(on)
            if not on:
                self._say(f"I have stopped listening. To talk to me again, {f'press {key} or ' if key else ''}type: mic on. "
                          "Other apps may still hear you.")  # fmt: skip

    def help(self) -> str:
        spoken = self.voice is not None and self.voice.on
        examples = (*_SIMPLE, *(_WITH_A_MODEL if self.engine.model else ()))
        start = f'Say "{self.engine.called}" and then, for example:' if spoken else "Type, for example:"
        own = f"stop, continue, what did you do, show that again, {'microphone off' if self.voice else 'help'}, quit"
        return "\n".join([start, *examples, "", f"About me: {own}"])

    def _show(self, text: str) -> None:
        if self.engine.shown.visible:
            self.engine.shown.card(text, None)
        self._say(text)  # for the terminal. The overlay leaves out what the card says already

    def _say(self, text: str) -> None:
        self.engine.events.emit("say", text=text)
