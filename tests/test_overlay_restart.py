"""The overlay process ends by itself. Real processes, but small ones that open no window."""

import json
import subprocess
import sys
import threading
import time

import pytest

from groundjump.overlay import client as overlay_client
from groundjump.overlay import problems
from groundjump.overlay.client import OverlayClient

READY = 'import json, os, sys\nprint(json.dumps({"type": "ready", "pid": os.getpid()}), flush=True)\n'
STAYS = READY + 'for line in sys.stdin: print(json.dumps({"type": "text", "text": line}), flush=True)\n'  # tells what it was told
CRASHES = READY + 'sys.stdin.readline()\nraise ValueError("what was on the screen")\n'
NEVER_STARTS = "import nothing_like_this\n"
HANGS = "import time\ntime.sleep(60)\n"


@pytest.fixture
def start(monkeypatch, tmp_path):
    """Starts a client whose first process runs the first program, and so on."""
    monkeypatch.setattr(problems, "PLACE", tmp_path / "overlay-problems.txt")
    popen, clients, started = subprocess.Popen, [], []

    def made(*programs):
        left = iter(programs)

        def fake(command, **how):
            started.append(popen([sys.executable, "-c", next(left)], **how))
            return started[-1]

        monkeypatch.setattr(overlay_client.subprocess, "Popen", fake)
        heard, changes = [], []
        client = OverlayClient(lambda text: heard.append(json.loads(text)), changes.append)
        client.heard, client.changes, client.started = heard, changes, started
        clients.append(client)
        return client

    yield made
    for client in clients:
        client.close()
    assert all(process.poll() is not None for process in started)  # none is left behind


def until(test, seconds=10):
    end = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < end
        time.sleep(0.01)


def test_it_starts_again_once_and_an_open_question_shows_again(start, capsys):
    client = start(CRASHES, STAYS)
    assert client.wait_ready()
    first = set(client.pids)
    for event in (
        {"type": "keys", "keys": {"approve": "ctrl+alt+y"}}, {"type": "voice", "mode": "open", "name": "Bob"},
        {"type": "text_size", "size": 5}, {"type": "status", "state": "confirm", "text": "Press Send?"},
    ):  # fmt: skip
        client(event)
    until(lambda: client.changes)
    assert client.changes == [True] and client.pids > first
    until(lambda: len(client.heard) == 4)
    assert {event["type"]: event for event in client.heard}["status"]["text"] == "Press Send?"
    assert {event["type"] for event in client.heard} == {"keys", "voice", "text_size", "status"}
    client({"type": "say", "text": "Done."})
    until(lambda: client.heard[-1] == {"type": "say", "text": "Done."})
    assert "I started it again" in capsys.readouterr().out


def test_the_reason_is_kept_without_what_was_on_the_screen(start):
    client = start(CRASHES, STAYS)
    assert client.wait_ready()
    client({"type": "status", "state": "idle", "text": "secret"})
    until(lambda: client.changes)
    assert "ValueError at <string>:4" in problems.latest() and "screen" not in problems.latest()
    until(lambda: client.heard)
    assert client.heard[0]["text"] == ""  # the last answer has been read, so it does not come back


@pytest.mark.parametrize("second", [CRASHES, NEVER_STARTS, HANGS])
def test_it_does_not_try_for_ever(start, capsys, monkeypatch, second):
    monkeypatch.setattr(OverlayClient.wait_ready, "__defaults__", (2.0,))
    client = start(CRASHES, second)
    assert client.wait_ready(10)
    client({"type": "status", "state": "idle", "text": ""})
    until(lambda: client.changes and client.changes[-1] is False)
    assert "only shown here now" in capsys.readouterr().out and len(client.started) == 2
    assert not client._order({"type": "clear"})  # nothing is kept for nobody
    started = time.monotonic()
    with client.left_out():
        pass
    assert time.monotonic() - started < 0.1


def test_one_that_does_not_start_is_not_ready_and_says_why(start):
    client = start(NEVER_STARTS)
    assert not client.wait_ready()
    assert client.why() == "No module named 'nothing_like_this'" == problems.latest().rpartition(": ")[2]
    assert not client.changes and len(client.started) == 1  # that is for whoever starts it


def test_the_command_box_closes_with_its_process(start, monkeypatch):
    told = []
    monkeypatch.setattr(OverlayClient.__init__, "__defaults__", (lambda there: None, told.append))
    opened = CRASHES.replace("sys.stdin.readline()", 'print(json.dumps({"type": "bar", "open": True}), flush=True); sys.stdin.readline()')
    client = start(opened, STAYS)
    until(lambda: told == [True])
    client({"type": "clear"})
    until(lambda: told == [True, False])


def test_quitting_is_not_a_crash(start, capsys):
    client = start(STAYS)
    assert client.wait_ready()
    client.close()
    time.sleep(0.2)
    assert not client.changes and not problems.latest() and not capsys.readouterr().out
    assert not [t for t in threading.enumerate() if t.name == "overlay-write"]


def test_the_words_for_why_it_ended():
    error = 'Traceback:\n  File "C:\\a b\\bubble.py", line 12, in x\n  File "/lib/tk.py", line 7, in y\n_tkinter.TclError: bad window "my mail"\n'
    assert problems.ended(1, error) == "_tkinter.TclError at tk.py:7"
    assert problems.ended(1, "KeyError: 'secret'") == "KeyError"
    assert problems.ended(3221225477, "") == "ended with code 0xc0000005" and problems.ended(None, "") == "no answer"
