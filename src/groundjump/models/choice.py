"""What the user can connect to on this computer, and which one they picked."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from ..config import HOME, keep, recall
from ..secrets import get_key
from .base import ModelError
from .ollama import list_models, online

CHOICE = HOME / "model.txt"
OTHERS = """\
  Others: install Ollama from ollama.com for a free one on this computer, for example "ollama pull gemma4".
  Or type provider:model, such as openai:gpt-6-luna. Store its key first: groundjump key openai"""


@dataclass(frozen=True)
class Offer:
    spec: str
    about: str


async def offers(*, subscription: bool = False) -> list[Offer]:
    """Only looks: nothing is asked of any online service."""
    found = [
        Offer(f"ollama:{entry['name']}", "online, in Ollama's cloud" if online(entry) else f"on this computer, {entry.get('size', 0) / 1e9:.0f} GB")
        for entry in await list_models()
        if "tools" in (entry.get("capabilities") or [])
    ]
    if subscription and shutil.which("claude"):
        found += [
            Offer("claude:haiku", "your Claude subscription, uses the least of it"),
            Offer("claude:sonnet", "your Claude subscription, more able"),
            Offer("claude:opus", "your Claude subscription, waits least between steps, uses the most of it"),
        ]
    for provider, spec in (
        ("anthropic", "anthropic:claude-haiku-5-5"), ("openai", "openai:gpt-6-luna"), ("gemini", "gemini:gemini-3.5-flash-lite"),
    ):  # fmt: skip
        if get_key(provider)[0]:
            found.append(Offer(spec, "with your API key, billed per use"))
    return found


def pick(wanted: str, found: list[Offer]) -> str:
    """A number from the list, or any "provider:model"."""
    from .registry import PROVIDERS

    wanted = wanted.strip()
    if wanted.isdigit() and 1 <= int(wanted) <= len(found):
        return found[int(wanted) - 1].spec
    if wanted.partition(":")[0].casefold() in PROVIDERS:
        return wanted
    raise ModelError(f'"{wanted}" is not in the list. Use a number, or provider:model with one of: {", ".join(PROVIDERS)}')


def listing(found: list[Offer], current: str) -> str:
    wide = max((len(o.spec) for o in found), default=0)
    lines = [f"{'*' if o.spec == current else ' '} {n}. {o.spec:<{wide}}  {o.about}" for n, o in enumerate(found, 1)]
    if current and current not in {o.spec for o in found}:
        lines.append(f"*    {current}")
    return "\n".join([*lines, f"{' ' if current else '*'} default: the largest model on this computer that fits"])


def remembered(path: Path = CHOICE) -> str:
    return recall(path)


def remember(spec: str, path: Path = CHOICE) -> None:
    """An empty one goes back to the default."""
    try:
        keep(path, spec)
    except OSError as exc:
        raise ModelError(f"could not remember the model: {exc}") from exc
