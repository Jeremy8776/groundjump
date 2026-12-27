"""Orders about Groundjump itself, typed, spoken and in the command box: none of them reaches the app or the model."""

import asyncio
import subprocess
import sys
from types import SimpleNamespace

import pytest
from helpers import Rig, say

from groundjump import app as app_module
from groundjump import sound
from groundjump.app import App
from groundjump.config import Config
from groundjump.itself import LISTED, REMEMBERED, Itself, Session, asked
from groundjump.platform.base import PlatformError
from groundjump.voice.base import Transcriber
from groundjump.voice.control import VoiceControl


@pytest.mark.parametrize("text, what", [
    ("microphone off", "mic off"), ("Turn off the microphone.", "mic off"), ("stop listening", "mic off"), ("mic off", "mic off"),
    ("microphone on", "mic on"), ("start listening again", "mic on"),
    ("quit", "quit"), ("Exit.", "quit"), ("close Groundjump", "quit"), ("quit ground jump please", "quit"),
    ("help", "help"), ("can you help me?", "help"), ("What can I say?", "help"), ("what can you do", "help"),
    ("show that again", "again"), ("say that again please", "again"), ("what did you say?", "again"), ("show me the last answer", "again"), ("show your last message", "again"),
    ("what did you do?", "did"), ("What have you done so far?", "did"),
])  # fmt: skip
def test_the_whole_order_is_about_groundjump(text, what):
    assert asked(text, "Groundjump") == what


@pytest.mark.parametrize("text", [
    "help Andrew with the form", "help me write a mail", "press help", "quit Spotify", "close the window", "exit full screen", "close",
    "close the microphone settings", "turn off my microphone", "mute the microphone", "mute", "stop listening to this song",
    "microphone", "mic 2", "what did you do with my file", "what can I say to him", "repeat that", "do that again",
    "show me the last message", "show the last message", "show that again in Chrome", "stop", "microphone off and then quit",
])  # fmt: skip
def test_the_rest_is_for_the_app_in_front(text):
    assert asked(text, "Groundjump") == ""


def test_one_word_can_be_the_answer_to_a_question():
    assert [asked(text, "Bob", asking=True) for text in ("quit", "Exit.", "help")] == ["", "", ""]
    assert asked("quit Bob", "Bob", asking=True) == "quit" and asked("what can I say", "Bob", asking=True) == "help"


# ------------------------------------------------------------------ in the app


class Hears(Transcriber):
    def prepare(self): ...

    def transcribe(self, audio, hints):
        return ""


def wired(rig, monkeypatch, *, listen="", bubble=True) -> App:
    """An App whose parts are ready. The microphone only says that it would open."""
    monkeypatch.setattr("groundjump.voice.control.SILENT_SECONDS", 0)
    monkeypatch.setattr("groundjump.voice.listener.Listener.apply", lambda self: self.wanted)
    app = App(Config(), rig.platform)
    app.engine, app.events = rig.engine, rig.engine.events
    rig.engine.shown.visible, rig.engine.called = bubble, "Groundjump"
    if listen:
        app.config.voice.listen = listen
        app.voice = VoiceControl(app.config, rig.engine, app.events, lambda call, *args: call(*args), Hears())
        app.voice.ready, app.voice.on = True, listen == "open"
    app.itself = Itself(rig.engine, app.voice, app.config.keys, app._quit.set)
    if app.voice:
        app.voice.itself = app.itself
    rig.engine.aside = app._aside
    return app


def typed(app, text):
    app._order(text)


def spoken(app, text):
    app.voice._heard(text, 0.0)


SEND = [say({"do": "click", "id": 5}, {"do": "done", "text": "It is sent."})]


@pytest.mark.parametrize("give", [typed, spoken])
async def test_a_yes_or_no_stays_open_and_the_task_goes_on(monkeypatch, give):
    async with Rig(SEND) as rig:
        app = wired(rig, monkeypatch, listen="open")
        rig.engine.submit("send it off to Andrew")
        await rig.until_asked()
        for text in ("help", "what did you do", "show that again", "microphone off"):
            give(app, text)
            assert rig.engine.waiting_for == "confirm" and not rig.of("steer")
        rig.engine.submit("yes")
        assert (await rig.finish())["ok"] and rig.done
        assert len(rig.model.requests) == 1


@pytest.mark.parametrize("give", [typed, spoken])
async def test_a_question_stays_open_too(monkeypatch, give):
    async with Rig([say({"do": "ask", "text": "Which Andrew?"}), say({"do": "done"})]) as rig:
        app = wired(rig, monkeypatch, listen="open")
        rig.engine.submit("email Andrew")
        await rig.until_asked()
        give(app, "what can I say?")
        await asyncio.sleep(0)
        assert rig.engine.waiting_for == "question" and "for example" in rig.of("card")[-1]["text"]
        give(app, "Smith")
        await rig.finish()
        assert "Smith" in rig.model.requests[-1].user


