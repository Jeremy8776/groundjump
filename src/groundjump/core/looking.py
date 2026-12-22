"""Looking at the picture itself, for what the list of elements cannot tell.

Before a click by sight: does the place still look as it did when the model chose it? After it: has anything
changed, and does the place hold still? A model that points at a picture has no other way to know.

Invariants: only the platform's own picture of the target window is used. Before a click, any doubt counts as
changed. After it, waiting ends within LIMIT_S, also in a window that always moves, such as a video: a change
anywhere in the window counts, but only the surroundings of the click have to hold still.
"""

from __future__ import annotations

import asyncio
import time
from typing import TYPE_CHECKING

from . import pointing
from .elements import Rect
from .picture import differs, piece

if TYPE_CHECKING:
    from ..platform.base import Shot
    from .task import Task
    from .worker import Worker

CHANGE_S, LIMIT_S, STEP_S = 0.6, 1.2, 0.04
STEADY_S = 0.25
AROUND = 400  # desktop pixels around the click that have to hold still


def moved_on(seen: Shot, now: Shot, point: tuple[int, int]) -> bool:
    """Whether the place to click looks different from the picture the model chose it in."""
    if now.rect != seen.rect:
        return True
    patch = pointing.crop_around(point, seen.rect, pointing.PATCH_SIDE)
    return not pointing.unchanged(piece(seen.image, seen.rect, patch), piece(now.image, now.rect, patch))


def look(task: Task, part: Rect | None) -> str:
    """The model asks for a picture, of a `part` of the window or of all of it. Returns "" when the next turn brings one,
    or else why it would only see again what it has."""
    task.want_picture = True
    if task.picture and task.picture_rect and task.shot and not task.touched:
        has = task.picture_rect
        if has.area * 4 <= part.area * 5 if part else has == task.shot.rect:
            return (
                "not needed: the picture you have just been given shows that as it is now. Do a step, "
                'use "wait" if it is still loading, or say in "done" what you cannot find'
            )
    task.zoom = (part, task.shot.rect) if part and task.shot else None
    return ""


async def steady(worker: Worker) -> Shot:
    """A picture of a window that holds still, or the last one after STEADY_S. A window that has just opened
    still grows for a moment, and the place a model chose in that picture would then count as changed."""
    started = time.monotonic()
    shot = await worker.run(worker.platform.capture)
    while time.monotonic() - started < STEADY_S:
        await asyncio.sleep(STEP_S)
        newer = await worker.run(worker.platform.capture)
        if _same(shot, newer):
            return newer
        shot = newer
    return shot


async def after_click(task: Task, worker: Worker, before: Shot, point: tuple[int, int]) -> tuple[Shot, bool]:
    """(the first picture that shows what the click did and holds still around it, whether anything changed)."""
    capture = worker.platform.capture
    started = time.monotonic()
    shot = await worker.run(capture)
    while same := _same(before, shot):
        if task.inbox or time.monotonic() - started > CHANGE_S:
            break
        await asyncio.sleep(STEP_S)
        shot = await worker.run(capture)
    if same:
        return shot, False
    while not task.inbox and time.monotonic() - started < LIMIT_S:
        await asyncio.sleep(STEP_S)
        newer = await worker.run(capture)
        still = _same(shot, newer, pointing.crop_around(point, newer.rect, AROUND))
        shot = newer
        if still:
            break
    return shot, True


def _same(old: Shot, new: Shot, area: Rect | None = None) -> bool:
    if old.rect != new.rect:
        return False
    if area is None:
        return not differs(old.image, new.image)
    return not differs(piece(old.image, old.rect, area), piece(new.image, new.rect, area))
