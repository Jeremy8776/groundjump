"""A first try of Muse Realtime Voice: one scripted session, timed.

    uv run --extra muse python -m groundjump.demo.muse_spike

What it does, in order:
1. A computer voice says "Groundjump, press new game". Whisper on this computer hears the name. Without
   the name no session is opened, so nothing is sent and nothing is paid.
2. That first order is carried out as today, from the words Whisper heard. The session opens meanwhile.
3. Muse says the result.
4. A second order, "press save", is spoken into the open session. This is the part that is timed against
   docs/speed.md: from the end of the words to the first action.
5. Muse says that result too. Then nobody speaks, and the session is closed after the idle time.

Nothing here uses the microphone, and the computer is a pretend one in memory: no window is read or
touched. The only sound that goes to Meta is the computer voice saying the second order, and silence.
A session costs $0.02 a minute, so one run is about one or two cents.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import time
from typing import Any

import numpy as np

from ..core.engine import Engine
from ..core.events import Events
from ..core.eyes import Eyes
from ..platform.mock import MockPlatform, button
from ..secrets import get_key
from ..voice.attention import addressed
from ..voice.base import VoiceError
from ..voice.muse import FRAME_BYTES, FRAME_MS, RATE, SILENCE, Idle, MuseSession, pcm24

NAME = "Groundjump"
WAKE = "groundjump press new game"
NEXT = "press save"
SIMPLE_MS, MODEL_MS = 60, 436  # docs/speed.md, 15/12/2026: order to first action, without and with a model
HEARD = "conversation.item.input_audio_transcription"


class Computer:
    """The real engine on a pretend computer with three buttons."""

    def __init__(self) -> None:
        self.platform = MockPlatform([button("New game"), button("Save"), button("Top left")], title="Test", app="test")
        self.result: dict[str, Any] = {}
        self.engine = Engine(self.platform, None, Events(self._on), eyes=Eyes(learn=False, closer=False))

    def _on(self, event: dict[str, Any]) -> None:
        if event["type"] == "finished":
            self.result = event

    async def order(self, text: str) -> tuple[float | None, str]:
        """(milliseconds to the first action, or None when there was none; what the engine said)."""
        self.result = {}
        self.engine.submit(text)
        await self.engine.wait()
        trace = self.engine.last_trace
        said = self.result.get("text") or ("done" if self.result.get("ok") else "that did not work")
        return (trace.marks.get("first_action") if trace else None), said


class Feed:
    """Sends sound at the speed of speech: 40 ms every 40 ms, and silence when there is nothing to say."""

    def __init__(self, session: MuseSession) -> None:
        self.session = session
        self._waiting = bytearray()
        self.ended_at = 0.0  # when the last of the words went out
        self.ended = asyncio.Event()

    def say(self, pcm: bytes) -> None:
        self.ended.clear()
        self._waiting += pcm

    async def run(self) -> None:
        due = time.perf_counter()
        with contextlib.suppress(Exception):  # the session closed under us
            while self.session.open_now:
                frame = bytes(self._waiting[:FRAME_BYTES])
                del self._waiting[:FRAME_BYTES]
                await self.session.audio(frame.ljust(FRAME_BYTES, b"\0") if frame else SILENCE)
                if frame and not self._waiting:
                    self.ended_at = time.perf_counter()
                    self.ended.set()
                due += FRAME_MS / 1000
                await asyncio.sleep(max(0.0, due - time.perf_counter()))


class Seen:
    """Every event of the session with the time it came in."""

    def __init__(self) -> None:
        self.events: list[tuple[float, str, dict[str, Any]]] = []
        self._new = asyncio.Event()

    async def follow(self, session: MuseSession) -> None:
        async for kind, fields in session.events():
            self.events.append((time.perf_counter(), kind, fields))
            if kind == "error":
                error = fields.get("error", {})
                print(f"  Muse reports a problem: {error.get('type', '')} {str(error.get('message', ''))[:200]}")
            self._new.set()

    def since(self, kind: str, after: float) -> list[tuple[float, dict[str, Any]]]:
        return [(at, fields) for at, found, fields in self.events if found == kind and at >= after]

    async def first(self, kind: str, after: float, within: float = 20.0) -> tuple[float, dict[str, Any]]:
        try:
            async with asyncio.timeout(within):
                while True:
                    if found := self.since(kind, after):
                        return found[0]
                    if ended := self.since("closed", after):
                        raise VoiceError(f"the session ended early ({ended[0][1].get('why', '')})")
                    self._new.clear()
                    await self._new.wait()
        except TimeoutError:
            raise VoiceError(f"Muse sent no {kind} within {within:.0f} s") from None


def spoken(text: str) -> np.ndarray:
    """A computer voice at 16 kHz, cut where the words end so that the end of the sound is the end of speech."""
    from .bench import computer_voice

    sound = computer_voice(text)
    loud = np.flatnonzero(np.abs(sound) > 0.01)
    return sound[: loud[-1] + 1] if len(loud) else sound


def _line(what: str, ms: float | None) -> None:
    print(f"  {what:<58} {'      -' if ms is None else f'{ms:7.0f} ms'}")


async def _reply(seen: Seen, asked: float, play: bool) -> None:
    """Waits for one spoken reply, and prints how long it took to begin."""
    began, _ = await seen.first("response.output_audio.delta", asked)
    _, said = await seen.first("response.output_audio_transcript.done", asked)
    ended, done = await seen.first("response.done", asked)
    sound = b"".join(fields["delta"] for _, fields in seen.since("response.output_audio.delta", asked))
    _line("result given to Muse -> first sound of the reply", (began - asked) * 1000)
    print(f'    Muse said: "{said.get("transcript", "")}"  ({len(sound) / 2 / RATE:.1f} s of sound, {done.get("status", "")})')
    if play and sound:
        import sounddevice as sd

        await asyncio.to_thread(lambda: (sd.play(np.frombuffer(sound, "<i2"), RATE), sd.wait()))


async def _talk(session: MuseSession, computer: Computer, first: tuple[str, str], sound: bytes, args: argparse.Namespace) -> None:
    seen, feed = Seen(), Feed(session)
    jobs = [asyncio.ensure_future(seen.follow(session)), asyncio.ensure_future(feed.run())]
    try:
        print("\nThe first order, said by Muse:")
        asked = time.perf_counter()
        await session.tell(f'The user asked: "{first[0]}". The backend says: {first[1]}. Tell the user in a few words.')
        await _reply(seen, asked, args.play)

        print(f'\nA second order, spoken into the open session: "{NEXT}"')
        began = time.perf_counter()
        feed.say(sound)
        await feed.ended.wait()
        end = feed.ended_at
        stopped, _ = await seen.first("input_audio_buffer.speech_stopped", began)
        committed, _ = await seen.first("input_audio_buffer.committed", began)
        handed, delegation = None, ""
        if args.replies:
            handed, fields = await seen.first("conversation.delegation.created", began)
            delegation = fields.get("delegation_id", "")
            parts = [fields for at, fields in seen.since(f"{HEARD}.delta", began) if at <= handed]
            text, ready = "".join(part.get("delta", "") for part in parts), handed
        else:
            ready, fields = await seen.first(f"{HEARD}.completed", began)
            text = fields.get("transcript", "")
        parts_at = [at for at, _ in seen.since(f"{HEARD}.delta", began) if at <= ready]
        act_ms, said = await computer.order(text)
        print(f'    Muse heard: "{text}". The pretend computer did: {computer.platform.done[1:] or "nothing"}')
        _line("end of the words -> Muse notices the end", (stopped - end) * 1000)
        _line(f"end of the words -> turn ended (pause set to {args.endpointing} ms)", (committed - end) * 1000)
        _line("end of the words -> last piece of the words", (parts_at[-1] - end) * 1000 if parts_at else None)
        if handed is None:
            _line("end of the words -> the complete words", (ready - end) * 1000)
        else:
            _line("end of the words -> order handed over by Muse", (handed - end) * 1000)
        _line("the engine: order -> first action (pretend computer)", act_ms)
        wait = (ready - end) * 1000
        print(f"\n  Time to first action through Muse: about {wait + SIMPLE_MS:.0f} ms for a simple order ({wait:.0f} + {SIMPLE_MS}),")
        print(f"  and about {wait + MODEL_MS:.0f} ms for one that needs the model ({wait:.0f} + {MODEL_MS}).")
        print(f"  Today, from the end of the words: 300 to 450 ms pause, then {SIMPLE_MS} or {MODEL_MS} ms. See docs/speed.md.")

        print("\nThe second order, said by Muse:")
        asked = time.perf_counter()
        if delegation:
            await session.result(delegation, said)
        else:
            await session.tell(f'The user asked: "{text}". The backend says: {said}. Tell the user in a few words.')
        await _reply(seen, asked, args.play)

        print(f"\nNobody speaks now. The session should close after {args.idle:.0f} s.")
        idle = Idle(args.idle)
        while not idle.due:
            if seen.since("input_audio_buffer.speech_started", time.perf_counter() - 0.3):
                idle.touch()
            await asyncio.sleep(0.25)
        await session.close()
        print("  closed: nothing was said.")
    finally:
        await session.close()
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


async def run(args: argparse.Namespace) -> int:
    from ..voice.whisper import WhisperTranscriber

    print("Muse Realtime Voice, a first try. A computer voice and a pretend computer: no microphone, and nothing on your screen is touched.")
    whisper = WhisperTranscriber()
    try:
        await asyncio.to_thread(whisper.prepare)
    except VoiceError as exc:
        print(f"  stopped: {exc}")
        return 1
    wake, following = await asyncio.to_thread(spoken, WAKE), await asyncio.to_thread(spoken, NEXT)
    computer = Computer()
    await computer.engine.start()
    try:
        print(f"\nThe name, heard on this computer by {whisper.name}:")
        started = time.perf_counter()
        heard = await asyncio.to_thread(whisper.transcribe, wake, [NAME])
        _line(f'end of the words -> text ("{heard}")', (time.perf_counter() - started) * 1000)
        order = addressed(heard, NAME)
        if not order:
            print("  The name was not heard, so no session is opened and nothing is sent.")
            return 1
        act_ms, said = await computer.order(order)
        _line(f'"{order}": order -> first action (pretend computer)', act_ms)

        started = time.perf_counter()
        try:
            session = await MuseSession.open(get_key("meta")[0], endpointing_ms=args.endpointing, replies=args.replies)
        except VoiceError as exc:
            print(f"\n  No Muse session: {exc}.\n  Local speech goes on as before, so nothing is lost.")
            return 1
        _line("the name is known -> the Muse session is open", (time.perf_counter() - started) * 1000)
        try:
            async with asyncio.timeout(args.idle + 120):  # whatever happens, the session does not stay open
                await _talk(session, computer, (order, said), pcm24(following), args)
        except VoiceError as exc:
            print(f"  stopped: {exc}")
        except TimeoutError:
            print("  stopped: it took too long.")
        finally:
            await session.close()
            print(f"\nThe session was connected for {session.seconds:.1f} s. That is about ${session.cost:.4f}.")
    finally:
        await computer.engine.close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="One scripted Muse Realtime Voice session, timed.")
    parser.add_argument("--idle", type=float, default=30.0, help="seconds without speech before the session is closed")
    parser.add_argument("--endpointing", type=int, default=400, help="the pause that ends a turn: 200, 400, 600, 800 or 1000 ms")
    parser.add_argument("--replies", action="store_true", help="let Muse answer by itself and hand the order over, instead of taking it from the words")
    parser.add_argument("--play", action="store_true", help="play what Muse says through the speakers")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