@pytest.mark.parametrize("give", [typed, spoken])
async def test_quit_stops_the_task_first(monkeypatch, give):
    async with Rig(SEND) as rig:
        app = wired(rig, monkeypatch, listen="open")
        rig.engine.submit("send it off to Andrew")
        await rig.until_asked()
        give(app, "Groundjump, quit" if give is typed else "quit")
        assert (await rig.finish())["state"] == "stopped"
        assert app._quit.is_set() and rig.done == []


async def test_quit_from_the_command_box_ends_the_program(monkeypatch):
    async with Rig() as rig:
        app = wired(rig, monkeypatch)

        async def nothing():
            pass

        monkeypatch.setattr(app, "_start", nothing)
        monkeypatch.setattr(app, "_close", nothing)
        monkeypatch.setattr(app, "_read_terminal", lambda done: None)
        run = asyncio.create_task(app.run())
        await asyncio.sleep(0)
        app._typed("quit")
        await asyncio.wait_for(run, 2)


async def test_the_microphone_goes_off_by_voice_and_on_by_typing(monkeypatch):
    async with Rig() as rig:
        app = wired(rig, monkeypatch, listen="open")
        spoken(app, "microphone off")
        await rig.until(lambda: rig.of("voice"))
        assert rig.of("voice")[-1]["mode"] == "muted" and not app.voice.on
        assert "press F9 or type: mic on" in rig.of("say")[-1]["text"]
        typed(app, "microphone on")
        await rig.until(lambda: app.voice.on)
        app.voice.on = False  # ends its watch


async def test_the_microphone_when_it_is_not_open_anyway(monkeypatch):
    async with Rig() as rig:
        app = wired(rig, monkeypatch, listen="push")
        typed(app, "microphone off")
        assert "while you hold F9" in rig.of("say")[-1]["text"]
        app.voice.open_mic, app.voice.ready = True, False
        typed(app, "microphone off")
        assert "not ready" in rig.of("say")[-1]["text"]
    async with Rig() as rig:
        typed(wired(rig, monkeypatch), "microphone off")
        assert "Voice is off" in rig.of("say")[-1]["text"] and rig.model.requests == []


async def test_with_push_to_talk_the_bubble_knows_that_it_can_be_spoken_to(monkeypatch):
    monkeypatch.setattr("groundjump.voice.listener.Listener.start", lambda self: None)
    async with Rig() as rig:
        app = wired(rig, monkeypatch, listen="push")
        await app.voice.start()
        assert rig.of("voice")[-1]["mode"] == "push"


async def test_help_fits_how_you_talk_to_it(monkeypatch):
    async with Rig() as rig:
        app = wired(rig, monkeypatch, listen="open")
        rig.engine.called = "Bob"
        assert app.itself.help().startswith('Say "Bob" and then') and "microphone off" in app.itself.help()
        app.voice.on = False
        assert app.itself.help().startswith("Type")
        rig.engine.model = None
        assert "reply" not in app.itself.help() and "press Save" in app.itself.help()


async def test_the_last_answer_comes_back_and_not_the_small_talk(monkeypatch):
    async with Rig([say({"do": "done", "text": "It is 30 degrees."})]) as rig:
        app = wired(rig, monkeypatch)
        typed(app, "show that again")
        assert "not said anything" in rig.of("say")[-1]["text"]
        await rig.order("how warm is it")
        for kind, text in (("say", "Yes?"), ("ignored", "Not for me"), ("heard", "show that again")):
            app.events.emit(kind, text=text)
        app.events.emit("finished", ok=False, state="stopped", text="Stopped.", timing="")
        typed(app, "show that again")
        assert rig.of("card")[-1]["text"] == rig.of("say")[-1]["text"] == "It is 30 degrees."
        rig.engine.shown.visible = False
        cards = len(rig.of("card"))
        typed(app, "show that again")
        assert len(rig.of("card")) == cards and rig.of("say")[-1]["text"] == "It is 30 degrees."


async def test_what_it_did_never_has_the_typed_text_and_is_kept_nowhere(monkeypatch, tmp_path):
    steps = [say({"do": "set", "id": 1, "text": "hunter2"}, {"do": "click", "id": 7}, {"do": "done", "text": "Ready."})]
    async with Rig(steps) as rig:
        app = wired(rig, monkeypatch)
        typed(app, "what did you do")
        assert "not done anything" in rig.of("card")[-1]["text"]
        log = tmp_path / "latency.jsonl"
        rig.engine.trace_log.path = log
        await rig.order("put hunter2 in To and make it bold")
        typed(app, "what did you do?")
        assert rig.of("card")[-1]["text"].splitlines()[1:] == ["Type into To", "Press Bold"]
        assert "hunter2" not in rig.of("card")[-1]["text"]
        assert not log.exists() or "Press Bold" not in log.read_text(encoding="utf-8")


