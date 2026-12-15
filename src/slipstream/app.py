"""Wires the parts together: platform, model, engine, overlay, keys, voice and terminal."""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from collections.abc import Callable
from typing import Any

from .commands.base import CommandRegistry
from .commands.mcp import McpProvider
from .config import HOME, Config
from .core.engine import Engine, EngineConfig
from .core.events import Events
from .core.latency import Trace, TraceLog
from .models.base import Model, ModelError
from .models.registry import create_model, pick_local_model
from .overlay.client import OverlayClient
from .platform.base import KeyHandlers, Platform
from .voice.base import VoiceError

log = logging.getLogger("slipstream")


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
            print(f"  ? {text}  (yes / no, or {self.keys.approve} / {self.keys.deny})")
        elif kind == "question":
            print(f"  ? {text}")
        elif kind == "finished":
            print(f"  {text or 'Done.'}\n  {event['timing']}")


class App:
    def __init__(self, config: Config, platform: Platform) -> None:
        self.config = config
        self.platform = platform
        self.terminal = Terminal(config)
        self.events = Events(self.terminal)
        self.engine: Engine | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._quit = asyncio.Event()
        self._closers: list[Callable[[], None]] = []
        self._jobs: set[asyncio.Task[None]] = set()

    # -- other threads hand work to the event loop through these two

    def _soon(self, call: Callable[..., None], *args: Any) -> None:
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(call, *args)

    def _typed(self, text: str) -> None:
        assert self.engine
        self._soon(self.engine.submit, text)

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
                self.engine.submit(order)
                await self.engine.wait()
            if interactive:
                self._read_terminal()
                await self._quit.wait()
        finally:
            await self._close()
        return worked

    async def _start(self) -> None:
        config = self.config
        if config.overlay:
            self._start_overlay()
        model = await self._model()
        commands = CommandRegistry([McpProvider(s.name, s.server, trusted=s.trusted) for s in config.mcp])
        self.engine = Engine(
            self.platform,
            model,
            self.events,
            commands=commands,
            config=EngineConfig(careful=config.pace == "careful"),
            trace_log=TraceLog(HOME / "latency.jsonl" if config.log_latency else None),
        )
        for problem in await self.engine.start():
            print(f"  note: {problem}")
        voice = self._make_voice() if config.voice.enabled else None
        self._start_keys(voice)
        if model:
            self._preparing = self._job(self._prepare_model(model))
        if voice:
            self._job(self._prepare_voice(voice))
        self.events.status("idle")
        if not self.platform.caps.tested:
            print(f"  note: the {self.platform.caps.name} backend has never been tested. Be careful.")

    def _start_overlay(self) -> None:
        overlay = OverlayClient(self._typed)
        self._closers.append(overlay.close)
        if overlay.wait_ready():
            self.events.sinks.append(overlay)
        else:
            print("  note: the overlay did not start, so status is only shown here")
        self.platform.own_pids |= overlay.pids  # type: ignore[attr-defined]

    async def _model(self) -> Model | None:
        config = self.config
        spec = config.model or await pick_local_model()
        if not spec:
            print("  note: no model. Simple orders work. Choose a model with --model, see the README.")
            return None
        model = create_model(spec, base_url=config.base_url, vision=config.vision, effort=config.effort)
        where = "paid service, screen text is sent to it" if model.caps.paid else "local or your own server"
        print(f"  model: {model.name} ({where})")
        return model

    async def _prepare_model(self, model: Model) -> None:
        assert self.engine
        try:
            await self.engine.warm_up()
            print(f"  {model.name} is ready")
        except ModelError as exc:
            print(f"  note: {exc}")

    # ----------------------------------------------------------------- keys

    def _start_keys(self, voice: Any) -> None:
        engine, keys = self.engine, self.config.keys
        assert engine
        hotkeys = self.platform.hotkeys()
        if hotkeys is None:
            return
        if voice is None or self.config.voice.listen == "open":
            keys.talk = ""
        if not self.config.overlay:
            keys.command_bar = ""
        handlers = KeyHandlers(
            stop=engine.stop,  # straight to the engine, not through the event loop
            talk=lambda down: self._soon(self._talk, voice, down),
            command_bar=lambda: self._soon(self.events.emit, "command_bar"),
            approve=lambda: self._soon(engine.decide, True),
            deny=lambda: self._soon(engine.decide, False),
            busy=lambda: engine.busy,
        )
        for problem in hotkeys.start(keys, handlers):
            print(f"  note: {problem}")
        self._closers.append(hotkeys.close)
        self.events.emit("keys", keys=vars(keys))
        print(f"  stop: {keys.stop}, or Esc while it works")

    # ---------------------------------------------------------------- voice

    def _make_voice(self) -> Any:
        from .voice.listener import Listener
        from .voice.whisper import WhisperTranscriber

        voice, engine = self.config.voice, self.engine
        assert engine
        return Listener(
            WhisperTranscriber(voice.model, language=voice.language, device=voice.device),
            on_order=lambda text, ms: self._soon(self._heard, text, ms),
            on_state=lambda on: self._soon(self._listening, on),
            hints=engine.screen_names,
            open_mic_name=voice.name if voice.listen == "open" else "",
            device=voice.microphone or None,
        )

    async def _prepare_voice(self, voice: Any) -> None:
        try:
            await asyncio.to_thread(voice.start)
        except VoiceError as exc:
            print(f"  note: no voice yet, {exc}")
            return
        self._closers.append(voice.close)
        self._voice_ready = True
        if self.config.voice.listen == "open":
            print(f'  listening all the time. Start with "{self.config.voice.name}"')
        else:
            print(f"  voice is ready: hold {self.config.keys.talk} to talk")

    _voice_ready = False

    def _talk(self, voice: Any, down: bool) -> None:
        if not self._voice_ready:
            if down:
                self.events.emit("say", text="The speech model is not ready yet.")
            return
        if down:
            assert self.engine
            self.engine.prewarm()
        voice.talk(down)

    def _listening(self, on: bool) -> None:
        assert self.engine
        if on:
            self.events.status("listening")
        elif not self.engine.busy:
            self.events.status("idle")

    def _heard(self, text: str, recognition_ms: float) -> None:
        assert self.engine
        self.events.emit("heard", text=text)
        trace = Trace()
        trace.add("speech_recognition", recognition_ms)
        self.engine.submit(text, trace=trace)

    # ------------------------------------------------------------- terminal

    def _read_terminal(self) -> None:
        print("\nType an order and press Enter. It acts on the window behind this one. Type quit to leave.")

        def read() -> None:
            for line in sys.stdin:
                if line.strip().casefold() in {"quit", "exit"}:
                    break
                self._typed(line)
            self._soon(self._quit.set)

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
            await self.engine.close()
        for close in reversed(self._closers):
            await asyncio.to_thread(close)
