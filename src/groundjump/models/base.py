"""Provider-neutral model interface.

A model takes a fixed system prompt, one user message and at most one picture, and streams
text. That is the common ground of every provider, and it is all the engine needs. What a
model can do beyond that is declared in `ModelCaps`, and the engine adapts to it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass


class ModelError(RuntimeError):
    """Anything that stopped the model from answering, in words a user can act on."""


class ReplyCut(ModelError):
    """The reply reached its limit in the middle. What came before it is fine."""

    def __init__(self) -> None:
        super().__init__("the reply was too long")


@dataclass(frozen=True)
class ModelCaps:
    vision: bool = False
    tools: bool = False  # informational: the engine uses streamed text, not tool calls
    streaming: bool = True
    live_audio: bool = False
    paid: bool = False
    coordinates: str = "norm1000"  # how this model points at pictures: "norm1000" or "pixels"
    max_image_edge: int = 1280
    max_image_tokens: int = 1568  # visual token limit, for models that resize on their side


@dataclass(frozen=True)
class Picture:
    data: bytes
    width: int
    height: int
    media_type: str = "image/jpeg"


@dataclass(frozen=True)
class Request:
    system: str
    user: str
    picture: Picture | None = None
    max_tokens: int = 2048


class Model(ABC):
    name: str
    caps: ModelCaps

    @abstractmethod
    def stream(self, request: Request) -> AsyncIterator[str]:
        """Yield text as it arrives. Closing the iterator must stop the request."""

    async def prepare(self) -> None:
        """Optional: detect capabilities and load the model so the first order is not slow."""

    async def expect(self, system: str) -> None:
        """Optional: these instructions come with the next request, so get ready. Costs nothing."""

    async def close(self) -> None:
        """Release connections."""
