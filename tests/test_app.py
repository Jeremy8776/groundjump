"""The parts wired together: an overlay that comes and goes, one order without anybody at the terminal, and leaving."""

import asyncio
import sys
import time
from types import SimpleNamespace

import pytest
from helpers import Rig, say

from groundjump import app as app_module
from groundjump.app import App
from groundjump.config import Config


def wired(rig, monkeypatch, *, bubble=False) -> App:
    """An App with a ready engine. Nothing is started and nothing of the user's is read."""
    app = App(Config(), rig.platform)
    app.engine, app.events, app._bubble = rig.engine, rig.engine.events, bubble
    app.events.sinks.append(app.terminal)

    async def nothing():
        pass

    monkeypatch.setattr(app, "_start", nothing)
    monkeypatch.setattr(app, "_close", nothing)
    return app


def typing(monkeypatch, *lines, terminal=True):
    """What is typed. After that, the terminal stays open and nobody types, as in life."""
    def read():
        yield from lines
        time.sleep(5)

    stdin = read()
    monkeypatch.setattr(sys, "stdin", type("Stdin", (), {"isatty": lambda self: terminal, "__iter__": lambda self: stdin})())


ASKS = [say({"do": "ask", "text": "Which Andrew?"}), say({"do": "done", "text": "It is for Smith."})]


async def test_one_order_can_be_answered_in_the_terminal(monkeypatch, capsys):
    typing(monkeypatch, "Smith\n")
    async with Rig(ASKS) as rig:
        app = wired(rig, monkeypatch)
        assert await asyncio.wait_for(app.run("email Andrew", interactive=False), 4)
        assert "Smith" in rig.model.requests[-1].user
    assert "? Which Andrew?" in capsys.readouterr().out


async def test_one_order_ends_when_nobody_can_answer(monkeypatch):
    typing(monkeypatch, "yes\n", terminal=False)  # lines for the script that started it, not for the question
    async with Rig([say({"do": "click", "id": 5})]) as rig:
        app = wired(rig, monkeypatch)
        assert not await asyncio.wait_for(app.run("send it off to Andrew", interactive=False), 4)
        assert "nobody gave one" in rig.of("finished")[-1]["text"] and rig.done == []


async def test_with_the_bubble_there_is_time_for_the_keys(monkeypatch):
    typing(monkeypatch, terminal=False)
    monkeypatch.setattr(app_module, "ANSWER_SECONDS", 0.3)
    async with Rig([say({"do": "click", "id": 5}, {"do": "done"}), *ASKS]) as rig:
        app = wired(rig, monkeypatch, bubble=True)
        run = asyncio.create_task(app.run("send it off to Andrew", interactive=False))
        await rig.until_asked()
        rig.engine.decide(True)
        assert await asyncio.wait_for(run, 4) and rig.done
        assert not await asyncio.wait_for(app.run("email Andrew", interactive=False), 4)


async def test_quit_also_ends_one_order(monkeypatch):
    typing(monkeypatch, "quit\n")
    async with Rig(ASKS) as rig:
        app = wired(rig, monkeypatch)
        assert not await asyncio.wait_for(app.run("email Andrew", interactive=False), 4)


async def test_without_the_bubble_nothing_is_offered_that_needs_it():
    async with Rig() as rig:
        app = App(Config(), rig.platform)
        app.engine = rig.engine
        app._overlay_changed(False)
        assert not rig.engine.shown.can_draw and not rig.engine.shown.order("make your text bigger")
        app._overlay_changed(True)
        assert rig.engine.shown.order("make your text bigger")


class _Overlay:
    def __init__(self, on_text, on_change, on_bar):
        self.pids, self.closed, self.on_change, self.on_bar = {1}, 0, on_change, on_bar
        _Overlay.last = self

    def wait_ready(self):
        return self.up

    def why(self):
        return "no answer"

    def close(self):
        self.closed += 1

    def left_out(self):
        pass


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(app_module, "OverlayClient", _Overlay)
    platform = SimpleNamespace(own_pids={7}, without_overlay=None)
    return App(Config(), platform)


async def test_an_overlay_that_is_late_is_closed_and_not_left_behind(app, monkeypatch, capsys):
    monkeypatch.setattr(_Overlay, "up", False, raising=False)
    assert not app._start_overlay()
    assert _Overlay.last.closed and _Overlay.last not in app.events.sinks and "(no answer)" in capsys.readouterr().out


async def test_the_windows_of_a_new_overlay_are_our_own_too(app, monkeypatch):
    monkeypatch.setattr(_Overlay, "up", True, raising=False)
    app._loop = asyncio.get_running_loop()
    assert app._start_overlay()
    _Overlay.last.pids.add(2)
    _Overlay.last.on_change(True)
    assert app.platform.own_pids == {1, 2, 7}
    _Overlay.last.on_change(False)
    await asyncio.sleep(0)
    assert not app._bubble


async def test_the_app_knows_when_the_command_box_is_open(app, monkeypatch):
    monkeypatch.setattr(_Overlay, "up", True, raising=False)
    app._loop = asyncio.get_running_loop()
    app._start_overlay()
    for there in (True, False):
        _Overlay.last.on_bar(there)
        await asyncio.sleep(0)
        assert app.typing is there


async def test_leaving_closes_everything_whatever_fails(caplog):
    closed = []

    def broken():
        raise OSError("gone")

    async def broken_engine():
        raise RuntimeError("secret")

    app = App(Config(), None)
    app.engine = SimpleNamespace(close=broken_engine)
    app._closers = [lambda: closed.append("overlay"), broken, lambda: closed.append("keys")]
    await app._close()
    assert closed == ["keys", "overlay"]
    assert "OSError" in caplog.text and "RuntimeError" in caplog.text and "secret" not in caplog.text
