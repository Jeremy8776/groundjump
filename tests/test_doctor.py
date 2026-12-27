"""What `groundjump doctor` says about the settings and the model. Nothing real is looked up."""

from types import SimpleNamespace

import pytest

from groundjump import doctor
from groundjump.voice import microphones, whisper


@pytest.fixture
def look(tmp_path, monkeypatch, capsys):
    """Runs it with these settings. Returns the exit code and what it said."""
    async def none(*_):
        return []

    async def no_model():
        return ""

    picked = {"model": ""}
    monkeypatch.setattr(doctor, "create_platform", lambda: SimpleNamespace(caps=SimpleNamespace(name="Test", tested=True)))
    monkeypatch.setattr(doctor, "list_models", none)
    monkeypatch.setattr(doctor, "get_key", lambda provider: ("", ""))
    monkeypatch.setattr(doctor.registry, "get_key", lambda provider: ("", ""))
    monkeypatch.setattr(doctor.registry, "pick_local_model", no_model)
    monkeypatch.setattr(doctor.choice, "remembered", lambda: picked["model"])
    monkeypatch.setattr(doctor.problems, "PLACE", tmp_path / "overlay-problems.txt")
    monkeypatch.setattr(doctor, "PLACE", tmp_path / "none.toml")
    monkeypatch.setattr("groundjump.config.PLACE", tmp_path / "none.toml")
    monkeypatch.setattr(microphones, "microphones", lambda: [])
    monkeypatch.setattr(microphones, "remembered", lambda: "")
    asked = []
    monkeypatch.setattr(whisper, "WhisperTranscriber", lambda *how, **more: asked.append(how) or SimpleNamespace(name="Whisper", prepare=lambda: None))

    async def run(settings=None, model=""):
        picked["model"], file = model, tmp_path / "config.toml"
        if settings is not None:
            file.write_text(settings)
        code = await doctor.run(file if settings is not None else None)
        return code, capsys.readouterr().out

    run.whisper, run.home = asked, tmp_path
    return run


async def test_wrong_settings_are_found(look):
    code, said = await look('overlay = "false"')
    assert code == 1 and "Settings: WRONG" in said and "overlay must be true or false" in said and "Speech:" in said


async def test_it_names_the_model_and_who_chose_it(look):
    code, said = await look()
    assert code == 0 and "the defaults" in said and "Model: none" in said and "groundjump model" in said
    code, said = await look('model = "ollama:a"')
    assert code == 0 and "Model: ollama:a, from the settings" in said
    code, said = await look('model = "ollama:a"', "ollama:b")
    assert code == 0 and "Model: ollama:b, picked" in said and "wins over ollama:a" in said
    code, said = await look(model="custom:mine")
    assert code == 1 and "WRONG" in said


async def test_it_checks_the_speech_model_of_the_settings_and_shows_the_last_problem_of_the_bubble(look):
    (look.home / "overlay-problems.txt").write_text("2026-12-17 KeyError at a.py:1\n2026-12-18 ValueError at b.py:2\n")
    _, said = await look('[voice]\nmodel = "base"\nlisten = "off"')
    assert look.whisper == [("base",)] and "voice is off" in said
    assert "ValueError at b.py:2" in said and "KeyError" not in said
