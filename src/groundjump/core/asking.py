"""Builds one request to the model: the screen, what has happened so far, and notes on what it needs to know.

Takes a picture only when the model can see one and the elements alone are not enough, or when it asked.
"""

from __future__ import annotations

import asyncio

from ..models.base import ModelCaps, Request
from . import fastpath
from .drawing import PAPER, height
from .elements import Snapshot
from .picture import encode
from .prompt import SURFACE_HINTS, user_prompt
from .screens import spoken_names
from .shown import Shown
from .task import Task
from .worker import Worker


async def build(
    task: Task, snap: Snapshot, caps: ModelCaps, system: str, worker: Worker, shown: Shown, earlier: list[str]
) -> Request:
    platform, notes = worker.platform, []
    task.picture = task.picture_rect = None
    if (task.want_picture or snap.sparse) and caps.vision and platform.caps.capture and snap.window:
        with task.trace.span("picture"):
            shot = await worker.run(platform.capture)
            task.picture = await asyncio.to_thread(encode, shot.image, caps)
        task.picture_rect = shot.rect
        notes.append("A picture of the window is attached.")
    elif snap.sparse and not caps.vision:
        notes.append("This window shows few elements, and you cannot see pictures. If you cannot go on, say so.")
    task.want_picture = False
    if shown.can_draw:
        tall = height(snap.window.rect if snap.window else None)
        notes.append(f'The paper for "draw" is {PAPER[0]} wide and {PAPER[1]} high. With "at":"window" it is 1000 wide and {tall} high.')
        if drawn := shown.drawn:
            notes.append("Your drawing that is on the screen now. Erase it first, unless the user wants to add to it: " + drawn)
    if hint := SURFACE_HINTS.get(task.surface):
        notes.append(hint)
    if names := spoken_names(fastpath.normalise_words(task.goals[-1]), snap.screens, snap.screen):
        notes.append(names)
    return Request(
        system=system,
        user=user_prompt(
            goals=task.goals,
            earlier=earlier,
            history=task.history,
            screen=snap.render(),
            marker=task.marker,
            notes=notes,
        ),
        picture=task.picture,
    )
