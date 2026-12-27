"""Wires the parts together: platform, model, engine, overlay, keys, voice and terminal."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from collections.abc import Callable
from typing import Any

from . import naming, sound, textsize
from .commands.base import CommandRegistry
from .commands.mcp import McpProvider
from .commands.pins import Pins
from .config import HOME, Config, ConfigError
from .core import modes
from .core.engine import Engine, EngineConfig
from .core.events import Events
from .core.eyes import Eyes
from .core.latency import TraceLog, whereabouts
from .core.takeover import MouseWatch
from .itself import Itself
from .models.base import Model, ModelError
from .models.registry import create_model, pick_local_model
from .overlay.client import OverlayClient
from .platform.base import KeyHandlers, Platform
from .voice.base import VoiceError
from .voice.control import VoiceControl

log = logging.getLogger("groundjump")
ANSWER_SECONDS = 120.0  # how long --order waits for an answer when nobody can type one in the terminal
NOBODY = "It needed an answer, and nobody gave one. Start Groundjump without --order to answer it."


class Terminal:
    """Prints what happens. The overlay shows the same, so this stays short."""

    def __init__(self, config: Config) -> None:
        self.keys = config.keys

    def __call__(self, event: dict[str, Any]) -> None:
        kind, text = event["type"], event.get("text", "")
        if kind == "heard":
            print(f"  heard: {text}")
        elif kind == "say":
            print(f"  {text}")
        elif kind == "steer":
            print(f"  changing course: {text}")
        elif kind == "confirm":
            keys = " / ".join(key for key in (self.keys.approve, self.keys.deny) if key)
            print(f"  ? {event.get('full') or text}  (yes / no{f', or {keys}' if keys else ''})")
        elif kind == "question":
            print(f"  ? {text}")
        elif kind == "finished":
            print(f"  {text or 'Done.'}\n  {event['timing']}")


def _where(model: Model) -> str:
    if model.caps.remote is None:
        return "checking where it runs"
    return "not on this computer, screen text is sent to it" if model.caps.remote else "on this computer"


class App:
    def __init__(self, config: Config, platform: Platform) -> None:
        self.config = config
        self.platform = platform
        self.terminal = Terminal(config)
        self.events = Events(self.terminal)
        self.engine: Engine | None = None
        self.voice: VoiceControl | None = None
        self.itself: Itself | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._quit = asyncio.Event()
        self._bubble = False  # is there an overlay to show things?
        self._reading = False  # is the terminal read?
        self._patience: asyncio.TimerHandle | None = None  # with one order: how long a question may wait
        self._closers: list[Callable[[], None]] = []
        self._jobs: set[asyncio.Task[None]] = set()

    # -- other threads hand work to the event loop through these two

    def _soon(self, call: Callable[..., None], *args: Any) -> None:
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(call, *args)

    def _typed(self, text: str) -> None:
        self._soon(self._order, text)

    def _order(self, text: str) -> None:
        assert self.engine
        plain = naming.without(text, self.engine.called)
        if self.itself and self.itself(plain):  # before the engine, which takes anything as the answer to a question
            return
        if self.voice:
            if self.voice.command(text):
                return
            self.voice.typed()
        self.engine.submit(plain)

    def _typing(self, there: bool) -> None:
        """The command box was opened, its text has changed, or it was closed: a running task leaves the keyboard alone
        meanwhile. On the loop, so that an order from the box is there before the next step may go on."""
        if self.engine:
            self.engine.hold(there)

    def _aside(self, text: str) -> bool:
        """ "Can I call you Jarvis?" and "what is your name?", and the orders in itself.py for --order."""
        if self.itself and self.itself(text):
            return True
        name = naming.asked(text)
        if name is None:
            return False
        assert self.engine
        if not name:
            say = f"You call me {self.engine.called}. To change that, say: can I call you, and then a name."
        elif say := naming.problem(name):
            pass
        else:
            say = f'Yes. I am {name} from now on. Say "{name}" and then your order.'
            self.engine.called = name
            if self.voice:
                self.voice.rename(name)
            try:
                naming.remember(name)
            except ConfigError as exc:
                say += f" Only until you quit, though: {exc}."
        self.events.emit("say", text=say)
        return True

    async def run(self, order: str = "", *, interactive: bool = True) -> bool:
        """Runs until the user quits, or through one order. Returns whether that order worked."""
        self._loop = asyncio.get_running_loop()
        worked = True

        def remember(event: dict[str, Any]) -> None:
            nonlocal worked
            if event["type"] == "finished":
                worked = event["ok"]

        self.events.sinks.append(remember)
        try:
            await self._start()
            if order:
                assert self.engine
                if not interactive:
                    self.events.sinks.append(self._one_order)
                self.engine.submit(order)
                await self.engine.wait()
            if interactive:
                print("\nType an order and press Enter. It acts on the window behind this one. Type help for examples, quit to leave.")
                self._read_terminal(self._quit.set)
                await self._quit.wait()
        finally:
            await self._close()
        return worked

    async def _start(self) -> None:
        config = self.config
        self._bubble = config.overlay and self._start_overlay()
        model = await self._model()
        pins = Pins(HOME / "mcp-tools.json")
        commands = CommandRegistry([McpProvider(s.name, s.server, trusted=s.trusted, pins=pins) for s in config.mcp])
        self.engine = Engine(
            self.platform,
            model,
            self.events,
            commands=commands,
            config=EngineConfig(careful=config.pace == "careful", permissions=config.permissions),
            trace_log=TraceLog(HOME / "latency.jsonl" if config.log_latency else None),
            eyes=Eyes(HOME / "pointing.json"),
        )
        print(f"  permissions: {modes.described(config.permissions)}")
        self.engine.shown.visible = self._bubble
        if (size := textsize.remembered()) is not None:
            self.engine.shown.size = size
            self.events.emit("text_size", size=size)
        self.engine.shown.on_size = textsize.remember
        self.engine.called, self.engine.aside = config.voice.name, self._aside
        for problem in await self.engine.start():
            print(f"  note: {problem}")
        self._start_keys(config.voice.enabled)  # first: a key that does not work is blank afterwards
        self.voice = voice = self._make_voice()
        self.itself = Itself(self.engine, voice, config.keys, self._quit.set)
        if voice:
            voice.itself = self.itself
        if config.question_sound:
            self.events.sinks.append(sound.on_question)
        self._watch_mouse()
        if model:
            self._preparing = self._job(self._prepare_model(model))
        if voice:
            self._job(self._prepare_voice(voice))
        self.events.status("idle")
        if not self.platform.caps.tested:
            print(f"  note: the {self.platform.caps.name} backend has never been tested. Be careful.")

    def _start_overlay(self) -> bool:
        def changed(there: bool) -> None:  # on a thread of the overlay's
            self.platform.own_pids |= overlay.pids  # type: ignore[attr-defined]
            self._soon(self._overlay_changed, there)

        overlay = OverlayClient(self._typed, changed, lambda there: self._soon(self._typing, there))
        self._closers.append(overlay.close)
        ready = overlay.wait_ready()
        if ready:
            self.events.sinks.append(overlay)
            self.platform.without_overlay = overlay.left_out
        else:
            print(f"  note: the bubble did not start ({overlay.why()}), so status and questions are only shown here")
            overlay.close()  # one that is only late must not stay behind without anybody who talks to it
        self.platform.own_pids |= overlay.pids  # type: ignore[attr-defined]
        return ready

    def _overlay_changed(self, there: bool) -> None:
        self._bubble = there
        if self.engine:
            self.engine.shown.visible = there  # without it, drawing and larger text are not on offer

    async def _model(self) -> Model | None:
        config = self.config
        spec = config.model or await pick_local_model()
        if not spec:
            print("  note: no model. Simple orders work. Choose a model with: uv run groundjump model")
            return None
        model = create_model(
            spec, base_url=config.base_url, vision=config.vision, effort=config.effort,
            subscription=config.claude_subscription,
        )  # fmt: skip
        print(f"  model: {model.name} ({_where(model)})")
        return model

    async def _prepare_model(self, model: Model) -> None:
        assert self.engine
        unsure = model.caps.remote is None
        try:
            await self.engine.warm_up()
            print(f"  {model.name} is ready" + (f" ({_where(model)})" if unsure else ""))
        except ModelError as exc:
            print(f"  note: {exc}")

    # ----------------------------------------------------------------- keys

    def _start_keys(self, talk: bool) -> None:
        engine, keys = self.engine, self.config.keys
        assert engine
        hotkeys = self.platform.hotkeys()
        if hotkeys is None:
            keys.talk = ""
            return
        if not talk:
            keys.talk = ""
        if not self.config.overlay:
            keys.command_bar = ""
        handlers = KeyHandlers(
            stop=engine.stop,  # straight to the engine, not through the event loop
            talk=lambda down: self._soon(self.voice.key, down) if self.voice else None,
            command_bar=lambda: self._soon(self.events.emit, "command_bar"),
            approve=lambda: self._soon(engine.decide, True),
            deny=lambda: self._soon(engine.decide, False),
            busy=lambda: engine.busy and not engine.watching,  # Esc belongs to the app that the user works in then
        )
        for problem in hotkeys.start(keys, handlers):
            print(f"  note: {problem}")
        self._closers.append(hotkeys.close)
        self.events.emit("keys", keys=vars(keys))
        print(f"  stop: {keys.stop}, or Esc while it works")

    def _watch_mouse(self) -> None:
        engine = self.engine
        assert engine
        if not self.config.mouse_stops or self.platform.pointer() is None:
            return
        # straight to the engine, like the stop key
        watch = MouseWatch(self.platform.pointer, lambda: engine.working, lambda: engine.stop("You moved the mouse."))
        self._closers.append(watch.close)
        print("  moving the mouse also stops it")

    # ---------------------------------------------------------------- voice

    def _make_voice(self) -> VoiceControl | None:
        voice = self.config.voice
        if not voice.enabled:
            return None
        if voice.listen == "push" and not self.config.keys.talk:
            print("  note: no voice, because push to talk needs a talk key that works. Choose another talk under [keys] in the settings")
            return None
        from .voice.whisper import WhisperTranscriber

        assert self.engine
        whisper = WhisperTranscriber(voice.model, language=voice.language, device=voice.device)
        return VoiceControl(self.config, self.engine, self.events, self._soon, whisper)

    async def _prepare_voice(self, voice: VoiceControl) -> None:
        self._closers.append(voice.close)
        try:
            await voice.start()
        except VoiceError as exc:
            print(f"  note: no voice yet, {exc}")

    # ------------------------------------------------------------- terminal

    def _one_order(self, event: dict[str, Any]) -> None:
        """An event sink for --order, where nobody may be there to answer. Input that is not typed is never taken as
        an answer: it may belong to the script that started this."""
        assert self.engine and self._loop
        if self._patience and event["type"] in {"answered", "finished"}:
            self._patience.cancel()
        if event["type"] not in {"confirm", "question"}:
            return
        if sys.stdin and sys.stdin.isatty():
            if not self._reading:
                self._read_terminal(self.engine.stop)
        else:  # with the bubble, the keys and the command box can still answer
            self._patience = self._loop.call_later(ANSWER_SECONDS if self._bubble else 0, self.engine.stop, NOBODY)

    def _read_terminal(self, done: Callable[[], None]) -> None:
        self._reading = True

        def read() -> None:
            for line in sys.stdin:
                if line.strip().casefold() in {"quit", "exit"}:
                    break
                self._typed(line)
            self._soon(done)

        threading.Thread(target=read, name="terminal", daemon=True).start()

    def _job(self, work: Any) -> asyncio.Task[None]:
        job = asyncio.ensure_future(work)
        self._jobs.add(job)
        job.add_done_callback(self._jobs.discard)
        return job

    async def _close(self) -> None:
        for job in list(self._jobs):
            job.cancel()
        if self.engine:
            try:
                await self.engine.close()
            except Exception as exc:  # noqa: BLE001
                log.warning("could not close the engine: %s", whereabouts(exc))
        for close in reversed(self._closers):  # each of them, whatever happens to the others: one of them ends the overlay
            try:
                await asyncio.to_thread(close)
            except Exception as exc:  # noqa: BLE001
                log.warning("could not close %s: %s", getattr(close, "__qualname__", close), whereabouts(exc))
