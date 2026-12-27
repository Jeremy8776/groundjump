"""Microphones that do not open, stay silent or are slow, and the talk key."""

import asyncio
import time

import numpy as np
import pytest
from helpers import Rig
from test_parts import quiet, tone

from groundjump.config import Config
from groundjump.voice import control as control_module
from groundjump.voice.base import Transcriber, VoiceError
from groundjump.voice.control import VoiceControl
from groundjump.voice.listener import Listener
from groundjump.voice.microphones import Microphone

MICS = [Microphone(4, "Headset"), Microphone(7, "Webcam")]


class Silent(Transcriber):
    name = "silent"

    def prepare(self): ...

    def transcribe(self, audio, hints):
        return ""


class Hardware:
    """Pretend microphones: which are open, which refuse, and how long opening takes."""

    def __init__(self):
        self.opened, self.broken, self.slow = [], set(), 0.0

    def open(self, listener):
        if listener._stream is None:
            time.sleep(self.slow)
            if listener._device in self.broken:
                raise VoiceError("could not open the microphone: busy")
            listener.receiving, listener.heard_at = False, time.monotonic()
            listener._stream = type("Fake", (), {"stop": lambda s: time.sleep(self.slow), "close": lambda s: None})()
            self.opened.append(listener._device)


@pytest.fixture
def hardware(monkeypatch):
    made = Hardware()
    monkeypatch.setattr(Listener, "_open", lambda self: made.open(self))
    monkeypatch.setattr(control_module, "microphones", lambda refresh=False: MICS)
    monkeypatch.setattr(control_module, "SILENT_SECONDS", 0.02)
    monkeypatch.setattr(control_module, "LOST_SECONDS", 0.06)
    monkeypatch.setattr(control_module, "remember", lambda name: None)
    return made


def control(rig, microphone="", listen="open"):
    config = Config()
    config.voice.microphone, config.voice.listen = microphone, listen
    return VoiceControl(config, rig.engine, rig.engine.events, asyncio.get_running_loop().call_soon_threadsafe, Silent())


def said(rig):
    return [e["text"] for e in rig.of("say")]


async def test_choosing_another_after_one_did_not_open_listens_on_it(hardware):
    hardware.broken = {None}
    async with Rig() as rig:
        voice = control(rig)
        await voice.start()
        assert not voice.on and "Type mic to choose another" in said(rig)[-1]
        voice.command("mic 2")
        await rig.until(lambda: voice.on)
        assert hardware.opened == [7] and voice.listener.is_open and rig.of("voice")[-1]["mode"] == "open"
        await voice._listen(False)
        voice.close()


async def test_choosing_another_while_muted_does_not_open_it(hardware):
    async with Rig() as rig:
        voice = control(rig)
        await voice.start()
        await voice._listen(False)
        hardware.opened.clear()
        voice.command("mic 2")
        await rig.until(lambda: "Microphone: Webcam" in said(rig))
        await asyncio.sleep(0.05)
        assert hardware.opened == [] and not voice.on
        voice.close()


async def test_one_that_does_not_open_leaves_the_old_one_listening(hardware):
    hardware.broken = {7}
    async with Rig() as rig:
        voice = control(rig, "Headset")
        await voice.start()
        voice.command("mic 2")
        await rig.until(lambda: any("Microphone problem" in text for text in said(rig)))
        assert hardware.opened == [4, 4] and voice.microphone == "Headset" and voice.on and voice.listener.is_open
        await voice._listen(False)
        voice.close()


async def test_one_that_was_silent_at_first_is_watched_as_well(hardware):
    async with Rig() as rig:
        voice = control(rig)
        await voice.start()
        assert "No sound comes" in said(rig)[-1]
        await asyncio.sleep(0.2)
        assert hardware.opened == [None]  # it is open, so opening it again and again would not help
        voice.listener.feed(quiet(0.1))
        await rig.until(lambda: any("stopped sending sound" in text for text in said(rig)))
        await rig.until(lambda: len(hardware.opened) > 1)
        await voice._listen(False)
        voice.close()


# ---------------------------------------------------------- muted stays muted


@pytest.fixture
def slow_search(monkeypatch):
    """Looking for microphones takes a while, as on a real computer."""
    searching = []

    def look(refresh=False):
        searching.append(1)
        time.sleep(0.1)
        return MICS

    monkeypatch.setattr(control_module, "microphones", look)
    return searching


async def muted(rig, voice, hardware):
    """Mute with the key, wait until all has settled, and check what is open and what is shown."""
    hardware.opened.clear()
    voice.key(True)
    await asyncio.sleep(0.5)
    assert not voice.listener.is_open and not voice.on and rig.of("voice")[-1]["mode"] == "muted"


