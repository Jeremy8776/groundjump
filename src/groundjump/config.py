"""Settings from a TOML file, with command line options on top. Keys never belong in here.

Only the file in the user's own folder is read, or one named with --config. A settings file can start programs
(MCP servers) and choose where the screen text goes, so one that happens to lie in the folder Groundjump is
started from is never read: it may have come with somebody else's download.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .core.modes import EDITS, MODES
from .platform.base import KeyBindings

HOME = Path.home() / ".groundjump"
PLACE = HOME / "config.toml"
STRAY = Path("groundjump.toml")  # was read from the start folder in earlier versions


class ConfigError(ValueError):
    pass


def recall(path: Path) -> str:
    """A choice the user made earlier, kept in a small file. "" when there is none."""
    try:
        return path.read_text(encoding="utf-8").strip()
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
        raw = tomllib.loads(chosen.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"could not read {chosen}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{chosen} is not valid TOML: {exc}") from exc
    return parse(raw)


def parse(raw: dict[str, Any]) -> Config:
    raw = dict(raw)
    voice = _fill(VoiceConfig, raw.pop("voice", {}), "voice")
    keys = _fill(KeyBindings, raw.pop("keys", {}), "keys")
    servers = [_server(name, dict(entry)) for name, entry in raw.pop("mcp", {}).items()]
    config = _fill(Config, raw, "")
    config.voice, config.keys, config.mcp = voice, keys, servers
    if config.pace not in {"fast", "careful"}:
        raise ConfigError('pace must be "fast" or "careful"')
    if config.permissions not in MODES:
        raise ConfigError('permissions must be "ask", "edits" or "auto"')
    if voice.device not in {"auto", "cpu", "cuda"}:
        raise ConfigError('voice.device must be "auto", "cpu" or "cuda"')
    if voice.listen not in {"push", "open"}:
        raise ConfigError('voice.listen must be "push" or "open"')
    return config


def _fill(kind: type, raw: dict[str, Any], section: str) -> Any:
    known = {f.name for f in fields(kind)}
    for name in raw:
        if name not in known:
            where = f"[{section}] " if section else ""
            raise ConfigError(f"unknown setting {where}{name}. Known: {', '.join(sorted(known))}")
    return kind(**raw)


def _server(name: str, entry: dict[str, Any]) -> McpServer:
    trusted = entry.pop("trusted", [])
    if url := entry.pop("url", ""):
        return McpServer(name, url, trusted)
    if "command" not in entry:
        raise ConfigError(f"[mcp.{name}] needs a command or a url")
    return McpServer(name, entry, trusted)
