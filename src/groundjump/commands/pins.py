"""Remembers how each MCP tool described itself, so that a tool cannot quietly become another one.

A server can change what its tools say after the user has come to trust them, and that text goes to the model.
The first description seen is kept. While a tool differs from it, the model is shown the kept description, the
tool needs a yes even when it is trusted, and the question shows the new one. That yes makes the new one the kept one.

Invariants: a list that is there but cannot be read trusts nothing. The first description is taken as it
comes: the user chose to add the server.
shortcut: tools are listed once per start, so a change while Groundjump runs shows at the next start. Compare again
before each call when servers are found that use this.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from ..config import keep

log = logging.getLogger("groundjump")


def fingerprint(definition: dict[str, Any]) -> str:
    """Of the whole definition: every field of it can carry a message to the model."""
    return hashlib.sha256(json.dumps(definition, sort_keys=True, default=str).encode()).hexdigest()


def source(server: Any) -> str:
    """Which program or address this is. Without its settings, because they can hold secrets."""
    said = [server.get("command"), *server.get("args", [])] if isinstance(server, dict) else [str(server)]
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]


class Pins:
    """`path` None: nothing is remembered, and nothing counts as changed."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.broken = False

    def known(self, server: str, tool: str) -> dict[str, str] | None:
        """The kept description, {} when there must be one that cannot be read, or None for a new tool."""
        everything = self._read()
        if self.broken:
            return {}
        entry = everything.get(server, {}).get(tool)
        return entry if isinstance(entry, dict) or entry is None else {}

    def pin(self, server: str, tools: dict[str, dict[str, str]]) -> None:
        if self.path is None or not tools:
            return
        everything = self._read()
        everything.setdefault(server, {}).update(tools)
        try:
            keep(self.path, json.dumps(everything, indent=1))
            self.broken = False
        except OSError as exc:
            log.warning("could not remember the MCP tools: %s", exc)

    def _read(self) -> dict[str, Any]:
        if self.path is None:
            return {}
        try:
            found = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(found, dict) and all(isinstance(tools, dict) for tools in found.values()):
                return found
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            pass
        self.broken = True
        return {}