async def test_muting_while_a_lost_microphone_is_looked_for(hardware, slow_search):
    async with Rig() as rig:
        voice = control(rig)
        starting = asyncio.create_task(voice.start())
        await rig.until(lambda: voice.on)
        voice.listener.feed(quiet(0.1))
        await starting
        await rig.until(lambda: slow_search)
        await muted(rig, voice, hardware)
        assert hardware.opened == [] and "hear you again" not in " ".join(said(rig))
        voice.close()


async def test_muting_while_microphones_are_being_changed(hardware, slow_search):
    async with Rig() as rig:
        voice = control(rig)
        await voice.start()
        voice.command("mic 1")
        voice.command("mic 2")
        await rig.until(lambda: slow_search)
        await muted(rig, voice, hardware)
        assert hardware.opened == [] and voice.microphone == "Webcam"  # chosen, and not opened
        voice.switch(True)
        await rig.until(lambda: voice.on)
        assert hardware.opened == [7]
        await voice._listen(False)
        voice.close()


async def test_muting_while_the_microphone_is_opening(hardware):
    async with Rig() as rig:
        voice = control(rig)
        await voice.start()
        await voice._listen(False)
        hardware.slow = 0.1
        voice.switch(True)
        await asyncio.sleep(0.03)
        voice.switch(False)
        await asyncio.sleep(0.4)
        assert not voice.listener.is_open and not voice.on and rig.of("voice")[-1]["mode"] == "muted"
        voice.close()


async def test_unmuting_and_muting_at_once_never_opens_it(hardware, monkeypatch):
    async def at_once(work, *args):  # the thread is as quick as it can be
        return work(*args)

    monkeypatch.setattr(control_module.asyncio, "to_thread", at_once)
    async with Rig() as rig:
        voice = control(rig)
        await voice.start()
        await voice._listen(False)
        hardware.opened.clear()
        voice.switch(True)
        voice.switch(False)
        await asyncio.sleep(0.1)
        assert hardware.opened == [] and not voice.on
        voice.close()


async def test_nothing_opens_after_closing_or_when_the_key_is_up(hardware, slow_search):
    for listen in ("open", "push"):
        async with Rig() as rig:
            voice = control(rig, listen=listen)
            await voice.start()
            if listen == "push":
                voice.key(True)
                await rig.until(lambda voice=voice: voice.listener.is_open)
            slow_search.clear()
            voice.command("mic 2")
            await rig.until(lambda: slow_search)
            hardware.opened.clear()
            voice.key(False) if listen == "push" else await asyncio.to_thread(voice.close)
            await asyncio.sleep(0.3)
            assert hardware.opened == [] and not voice.listener.is_open, listen
            voice.close()


async def test_the_talk_key_never_holds_up_the_app_and_keeps_its_order(hardware):
    async with Rig() as rig:
        voice = control(rig, listen="push")
        await voice.start()
        hardware.slow = 0.1
        started = time.perf_counter()
        voice.key(True)
        voice.key(False)
        voice.key(True)
        assert time.perf_counter() - started < 0.05
        await rig.until(lambda: len(hardware.opened) == 2)
        await asyncio.sleep(0.05)
        assert voice.listener.is_open  # down, up, down: it ends down
        voice.close()


async def test_the_talk_key_says_when_the_microphone_does_not_open_or_stays_silent(hardware, monkeypatch):
    monkeypatch.setattr(control_module, "HELD_SECONDS", 0.05)
    async with Rig() as rig:
        voice = control(rig, listen="push")
        await voice.start()
        hardware.broken = {None}
        voice.key(True)
        await rig.until(lambda: said(rig))
        assert said(rig) == ["could not open the microphone: busy. Type mic to choose another microphone."]
        voice.key(False)
        hardware.broken = set()
        for sound in (None, tone(0.1)):
            voice.key(True)
            await rig.until(lambda: voice._pressed_at)
            if sound is not None:
                voice.listener.feed(sound.astype(np.float32))
            await asyncio.sleep(0.1)
            voice.key(False)
            await rig.until(lambda: not voice.listener.is_open)
            await asyncio.sleep(0.02)
        assert len(said(rig)) == 2 and "No sound comes" in said(rig)[1]
        voice.close()


async def test_muting_while_the_chosen_microphone_is_looked_for_at_the_start(hardware, slow_search):
    async with Rig() as rig:
        voice = control(rig, microphone=MICS[0].name)
        starting = asyncio.create_task(voice.start())
        await rig.until(lambda: slow_search)
        voice.switch(False)
        await starting
        await asyncio.sleep(0.1)
        assert not voice.listener.is_open and not voice.on and rig.of("voice")[-1]["mode"] == "muted"
        voice.close()
