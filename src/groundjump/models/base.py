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
    remote: bool | None = None  # does what it is sent leave this computer? None: not known yet, which counts as yes
    coordinates: str = "norm1000"  # how this model points at pictures: "norm1000" or "pixels"
    points: bool | None = None  # can it point at pictures? None: not known, so core/eyes.py finds out
    # As good as or better than 1280 and 1568 for the local models measured with demo/sight.py, and faster
    max_image_edge: int = 960
    max_image_tokens: int = 900  # visual token limit, for models that resize on their side


LARGE = {"max_image_edge": 1280, "max_image_tokens": 1568}  # for hosted models, which were not measured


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


def with_thinking(request: Request, effort: str) -> int:
    """The limit to send to a model whose thinking counts towards it. Without room for that, it can use up the limit
    before the first word. Only what is used is paid for, but some servers
    want to see credit for all of it first. One token is the warm-up, which wants no answer."""
    if request.max_tokens <= 1 or effort == "none":
        return request.max_tokens
    return request.max_tokens + (6_000 if effort in {"minimal", "low"} else 25_000)


class Model(ABC):
    name: str
    caps: ModelCaps

    @property
    def identity(self) -> str:
        """Changes when the model behind the name does, if the provider says so. For what is remembered about it."""
        return self.name

    @abstractmethod
    def stream(self, request: Request) -> AsyncIterator[str]:
        """Yield text as it arrives. Closing the iterator must stop the request."""

    async def prepare(self) -> None:
        """Optional: detect capabilities and load the model so the first order is not slow."""

    async def ready(self) -> None:
        """Optional: called before each turn. `prepare` may have failed because the server started later, so learn what
        is still unknown. Never raises, because the request itself reports what is wrong. `caps` may change."""

    async def loaded(self) -> bool | None:
        """Optional: is the model in memory, so that it can answer at once? None: not known. Must be quick and free."""
        return None

    async def expect(self, system: str) -> None:
        """Optional: these instructions come with the next request, so get ready. Costs nothing."""

    async def close(self) -> None:
        """Release connections."""
