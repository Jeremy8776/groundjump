"""The Muse session against a pretend server: what is sent, what is paid, and what an error may say."""

import asyncio
import base64
import json

import numpy as np
import pytest

from groundjump.voice import muse
from groundjump.voice.base import VoiceError
from groundjump.voice.muse import Idle, MuseSession, cost, handshake, pcm24

KEY = "test-key-not-real"


class Server:
    """Answers the handshake with `first`, then plays `frames`."""

    def __init__(self, first: dict | None = None, frames: list = ()) -> None:
        self.first = {"type": "session.created", "message": {"type": "session.created"}} if first is None else first
        self.frames, self.sent, self.closed, self.url = list(frames), [], 0, ""

    async def __call__(self, url: str) -> "Server":
        self.url = url
        return self

    async def send(self, data: str) -> None:
        self.sent.append(json.loads(data))

    async def recv(self) -> str:
        return json.dumps(self.first)

    async def close(self) -> None:
        self.closed += 1

    async def __aiter__(self):
        for frame in self.frames:
            if isinstance(frame, Exception):
                raise frame
            yield frame if isinstance(frame, bytes) else json.dumps(frame)


class Clock:
    now = 100.0

    def __call__(self) -> float:
        return self.now


def test_the_handshake_makes_groundjump_the_agent_and_muse_wait_to_be_asked():
    first = handshake(KEY)
    session = first["session"]
    assert first["model"] == "muse-realtime-voice-1.0" and first["authorization"] == {"access_token": KEY}
    assert session["delegation"] == {"type": "CLIENT"}
    turns = session["audio"]["input"]["turn_detection"]
    assert turns == {"create_response": False, "vad_settings": {"type": "native_vad", "endpointing_delay_ms": 400}}
    assert "voice" not in session["audio"]["output"]
    assert handshake(KEY, voice="rain")["session"]["audio"]["output"]["voice"] == "rain"


def test_a_pause_the_server_does_not_take_is_refused_before_anything_is_sent():
    with pytest.raises(VoiceError):
        handshake(KEY, endpointing_ms=300)


def test_what_a_session_costs():
    assert cost(60) == pytest.approx(0.02)
    assert cost(30) == pytest.approx(0.01)
    assert cost(3600) == pytest.approx(1.20)


def test_microphone_sound_becomes_24_khz_16_bit():
    second = np.full(16_000, 0.5, np.float32)
    assert len(pcm24(second)) == 24_000 * 2
    assert np.frombuffer(pcm24(np.array([2.0, -2.0], np.float32), rate=24_000), "<i2").tolist() == [32767, -32767]
    assert pcm24(np.zeros(0, np.float32)) == b""


async def test_without_a_key_nothing_is_connected():
    server = Server()
    with pytest.raises(VoiceError, match="groundjump key meta"):
        await MuseSession.open("", connect=server)
    assert server.url == "" and server.sent == []


async def test_the_key_goes_in_the_first_frame_and_not_in_the_address():
    server = Server()
    session = await MuseSession.open(KEY, connect=server)
    assert server.url.startswith(f"{muse.URL}?session_id=") and KEY not in server.url
    assert server.sent[0]["authorization"]["access_token"] == KEY and len(server.sent) == 1
    await session.close()


async def test_a_refused_key_closes_the_socket_and_the_reason_never_holds_the_key():
    wrong = {"type": "error", "message": {"error": {"param": "authorization.access_token", "message": f"bad {KEY}"}}}
    other = {"type": "error", "message": {"error": {"message": f"model not allowed for {KEY}"}}}
    for refusal, words in ((wrong, "wrong"), (other, "model not allowed")):
        server = Server(refusal)
        with pytest.raises(VoiceError, match=words) as caught:
            await MuseSession.open(KEY, connect=server)
        assert KEY not in str(caught.value) and server.closed == 1


