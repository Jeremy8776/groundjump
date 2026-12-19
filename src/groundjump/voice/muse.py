"""One Muse Realtime Voice session (Meta Model API): speech in, speech out, over a WebSocket.

Muse hears, takes turns and speaks. It never acts. What the user wants comes out as text, goes to the
engine like any typed order, and passes the same safety check. The result goes back in as text and
Muse says it.

Invariants:
- A session costs money for every second it is connected, silence included. So it is only opened
  after the name was heard on this computer, and `close` is always called.
- The key goes into the handshake and nowhere else: not into an error, a log or a printed line.
- While a session is open, the sound that is sent goes to Meta. Screen text never does.

Checked against https://dev.meta.ai/docs/muse-realtime-voice on 19/12/2026. All settings are in the
handshake and cannot change later.
"""

from __future__ import annotations

import asyncio
import base64
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any, Protocol

import numpy as np

from .base import SAMPLE_RATE, VoiceError

URL = "wss://api.meta.ai/v1/voice/realtime"
MODEL = "muse-realtime-voice-1.0"
RATE = 24_000  # 16-bit mono
FRAME_MS = 40
FRAME_BYTES = RATE * 2 * FRAME_MS // 1000
SILENCE = bytes(FRAME_BYTES)
PRICE_PER_MINUTE = 0.02  # US dollars, counted per second
ENDPOINTING_MS = (200, 400, 600, 800, 1000)
LONGEST_SECONDS = 60 * 60  # the server closes a session after this
HANDSHAKE_SECONDS = 15.0  # a server that does not answer the first frame is left

INSTRUCTIONS = (
    "You are the voice of Groundjump, a program that controls the user's computer for them. "
    "Speak in a few words, in plain British English. You cannot do anything on the computer yourself. "
    "Never say that something was done until the backend has said so."
)
DELEGATION = (
    "## Delegated Backend Capabilities\n\n"
    "The backend controls the user's computer. Hand over every request to do something on it, in the user's own words:\n"
    "- press buttons, tick boxes and choose from menus\n"
    "- type and change text\n"
    "- scroll, open apps and websites, move windows\n"
    "- stop or change what it is doing"
)


class Socket(Protocol):
    async def send(self, data: str) -> None: ...
    async def recv(self) -> str | bytes: ...
    async def close(self) -> None: ...
    def __aiter__(self) -> AsyncIterator[str | bytes]: ...


Connect = Callable[[str], Awaitable[Socket]]


def handshake(key: str, *, endpointing_ms: int = 400, voice: str = "", replies: bool = False) -> dict[str, Any]:
    """The first frame. Groundjump is the agent, so delegation is always CLIENT.

    `replies`: Muse answers each turn by itself, and hands orders over while it says so. Without it, Muse
    only speaks when asked, and orders are taken from what it heard."""
    if endpointing_ms not in ENDPOINTING_MS:
        raise VoiceError(f"the pause before Muse replies must be one of {ENDPOINTING_MS} ms, not {endpointing_ms}")
    sound = {"type": "audio/pcm", "rate": RATE}
    return {
        "model": MODEL,
        "authorization": {"access_token": key},
        "session": {
            "instructions": INSTRUCTIONS,
            "audio": {
                "input": {
                    "format": sound,
                    "turn_detection": {
                        "create_response": replies,
                        "vad_settings": {"type": "native_vad", "endpointing_delay_ms": endpointing_ms},
                    },
                },
                "output": {"format": sound, **({"voice": voice} if voice else {})},
            },
            "delegation": {"type": "CLIENT"},
            "delegation_instructions": DELEGATION,
        },
    }


def event(kind: str, **fields: Any) -> str:
    return json.dumps({"event_id": f"evt_{uuid.uuid4().hex}", "type": kind, "message": {"type": kind, **fields}})


def cost(seconds: float) -> float:
    """What a session of this length costs, in US dollars."""
    return seconds * PRICE_PER_MINUTE / 60


