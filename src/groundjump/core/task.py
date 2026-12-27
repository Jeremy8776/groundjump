"""State of one task: what the user asked, what has been done, and how to interrupt it."""

from __future__ import annotations

import asyncio
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import TYPE_CHECKING

from ..models.base import Picture
from .cancel import CancelToken
from .elements import Element, Rect, Window
from .latency import Trace

if TYPE_CHECKING:
    from ..platform.base import Shot
    from .elements import Snapshot
    from .making import Plan
    from .reading import Approved, Reading


class Outcome(Enum):
    NEXT = auto()  # carry on with the next action
    LOOK = auto()  # the screen changed or the action failed: observe before acting again
    DONE = auto()  # the model says the task is complete
    DENIED = auto()  # the user said no


@dataclass
class Task:
    trace: Trace
    goals: list[str] = field(default_factory=list)  # orders that need the model, oldest first
    said: list[str] = field(default_factory=list)  # every word from the user: orders, also simple ones, and answers
    orders: list[str] = field(default_factory=list)  # only the orders, in the words that ran
    left: list[str] = field(default_factory=list)  # steps of a simple order that are not done yet, with the one that is running
    due: deque[tuple[str, list[str]]] = field(default_factory=deque)  # interrupted simple orders, and their steps to run after the inbox
    ended: str = ""  # how it failed, once it has. "" when it was stopped
    history: list[str] = field(default_factory=list)
    inbox: deque[str] = field(default_factory=deque)  # new orders not looked at yet
    grants: set[str] = field(default_factory=set)
    approved: set[str] = field(default_factory=set)  # what the user has said yes to
    marker: str = field(default_factory=lambda: secrets.token_hex(4))
    stop_token: CancelToken = field(default_factory=CancelToken)
    redirected: asyncio.Event = field(default_factory=asyncio.Event)
    want_picture: bool = False
    zoom: tuple[Rect, Rect] | None = None  # the part that the next picture shows, enlarged, and where the window was then
    moved: bool = False  # this reply already switched to another window, so its ids are old
    picture: Picture | None = None  # what the model is looking at in this turn
    picture_rect: Rect | None = None  # what it shows: the window, or a part of it
    shot: Shot | None = None  # the whole window at that moment, full size and as it was taken
    clicked: tuple[Shot, tuple[int, int]] | None = None  # the last click by sight: how it looked just before, and where
    turns: int = 0
    troubles: int = 0  # consecutive failures, blocked actions or empty replies
    idle: int = 0  # consecutive turns in which nothing was done and nothing changed
    why: str = ""  # the last trouble in one word, for the log
    closing: str = ""
    stopped_by: str = ""  # why, when it was not a plain stop
    surface: str = ""  # where a drawing has to go, see surface.py. "" when that does not matter
    heard_at: float = field(default_factory=time.monotonic)  # when the user last told us something
    touched: bool = False  # this turn did something that the screen may show
    by_sight: bool = False  # this turn worked on what only a picture shows
    clicked_last: tuple[int, Element] | None = None  # the turn of the last click on an element, and which one
    reading: Reading | None = None  # a read that the next turn answers, see reading.py
    before: Snapshot | None = None  # what the last turn was shown, when it did something
    reported: list[str] = field(default_factory=list)  # the lines about its effect, see reading.report
    just_approved: Approved | None = None  # the last thing done, if the user had to say yes to it
    painted: int = 0  # lines drawn inside an app
    painted_seen: int = 0  # how many of them are in the picture
    fresh: list[tuple[str, int]] = field(default_factory=list)  # those of `tried` from this turn
    forgiven: set[tuple[str, int]] = field(default_factory=set)  # see `worked`
    tried: set[tuple[str, int]] = field(default_factory=set)  # (what was done, screen it was done on)

    shown: Snapshot | None = None  # what the model was shown last, when the screen may have changed without it
    interrupted: int = 0  # how often a change on screen ended the model's turn
    acted_on: Snapshot | None = None  # the look at the screen that the last action went by
    opened: tuple[str, str] | None = None  # the app or page opened last, while nothing else was done since
    agreed: int = 0  # how often the user said yes to a question
    queued: int = 0  # orders that were waiting already when the running one began, so they do not interrupt it
    held: bool = False  # the last step was not done, because a new order came before it
    watching: bool = False  # it waits for words on the screen, see watching.py, or has touched nothing since
    waits: int = 0  # how many such waits really waited. They are no steps of the model
    waited: float = 0.0  # seconds, for all of them
    watched: dict[str, Window] = field(default_factory=dict)  # what was waited for, and in which window
    did: bool = False  # something was done on the computer
    plan: Plan | None = None  # the parts of what is being made, see making.py
    objected: str = ""  # the last objection to "done", so that it comes only once
    begun: str = ""  # the first step of the sentence, when it ran before the sentence had ended. See talking.py
    talking: bool = False  # the user is still saying that sentence
    rest: str = ""  # all of that sentence, once it is complete

    def __post_init__(self) -> None:
        self.action_token = CancelToken(self.stop_token)

    @property
    def ahead(self) -> bool:
        """Still on the step that ran early, so nothing may be asked yet."""
        return bool(self.begun) and not self.said

    @property
    def steered(self) -> bool:
        """The user has said something new since the running order began."""
        return len(self.inbox) > self.queued

    def starts(self) -> None:
        """An order begins. What came in before now waits its turn, and is no reason to interrupt this one."""
        self.queued = len(self.inbox)
        self.redirected.clear()
        self.action_token = CancelToken(self.stop_token)

    def redirect(self, text: str) -> None:
        """The user said something new: interrupt thinking and typing, but not the task."""
        self.inbox.append(text)
        self.action_token.cancel()
        self.redirected.set()

    def ready_for_orders(self) -> None:
        self.just_approved = None
        if not self.begun:  # else it is the sentence whose first step has just opened it
            self.opened = None
        self.redirected.clear()
        self.action_token = CancelToken(self.stop_token)

    def worked(self) -> None:
        """This turn changed the screen. When the app comes back to the screen before it, the same step is the right
        one again: a game starts over, a list is sorted back. Once, because after that it is going in circles."""
        self.tried -= set(self.fresh) - self.forgiven
        self.forgiven |= set(self.fresh)

    def note(self, text: str) -> None:
        self.history.append("- " + text)

    def trouble(self, text: str, why: str) -> Outcome:
        """`text` is for the model and may quote the screen. `why` is for the log: a fixed word, never anything from outside."""
        self.troubles += 1
        self.why = why
        self.note(text)
        return Outcome.LOOK