def test_the_list_of_steps_stays_short():
    session = Session()
    assert "not done anything" in session.told()

    def act(text):
        session({"type": "status", "state": "acting", "text": text})

    act("Press OK")
    act("Press OK")
    session({"type": "status", "state": "thinking", "text": "my own words", "yours": True})
    session({"type": "finished", "ok": False, "state": "stopped", "text": "Stopped."})
    session({"type": "finished", "ok": False, "state": "stopped", "text": "Stopped."})  # one without any step
    for _ in range(3):
        session({"type": "draw"})
    assert session.told().splitlines()[1:] == ["Press OK", "Press OK, then it was stopped", "Draw on the screen"]
    for n in range(REMEMBERED + 5):
        act(f"Press {n}")
    lines = session.told().splitlines()
    assert len(lines) == LISTED + 1 and f"after {REMEMBERED + 8 - LISTED} earlier" in lines[0] and len(session._steps) == REMEMBERED
    act("x" * 500)
    assert len(session.told().splitlines()[-1]) < 100


async def test_a_step_that_did_not_work_is_not_listed_as_done(monkeypatch):
    steps = [say({"do": "click", "id": 7}), say({"do": "click", "id": 6}), say({"do": "click", "id": 99}), say({"do": "done"})]
    async with Rig(steps) as rig:
        app = wired(rig, monkeypatch)
        click = rig.platform.click

        def fails(target, how, token):
            if target.name == "Attach":
                raise PlatformError("it hung")
            click(target, how, token)

        monkeypatch.setattr(rig.platform, "click", fails)
        await rig.order("make it bold and attach the thing")
        typed(app, "what did you do")
        # the last one was refused before it began, which says nothing about the one before it
        assert rig.of("card")[-1]["text"].splitlines()[1:] == ["Press Bold", "Press Attach, but that did not work"]
        assert [e["ok"] for e in rig.of("tried")][:3] == [True, False, False]


def test_only_the_last_press_of_several_failed():
    session = Session()
    for ok in (True, True, False):
        session({"type": "status", "state": "acting", "text": "Press OK"})
        session({"type": "tried", "ok": ok})
    session({"type": "tried", "ok": False})
    session({"type": "finished", "ok": False, "state": "error", "text": "It hung."})
    assert session.told().splitlines()[1:] == ["Press OK (2 times)", "Press OK, but that did not work"]


async def test_one_order_from_the_command_line_can_ask_for_help(monkeypatch):
    async with Rig() as rig:
        wired(rig, monkeypatch, bubble=False)
        rig.engine.submit("help")
        assert "for example" in rig.of("say")[-1]["text"] and rig.model.requests == []


async def test_a_pause_after_quit_waits_for_the_rest(monkeypatch):
    async with Rig() as rig:
        app = wired(rig, monkeypatch, listen="open")
        assert app.voice._patience("quit") > 2 > app.voice._patience("help") > 0


# ------------------------------------------------------------------ the sound


def test_the_sound_is_only_for_questions_and_never_in_the_way(monkeypatch):
    played = []
    monkeypatch.setattr(sound, "play", lambda: played.append(1))
    monkeypatch.setattr(sound.threading, "Thread", lambda target, **_: SimpleNamespace(start=target))
    for kind in ("confirm", "question", "say", "finished"):
        sound.on_question({"type": kind, "text": ""})
    assert played == [1, 1] and not Config().question_sound


@pytest.mark.parametrize("system, there, calls", [("darwin", True, 1), ("linux", True, 1), ("linux", False, 0), ("freebsd", True, 0)])
def test_the_sound_elsewhere(monkeypatch, system, there, calls):
    ran = []

    def run(command, **how):
        ran.append(command)
        raise subprocess.TimeoutExpired(command, how["timeout"])  # nobody notices

    monkeypatch.setattr(sound, "subprocess", SimpleNamespace(run=run, DEVNULL=subprocess.DEVNULL))
    monkeypatch.setattr(sound.shutil, "which", lambda name: name if there else None)
    monkeypatch.setattr(sound.sys, "platform", system)
    sound.play()
    assert len(ran) == calls


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_sound_on_windows(monkeypatch):
    import winsound

    played = []
    monkeypatch.setattr(winsound, "MessageBeep", played.append)
    sound.play()
    assert played == [winsound.MB_ICONASTERISK]


@pytest.mark.parametrize("wanted", [False, True])
async def test_the_sound_is_off_until_it_is_asked_for(monkeypatch, tmp_path, wanted):
    """Through the real start, with nothing that opens, listens or reads what belongs to the user."""
    monkeypatch.setattr(app_module, "HOME", tmp_path)
    monkeypatch.setattr(app_module.textsize, "remembered", lambda: None)
    async with Rig() as rig:
        config = Config(overlay=False, question_sound=wanted, log_latency=False)
        config.voice.enabled = False
        app = App(config, rig.platform)

        async def no_model():
            return None

        monkeypatch.setattr(app, "_model", no_model)
        monkeypatch.setattr(app, "_start_keys", lambda talk: None)
        await app._start()
        assert (sound.on_question in app.events.sinks) is wanted and app.itself
        await app._close()
