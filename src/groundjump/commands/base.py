"""Direct commands: the first choice for an action, ahead of accessibility and vision.

A provider exposes named commands that talk to an app without using its screen. Results are
untrusted data. A command needs the user's yes unless the user listed it as trusted: what a
server says about its own tools ("read only") is a claim, not a permission.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


class CommandError(RuntimeError):
    pass


@dataclass(frozen=True)
class CommandSpec:
    name: str
    summary: str
    args: str = "{}"  # short description of the arguments, for the prompt
    trusted: bool = False
    changed: str = ""  # how the command describes itself now, when that is not what the user knows it by


class CommandProvider(ABC):
    async def start(self) -> None:
        """Connect. Raise CommandError with a clear message on failure."""

    async def close(self) -> None:
        """Disconnect."""

    @abstractmethod
    def specs(self) -> list[CommandSpec]: ...

    def accept(self, name: str) -> None:
        """The user said yes to a command that had changed."""

    @abstractmethod
    async def call(self, name: str, args: dict[str, Any]) -> str: ...


class CommandRegistry:
    def __init__(self, providers: list[CommandProvider] | None = None) -> None:
        self.providers = providers or []

    async def start(self) -> list[str]:
        """Start every provider. One that fails is dropped and reported, the rest still work."""
        problems = []
        for provider in list(self.providers):
            try:
                await provider.start()
            except CommandError as exc:
                self.providers.remove(provider)
                problems.append(str(exc))
        return problems

    async def close(self) -> None:
        for provider in reversed(self.providers):
            await provider.close()

    def specs(self) -> list[CommandSpec]:
        return [spec for provider in self.providers for spec in provider.specs()]

    def find(self, name: str) -> tuple[CommandProvider, CommandSpec] | None:
        for provider in self.providers:
            for spec in provider.specs():
                if spec.name == name:
                    return provider, spec
        return None
