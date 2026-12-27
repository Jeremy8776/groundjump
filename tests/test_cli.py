"""The command line: options, the first start and choosing a model. No model or microphone is asked anything."""

import argparse
import io

import pytest

from groundjump import cli, naming
from groundjump.config import Config, parse
from groundjump.models.base import ModelError
from groundjump.models.choice import Offer


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Never the choices of whoever runs the tests. `kept` is what would have been remembered."""
    kept = {"model": "", "mic": ""}
    monkeypatch.setattr(naming, "CHOICE", tmp_path / "home" / "name.txt")
    monkeypatch.setattr(cli, "load", lambda path=None: Config())
    monkeypatch.setattr(cli.model_choice, "remembered", lambda: kept["model"])
    monkeypatch.setattr(cli.model_choice, "remember", lambda spec: kept.update(model=spec))
    monkeypatch.setattr(cli, "remembered", lambda: kept["mic"])
    monkeypatch.setattr(cli, "remember", lambda name: kept.update(mic=name))
    monkeypatch.setattr(cli, "microphones", lambda: [])
    monkeypatch.setattr("groundjump.voice.whisper.installed", lambda: {"small"})
    monkeypatch.setattr("groundjump.voice.whisper.graphics_card", lambda: False)

    async def offers(**_):
        return [Offer("lmstudio:good", "on this computer")]

    monkeypatch.setattr(cli.model_choice, "offers", offers)
    return kept


def answers(monkeypatch, *given):
    left = iter(given)
    monkeypatch.setattr("builtins.input", lambda prompt="": print(prompt) or next(left))
    return left


def read(line):
    return cli._config(cli._parser().parse_args(line.split()))


# ----------------------------------------------------------------- options


@pytest.mark.parametrize("line", ["{} demo", "demo {}"])
def test_an_option_counts_on_both_sides_of_the_command(line):
    config = read(line.format("--listen off --model claude:haiku --no-overlay --pace careful --base-url http://x --effort low"))
    assert not config.voice.enabled and not config.overlay
    assert (config.model, config.pace, config.base_url, config.effort) == ("claude:haiku", "careful", "http://x", "low")
    assert cli._parser().parse_args(line.format("--order hi --config my.toml").split()).order == "hi"


def test_the_one_after_the_command_wins_and_nothing_is_missing_without_any():
    parser = cli._parser()
    assert parser.parse_args(["--model", "a:1", "demo", "--model", "b:2"]).model == "b:2"
    assert parser.parse_args(["--model", "a:1", "bench"]).model == "a:1"
    bare = parser.parse_args(["bench"])
    assert (bare.model, bare.runs, bare.rounds) == (None, 20, None)
    assert read("demo").voice.enabled and read("").overlay


def test_listening_can_be_switched_on_for_one_run(monkeypatch):
    monkeypatch.setattr(cli, "load", lambda path=None: parse({"voice": {"listen": "off"}}))
    assert not read("").voice.enabled
    assert read("--listen push").voice.enabled and read("--listen push").voice.listen == "push"


# ------------------------------------------------------------- first start


def test_quit_leaves_the_first_start_and_it_asks_again_next_time(monkeypatch, capsys):
    for given in (["quit"], ["Jarvis", "exit"], ["Jarvis", "", "Quit"]):
        answers(monkeypatch, *given)
        with pytest.raises(cli.Left):
            cli._setup(argparse.Namespace())
        assert not naming.CHOICE.exists()
    assert "at the next start" in capsys.readouterr().out
    monkeypatch.setattr(cli, "_run", lambda args: cli._setup(args))
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO()))
    answers(monkeypatch, "quit")
    assert cli.main([]) == 0


def test_quitting_a_later_setup_keeps_the_new_name(monkeypatch):
    naming.remember("Jarvis")
    answers(monkeypatch, "Nova", "quit")
    with pytest.raises(cli.Left):
        cli._setup(argparse.Namespace())
    assert naming.remembered() == "Nova"


def test_a_wrong_answer_can_be_given_again(monkeypatch, capsys, home):
    left = answers(monkeypatch, "Jarvis", "9", "1", "7", "")
    assert cli._setup(argparse.Namespace()) == 0
    assert home == {"model": "lmstudio:good", "mic": ""} and not list(left)
    said = capsys.readouterr().out
    assert '"9" is not in the list' in said and 'no microphone "7"' in said
    assert naming.remembered() == "Jarvis"


def test_words_for_the_app_itself_are_not_names():
    for name in ("quit", "Exit", "help", "Mic", "microphone"):
        assert "already means" in naming.problem(name)


# ------------------------------------------------------------------- model


def test_a_server_of_your_own_is_only_remembered_with_its_address(monkeypatch, home):
    with pytest.raises(ModelError, match="base_url = "):
        cli._model(argparse.Namespace(choice="custom:mine"))
    assert home["model"] == ""
    monkeypatch.setattr(cli, "load", lambda path=None: parse({"base_url": "http://localhost:9"}))
    monkeypatch.setattr("groundjump.models.registry.get_key", lambda name: ("", ""))
    assert cli._model(argparse.Namespace(choice="custom:mine")) == 0 and home["model"] == "custom:mine"


def test_it_says_when_the_choice_beats_the_settings(monkeypatch, capsys, home):
    monkeypatch.setattr(cli, "load", lambda path=None: parse({"model": "ollama:a"}))
    assert read("").model == "ollama:a" and not capsys.readouterr().out
    home["model"] = "ollama:b"
    assert read("").model == "ollama:b"
    assert "model default" in (said := capsys.readouterr().out) and "ollama:a" in said and "ollama:b" in said
    assert read("--model ollama:c").model == "ollama:c" and not capsys.readouterr().out
    assert cli._model(argparse.Namespace(choice="default")) == 0
    assert "ollama:a" in capsys.readouterr().out and read("").model == "ollama:a"
