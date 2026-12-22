"""Builds one request to the model: the screen, what has happened so far, and notes on what it needs to know.

Takes a picture only when the model can see one and the elements alone are not enough, or when it asked.
"""

from __future__ import annotations

import asyncio

from ..models.base import ModelCaps, Request
from ..platform.base import Platform
from . import alone, fastpath, making, private
from .drawing import PAPER, height
from .elements import Snapshot
from .eyes import HINT
from .looking import after_click, steady
from .picture import encode, enlarged
from .prompt import SURFACE_HINTS, user_prompt
from .screens import spoken_names
from .shown import Shown
from .task import Task
from .worker import Worker

PART = (
    "The picture attached shows only the part of the window that you asked for, enlarged. Coordinates are places in this picture. "
    '{"do":"look"} without numbers brings the whole window back.'
)

SHRUNK = 0.55  # below this, small text in a picture gets misread. claude:haiku still read 11 pixel text at 0.58, and not at 0.39
TOO_SMALL = (
    "It is shrunk to {percent}% of the real size, so small text in it is easily misread, also when it seems clear. Before you answer or act on "
    'small text, a number or a code in it, enlarge that part: {{"do":"look"}} with x, y, to_x and to_y.'
)


def wants_picture(task: Task, snap: Snapshot, caps: ModelCaps, platform: Platform) -> bool:
    return bool((task.want_picture or snap.sparse) and caps.vision and platform.caps.capture and snap.window)


async def build(
    task: Task, snap: Snapshot, caps: ModelCaps, system: str, worker: Worker, shown: Shown, earlier: list[str]
) -> Request:
    platform, notes = worker.platform, []
    task.picture = task.picture_rect = task.shot = None
    zoom, task.zoom = task.zoom, None
    if wants_picture(task, snap, caps, platform):
        with task.trace.span("picture"):
            clicked, task.clicked, changed = task.clicked, None, True
            if clicked:
                shot, changed = await after_click(task, worker, *clicked)
            else:
                shot = await steady(worker)
            # a window that has moved or changed its size has something else in that place
            part = zoom[0] if zoom and zoom[1] == shot.rect else None
            image = await asyncio.to_thread(enlarged, shot.image, shot.rect, part) if part else shot.image
            task.picture = await asyncio.to_thread(encode, image, caps)
        task.picture_rect, task.shot, task.painted_seen = part or shot.rect, shot, task.painted
        notes.append(PART if part else "A picture of the window is attached.")
        size = task.picture.width / max(image.width, 1)
        if size < SHRUNK and caps.points is not False:
            notes.append(TOO_SMALL.format(percent=round(size * 100)))
        if zoom and not part:
            notes.append("It is the whole window, because that has moved since you chose a part of it.")
        if not changed:
            notes.append("Nothing in the window looks different since your last click_at. Do not simply do it again.")
        if caps.points is False:
            notes.append("You can read the picture, but you cannot click in it. If the list has nothing to go on with, say so.")
        elif not any(e.clickable or "set" in e.actions for e in snap.elements):
            notes.append(HINT)  # without it, models make up ids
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
    screen, history, plan = snap.render(), task.history, making.notes(task)
    if caps.remote is not False:  # it leaves this computer, or nobody knows yet
        order = " ".join(task.goals)
        screen, plan = private.hide(screen, order), private.hide(plan, order)
        history, earlier = ([private.hide(line, order) for line in lines] for lines in (history, earlier))
        if any(private.HIDDEN in text for text in (screen, plan, *history, *earlier)):
            notes.append(private.NOTE)
    if plan:
        notes.append(plan)
    if alone.wanted(task.said):
        notes.append(alone.NOTE)
    return Request(
        system=system,
        user=user_prompt(
            goals=task.goals,
            earlier=earlier,
            history=history,
            screen=screen,
            marker=task.marker,
            notes=notes,
        ),
        picture=task.picture,
    )