def pcm24(audio: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    """Mono float32 at `rate` (the microphone's 16 kHz) as the 16-bit 24 kHz sound that Muse takes."""
    if rate != RATE and len(audio):
        places = np.arange(round(len(audio) * RATE / rate)) * (rate / RATE)
        audio = np.interp(places, np.arange(len(audio)), audio)
    return (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()


async def _websocket(url: str) -> Socket:
    try:
        import websockets
    except ImportError as exc:
        raise VoiceError("Muse needs the websockets package. Run: uv sync --extra muse") from exc
    return await websockets.connect(url, open_timeout=15, max_size=None)  # type: ignore[return-value]


class Idle:
    """Has nothing happened for too long? A session that only waits is closed."""

    def __init__(self, limit_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        self.limit_s, self._clock = limit_s, clock
        self._since = clock()

    def touch(self) -> None:
        self._since = self._clock()

    @property
    def due(self) -> bool:
        return self._clock() - self._since >= self.limit_s


class MuseSession:
    def __init__(self, socket: Socket, settings: dict[str, Any], clock: Callable[[], float]) -> None:
        self._socket, self._clock = socket, clock
        self.settings = settings  # what the server says is in effect. It holds no key
        self._opened = clock()
        self._closed: float | None = None

    @classmethod
    async def open(
        cls,
        key: str,
        *,
        endpointing_ms: int = 400,
        voice: str = "",
        replies: bool = False,
        connect: Connect = _websocket,
        clock: Callable[[], float] = time.monotonic,
    ) -> MuseSession:
        """Raises VoiceError, in words that are safe to show, when no session can be had."""
        if not key:
            raise VoiceError("no key for Muse. Run: uv run groundjump key meta")
        first = handshake(key, endpointing_ms=endpointing_ms, voice=voice, replies=replies)
        try:
            socket = await connect(f"{URL}?session_id={uuid.uuid4()}")
        except VoiceError:
            raise
        except Exception as exc:  # noqa: BLE001  (no network, a refused connection, a timeout: all mean no session)
            raise VoiceError(f"could not reach Muse ({type(exc).__name__})") from None
        try:
            async with asyncio.timeout(HANDSHAKE_SECONDS):
                await socket.send(json.dumps(first))
                reply = json.loads(await socket.recv())
        except Exception as exc:  # noqa: BLE001
            await _shut(socket)
            raise VoiceError(f"Muse did not open a session ({type(exc).__name__})") from None
        except BaseException:  # stopped while it opened: the time is paid from the handshake on, so hang up
            await _shut(socket)
            raise
        if reply.get("type") != "session.created":
            await _shut(socket)
            raise VoiceError(f"Muse refused the session: {_problem(reply, key)}")
        return cls(socket, reply.get("message", {}), clock)

    @property
    def open_now(self) -> bool:
        return self._closed is None

    @property
    def seconds(self) -> float:
        """How long it has been connected, which is what is paid for."""
        return (self._clock() if self._closed is None else self._closed) - self._opened

    @property
    def cost(self) -> float:
        return cost(self.seconds)

    async def audio(self, pcm: bytes) -> None:
        """Send sound as it is recorded. Much faster than real time, and the server closes the session."""
        await self._socket.send(event("input_audio_buffer.append", audio=base64.b64encode(pcm).decode()))

    async def tell(self, text: str, *, speak: bool = True) -> None:
        """Something Muse should know, and say now when `speak`."""
        item = {"type": "instruction", "role": "developer", "content": [{"type": "input_text", "text": text}]}
        await self._socket.send(event("conversation.item.create", item=item))
        if speak:
            await self._socket.send(event("response.create"))

    async def result(self, delegation_id: str, text: str) -> None:
        """What the engine did with an order that Muse handed over. Muse then says it."""
        item = {
            "type": "commentary",
            "role": "delegation_output",
            "delegation_id": delegation_id,
            "content": [{"type": "input_text", "text": text}],
        }
        await self._socket.send(event("conversation.item.create", item=item))
        await self._socket.send(event("response.create"))

    async def hush(self) -> None:
        """Stop the reply that is being spoken."""
        await self._socket.send(event("response.cancel"))

    async def events(self) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        """(type, fields) for every server event, until the connection ends. Sound is in "delta", as bytes.

        When this ends for any reason, a frame that cannot be read included, the session is closed: one
        that nobody listens to would only cost money."""
        try:
            async for raw in self._socket:
                if isinstance(raw, bytes):
                    continue
                frame = json.loads(raw)
                kind, fields = frame.get("type", ""), frame.get("message", {})
                if kind == "response.output_audio.delta":
                    fields = {**fields, "delta": base64.b64decode(fields.get("delta", ""))}
                yield kind, fields
        except Exception as exc:  # noqa: BLE001  (the connection dropped: the session is over)
            yield "closed", {"why": type(exc).__name__}
        finally:
            await self.close()

    async def close(self) -> None:
        """Hangs up. Safe to call again, and it does not raise."""
        if self._closed is None:
            self._closed = self._clock()
            await _shut(self._socket)


async def _shut(socket: Socket) -> None:
    try:
        await socket.close()
    except Exception:  # noqa: BLE001  (it is gone either way)
        pass


def _problem(reply: dict[str, Any], key: str) -> str:
    error = reply.get("message", {}).get("error", {})
    if error.get("param") == "authorization.access_token":
        return "the key is missing, wrong, or may not use Muse Realtime Voice"
    text = str(error.get("message") or reply.get("type") or "no reason given")
    return text.replace(key, "(key)")[:200]
