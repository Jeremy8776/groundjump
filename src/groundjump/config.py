"""Settings from a TOML file, with command line options on top. Keys never belong in here.

Only the file in the user's own folder is read, or one named with --config. A settings file can start programs
(MCP servers) and choose where the screen text goes, so one that happens to lie in the folder Groundjump is
started from is never read: it may have come with somebody else's download.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, get_type_hints

from .core.modes import EDITS, MODES
from .platform.base import KeyBindings

HOME = Path.home() / ".groundjump"
PLACE = HOME / "config.toml"
STRAY = Path("groundjump.toml")  # was read from the start folder in earlier versions


_WANTED = {
    str: 'text in quotes, such as name = "value"',
    bool: "true or false, without quotes",
    list: 'a list, such as ["one", "two"]',
    dict: 'a table, such as { NAME = "value" }',
}


class ConfigError(ValueError):
    pass


def recall(path: Path) -> str:
    """A choice the user made earlier, kept in a small file. "" when there is none."""
    try:
        return path.read_text(encoding="utf-8-sig").strip()
    except (OSError, ValueError):
        return ""


def keep(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@dataclass
class VoiceConfig:
    enabled: bool = True
    listen: str = "open"  # "open": always, by name. "push": only while the talk key is held
    name: str = "Groundjump"  # what you call it, until you give it another name
    model: str = ""  # empty: the best one that is installed
    language: str = "en"
    device: str = "auto"  # or "cpu", "cuda"
    microphone: str = ""  # part of the name, used until one is picked; empty means the system default


@dataclass
class McpServer:
    name: str
    server: Any  # a URL, or {"command", "args", "env"}
    trusted: list[str] = field(default_factory=list)


@dataclass
class Config:
    model: str = ""  # "provider:model"; empty means a local Ollama model, if there is one
    base_url: str = ""
    claude_subscription: bool = False  # allow "claude:" models, for personal use. See the README
    effort: str = ""
    vision: bool | None = None
    pace: str = "fast"  # or "careful"
    permissions: str = EDITS  # how much it asks: "ask", "edits" or "auto", see core/modes.py
    overlay: bool = True
    question_sound: bool = False  # true: the system's own sound when a question waits
    mouse_stops: bool = False  # true: moving the mouse by hand stops a running task
    log_latency: bool = True
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    keys: KeyBindings = field(default_factory=KeyBindings)
    mcp: list[McpServer] = field(default_factory=list)


def load(path: Path | None = None) -> Config:
    """The given file, or the user's own one, or the defaults."""
    chosen = path or PLACE
    if path is None and not chosen.is_file():
        return Config()
    try:
        raw = tomllib.loads(chosen.read_text(encoding="utf-8-sig"))  # some editors put a mark in front
    except OSError as exc:
        raise ConfigError(f"could not read {chosen}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{chosen} is not saved as UTF-8. Open it in your editor and save it again with the encoding UTF-8") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{chosen} is not valid TOML: {exc}") from exc
    try:
        return parse(raw)
    except ConfigError as exc:
        raise ConfigError(f"{exc}. Change it in {chosen}") from exc


def parse(raw: dict[str, Any]) -> Config:
    raw = dict(raw)
    voice = _fill(VoiceConfig, _section(raw, "voice"), "voice")
    keys = _fill(KeyBindings, _section(raw, "keys"), "keys")
    mcp = _section(raw, "mcp")
    servers = [_server(name, _section(mcp, name, "mcp.")) for name in list(mcp)]
    config = _fill(Config, raw, "")
    config.voice, config.keys, config.mcp = voice, keys, servers
    if config.pace not in {"fast", "careful"}:
        raise ConfigError('pace must be "fast" or "careful"')
    if config.permissions not in MODES:
        raise ConfigError('permissions must be "ask", "edits" or "auto"')
    if voice.device not in {"auto", "cpu", "cuda"}:
        raise ConfigError('voice.device must be "auto", "cpu" or "cuda"')
    if voice.listen == "off":  # the same word as --listen
        voice.enabled, voice.listen = False, "open"
    if voice.listen not in {"push", "open"}:
        raise ConfigError('voice.listen must be "open", "push" or "off"')
    return config


def _fill(kind: type, raw: dict[str, Any], section: str) -> Any:
    known = {f.name for f in fields(kind)}
    for name in raw:
        if name not in known:
            where = f"[{section}] " if section else ""
            raise ConfigError(f"unknown setting {where}{name}. Known: {', '.join(sorted(known))}")
    for name, hint in get_type_hints(kind).items():
        if name in raw:
            wanted = next((each for each in (bool, str) if hint in (each, each | None)), None)
            _check(raw[name], wanted, f"{section}.{name}".lstrip("."))
    return kind(**raw)


def _check(value: Any, wanted: type | None, where: str) -> None:
    """"false" in quotes is not false. Taken as it is, it would even count as on."""
    if wanted and not isinstance(value, wanted):
        shown = "" if "mcp." in where else f", and it is {value!r}"  # what is there for a tool may be a secret
        raise ConfigError(f"{where} must be {_WANTED[wanted]}{shown}")


def _section(raw: dict[str, Any], name: str, above: str = "") -> dict[str, Any]:
    entry = raw.pop(name, {})
    if not isinstance(entry, dict):
        raise ConfigError(f"{above}{name} must be a section of its own, which starts with the line [{above}{name}]")
    return dict(entry)


def _texts(value: Any, where: str) -> None:
    _check(value, list, where)
    for each in value:
        _check(each, str, f"each part of {where}")


def _server(name: str, entry: dict[str, Any]) -> McpServer:
    trusted, url = entry.pop("trusted", []), entry.pop("url", "")
    _texts(trusted, f"mcp.{name}.trusted")
    _check(url, str, f"mcp.{name}.url")
    if url:
        return McpServer(name, url, trusted)
    if "command" not in entry:
        raise ConfigError(f"[mcp.{name}] needs a command or a url")
    _check(entry["command"], str, f"mcp.{name}.command")
    _texts(entry.get("args", []), f"mcp.{name}.args")
    env = entry.get("env", {})
    _check(env, dict, f"mcp.{name}.env")
    for key, value in env.items():
        if not isinstance(value, str):  # without the value, because it may be a secret
            raise ConfigError(f"mcp.{name}.env.{key} must be {_WANTED[str]}")
    return McpServer(name, entry, trusted)
