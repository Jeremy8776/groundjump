"""How the current model points at pictures, and a second, closer look before a click by sight.

A model that says how it points (ModelCaps.points is True) is believed. Any other model that can see is
asked about a few drawn pictures the first time that a picture is needed (core/calibrate.py), and the
answer is remembered for that model. One that cannot point is never allowed to click in a picture.

The second look asks again in an enlarged piece of the same picture, around the first answer. In the
pointing benchmark (demo/sight.py) that took gemma4:26b from 10% to 48% hits and qwen3.6 from 58% to 73%,
for about half a second. shortcut: not for paid models, because it doubles the number of requests. Offer it
as a setting once their pointing has been measured.

Invariants: nothing here knows which model it is. A second look only moves the point within the piece it
was shown, and the executor checks the final point like any other. Something new from the user ends both.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Coroutine
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

from ..config import keep, recall
from ..models.base import Model, ModelCaps, ModelError
from . import aim, pointing
from .actions import Action
from .calibrate import ask_point, calibrate
from .elements import Rect
from .picture import encode, zoom
from .pointing import UNITS, Convention

if TYPE_CHECKING:
    from .task import Task

log = logging.getLogger("groundjump")
T = TypeVar("T")
VERSION = 1  # raise it when the calibration changes, so that every model is asked again
SECOND_S = 10.0  # a slower second look is not worth waiting for
HINT = (
    "Nothing in this window is in the list, so there are no ids. Point at things in the picture: "
    '{"do":"click_at","x":10,"y":20,"label":"what is there"}'
)
CLOSER = (
    "This picture is only a small part of the window, enlarged, around the place you chose. "
    "Click the same thing again, in this picture."
)


def crop_side(window: Rect) -> int:
    """A fifth of the window's long side, at least 256 desktop pixels."""
    return max(256, max(window.w, window.h) // 5)


class Eyes:
    def __init__(self, memory: Path | None = None, *, learn: bool = True, closer: bool = True) -> None:
        self.memory, self.learns, self.closer = memory, learn, closer
        self.convention: Convention | None = Convention()
        self._found = ""  # the model that `convention` was found for, not just told by its caps

    def meet(self, model: Model) -> None:
        """What is already known about this model. Call it when the model's caps are known."""
        caps = model.caps
        if caps.points is not None and self._found == _key(model):
            return
        if caps.points is None and self.learns and caps.vision:
            known = self._recall().get(_key(model), "")
            if known != "":
                self._set(model, _convention(known))
                return
        self.convention = None if caps.points is False else Convention(caps.coordinates)

    def unsure(self, caps: ModelCaps) -> bool:
        return self.learns and caps.vision and caps.points is None

    async def learn(self, model: Model, os_name: str, until: asyncio.Event) -> bool:
        """Ask the model about pictures whose answer is known. False when the user said something first."""
        found = await _unless(until, calibrate(model, os_name))
        if found is None:
            return False
        self._set(model, found.convention)
        if self.memory:
            known = self._recall() | {_key(model): _written(found.convention)}
            try:
                keep(self.memory, json.dumps(known, indent=1))
            except OSError as exc:
                log.warning("could not remember how the model points: %s", exc)
        return True

    async def look_closer(self, model: Model | None, system: str, task: Task, action: Action) -> Action:
        """The same click with a better point, or the action as it was when a second look gives nothing."""
        rect, shot = task.picture_rect, task.shot
        first = aim.to_screen(task, action.x, action.y, self.convention)
        if not self.closer or model is None or model.caps.paid or first is None or rect is None or shot is None:
            return action
        assert self.convention and task.picture
        crop = pointing.crop_around(first, rect, crop_side(rect))
        if crop.area * 2 > rect.area:
            return action  # the first picture already showed it as large
        with task.trace.span("second_look"):
            edge = min(model.caps.max_image_edge, 768)
            piece = await asyncio.to_thread(lambda: encode(zoom(shot.image, shot.rect, crop, edge), model.caps))
            try:
                async with asyncio.timeout(SECOND_S):
                    order = f"click {action.label}" if action.label else task.goals[-1]
                    found = await _unless(task.redirected, ask_point(model, system, order, piece, [HINT, CLOSER]))
            except (ModelError, TimeoutError) as exc:
                log.info("no second look: %s", type(exc).__name__)
                return action
        again = found[0] if found else None
        if again is None or again.x is None or again.y is None:
            return action
        point = pointing.to_desktop(again.x, again.y, (piece.width, piece.height), crop, self.convention)
        x, y = pointing.from_desktop(point, (task.picture.width, task.picture.height), rect, self.convention)
        return replace(action, x=x, y=y)

    def _set(self, model: Model, convention: Convention | None) -> None:
        self.convention, self._found = convention, _key(model)
        model.caps = replace(model.caps, points=convention is not None)

    def _recall(self) -> dict[str, Any]:
        try:
            known = json.loads(recall(self.memory)) if self.memory else {}
        except ValueError:
            return {}
        return known if isinstance(known, dict) else {}


def _key(model: Model) -> str:
    caps = model.caps
    return f"{VERSION} {model.identity} {caps.coordinates} {caps.max_image_edge}/{caps.max_image_tokens}"


def _written(convention: Convention | None) -> list[object] | None:
    return [convention.unit, convention.swapped] if convention else None


def _convention(written: Any) -> Convention | None:
    """None also for anything unreadable: then the model does not click by sight."""
    match written:
        case [str(unit), bool(swapped)] if unit in UNITS:
            return Convention(unit, swapped)
    return None


async def _unless(event: asyncio.Event, work: Coroutine[Any, Any, T]) -> T | None:
    """The result of `work`, or None when the event comes first. Then the work is dropped."""
    job, stop = asyncio.ensure_future(work), asyncio.ensure_future(event.wait())
    try:
        await asyncio.wait({job, stop}, return_when=asyncio.FIRST_COMPLETED)
        return await job if job.done() else None
    finally:
        job.cancel()
        stop.cancel()
        await asyncio.gather(job, stop, return_exceptions=True)
