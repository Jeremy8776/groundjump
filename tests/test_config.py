"""The settings file: what goes wrong in it is explained, and nothing in it means the opposite of what it says."""

import re
import tomllib
from pathlib import Path

import pytest

from groundjump.config import ConfigError, load, parse, recall


@pytest.mark.parametrize(("raw", "says"), [
    ({"overlay": "false"}, "overlay must be true or false, without quotes"),
    ({"claude_subscription": "false"}, "claude_subscription must be true or false"),
    ({"vision": "no"}, "vision must be true or false"),
    ({"model": 5}, "model must be text in quotes"),
    ({"voice": {"name": 5}}, "voice.name must be text in quotes"),
    ({"keys": {"stop": 5}}, "keys.stop must be text in quotes"),
    ({"voice": "off"}, r"starts with the line \[voice\]"),
    ({"mcp": {"notes": "http://localhost"}}, r"starts with the line \[mcp.notes\]"),
    ({"mcp": {"notes": {"url": "http://localhost", "trusted": "read"}}}, "mcp.notes.trusted must be a list"),
    ({"mcp": {"notes": {"command": "n", "args": [1]}}}, "each part of mcp.notes.args must be text"),
    ({"mcp": {"notes": {"command": "n", "env": {"TOKEN": 12345}}}}, "mcp.notes.env.TOKEN must be text"),
])  # fmt: skip
def test_a_value_of_the_wrong_kind_is_refused_by_name(raw, says):
    with pytest.raises(ConfigError, match=says) as caught:
        parse(raw)
    assert "12345" not in str(caught.value)  # it may be a secret


def test_right_values_are_taken_as_they_are():
    config = parse({"overlay": False, "vision": True, "voice": {"enabled": False}, "mcp": {"n": {"command": "n", "args": ["a"], "env": {"A": "b"}}}})
    assert (config.overlay, config.vision, config.voice.enabled) == (False, True, False)
    assert config.mcp[0].server == {"command": "n", "args": ["a"], "env": {"A": "b"}}


def test_voice_can_be_switched_off_with_the_word_of_the_command_line():
    assert not parse({"voice": {"listen": "off"}}).voice.enabled


@pytest.mark.parametrize("encoding", ["utf-16", "cp1252"])
def test_a_file_in_another_encoding_is_explained(tmp_path, encoding):
    file = tmp_path / "config.toml"
    file.write_bytes('[voice]\nname = "Zoë"'.encode(encoding))
    with pytest.raises(ConfigError, match="save it again with the encoding UTF-8"):
        load(file)


def test_the_mark_that_some_editors_put_in_front_is_ignored(tmp_path):
    file = tmp_path / "config.toml"
    file.write_text('pace = "careful"', encoding="utf-8-sig")
    assert load(file).pace == "careful"
    file.write_text("Jarvis", encoding="utf-8-sig")
    assert recall(file) == "Jarvis"


def test_a_mistake_names_the_file(tmp_path):
    file = tmp_path / "config.toml"
    file.write_text('overlay = "false"')
    with pytest.raises(ConfigError, match="config.toml"):
        load(file)


def test_the_settings_in_the_guide_are_real_ones():
    guide = (Path(__file__).parent.parent / "docs" / "guide.md").read_text(encoding="utf-8")
    blocks = [parse(tomllib.loads(block)) for block in re.findall(r"```toml\n(.*?)```", guide, re.S)]
    assert len(blocks) == 2 and blocks[1].mcp


@pytest.mark.parametrize("entry", [
    {"command": "n", "args": "--token abc123"}, {"command": "n", "env": "TOKEN=abc123"}, {"command": ["abc123"]}, {"url": ["https://x/abc123"]},
    {"command": "n", "trusted": "abc123"}, {"command": "n", "args": [{"token": "abc123"}]},
])  # fmt: skip
def test_a_mistake_in_the_settings_of_a_tool_never_shows_what_is_there(entry):
    with pytest.raises(ConfigError, match="mcp.n") as caught:
        parse({"mcp": {"n": entry}})
    assert "abc123" not in str(caught.value)