async def test_no_network_is_a_plain_reason_without_the_key():
    async def offline(url: str):
        raise OSError(f"cannot reach {url} with {KEY}")

    with pytest.raises(VoiceError) as caught:
        await MuseSession.open(KEY, connect=offline)
    assert "OSError" in str(caught.value) and KEY not in str(caught.value)
    assert caught.value.__cause__ is None  # nothing of the original error travels with it


async def test_sound_a_result_and_a_remark_are_sent_in_the_envelope():
    server = Server()
    session = await MuseSession.open(KEY, connect=server)
    await session.audio(b"\x01\x02")
    await session.result("dlg_1", "Pressed Save.")
    await session.tell("The user is called Jeremy.", speak=False)
    await session.hush()
    sound, item, reply, remark, hush = server.sent[1:]
    assert sound["type"] == sound["message"]["type"] == "input_audio_buffer.append" and sound["event_id"]
    assert base64.b64decode(sound["message"]["audio"]) == b"\x01\x02"
    assert item["message"]["item"] == {
        "type": "commentary", "role": "delegation_output", "delegation_id": "dlg_1",
        "content": [{"type": "input_text", "text": "Pressed Save."}],
    }  # fmt: skip
    assert reply["type"] == "response.create"
    assert remark["message"]["item"]["role"] == "developer" and hush["type"] == "response.cancel"


async def test_events_come_out_as_type_and_fields_with_sound_as_bytes():
    frames = [
        {"type": "response.output_audio.delta", "message": {"delta": base64.b64encode(b"abc").decode()}},
        b"ignored",
        {"type": "something.new", "message": {"x": 1}},
        ConnectionError("gone"),
    ]
    session = await MuseSession.open(KEY, connect=Server(frames=frames))
    got = [found async for found in session.events()]
    assert got == [
        ("response.output_audio.delta", {"delta": b"abc"}),
        ("something.new", {"x": 1}),
        ("closed", {"why": "ConnectionError"}),
    ]
    assert not session.open_now


async def test_a_session_nobody_can_read_any_more_is_hung_up():
    for last in (b"skipped", ConnectionError("gone")):
        server = Server(frames=[{"type": "ok"}, last])
        session = await MuseSession.open(KEY, connect=server)
        kinds = [kind async for kind, _ in session.events()]
        assert kinds[0] == "ok" and server.closed == 1 and not session.open_now


async def test_a_server_that_never_answers_the_handshake_is_left(monkeypatch):
    class Silent(Server):
        async def recv(self) -> str:
            await asyncio.sleep(60)
            return ""

    monkeypatch.setattr(muse, "HANDSHAKE_SECONDS", 0.01)
    server = Silent()
    with pytest.raises(VoiceError, match="did not open"):
        await MuseSession.open(KEY, connect=server)
    assert server.closed == 1


async def test_stopping_while_the_session_opens_hangs_up():
    class Slow(Server):
        async def recv(self) -> str:
            await asyncio.sleep(60)
            return ""

    server = Slow()
    opening = asyncio.ensure_future(MuseSession.open(KEY, connect=server))
    await asyncio.sleep(0.01)
    opening.cancel()
    with pytest.raises(asyncio.CancelledError):
        await opening
    assert server.closed == 1


def test_only_the_name_that_says_meta_is_read_as_its_key():
    from groundjump.secrets import ENV_NAMES

    assert ENV_NAMES["meta"] == ("META_MODEL_API_KEY",)


async def test_time_and_cost_stop_when_the_session_is_closed():
    clock, server = Clock(), Server()
    session = await MuseSession.open(KEY, connect=server, clock=clock)
    clock.now += 90
    assert session.seconds == 90 and session.cost == pytest.approx(0.03) and session.open_now
    await session.close()
    await session.close()
    clock.now += 500
    assert session.seconds == 90 and server.closed == 1 and not session.open_now


def test_idle_is_due_after_the_limit_and_speech_starts_it_again():
    clock = Clock()
    idle = Idle(30, clock)
    clock.now += 29
    assert not idle.due
    idle.touch()
    clock.now += 29
    assert not idle.due
    clock.now += 1
    assert idle.due
