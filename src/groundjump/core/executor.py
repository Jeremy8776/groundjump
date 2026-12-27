"""Carries out one action: find the live target, check safety, ask if needed, act, record.

Invariant: the safety verdict is always about a freshly read target, and after the user says
yes the target is read again. If it changed while they were deciding, nothing happens.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, replace

from ..commands.base import CommandError, CommandRegistry
from ..platform.base import Platform, PlatformError, Shot
from . import aim, alone, making, modes, quiet, reading, reflex, safety, watching
from .actions import PASSIVE, Action
from .answers import ALWAYS
from .cancel import Cancelled
from .drawing import within
from .elements import Element, Rect, Snapshot, Window, anchors, quote, twins
from .events import Events
from .eyes import Eyes
from .fastpath import is_no, normalise_words
from .latency import whereabouts
from .looking import look, moved_on
from .matching import ACCEPT, normalise, score
from .onscreen import OnScreen
from .pointing import Convention
from .reading import MAX_READ
from .shown import Shown
from .surface import APP
from .switch import Switching
from .task import Outcome, Task
from .worker import Worker

_NUDGE = 3  # pixels a neighbour may shift against the target, from rounding in a layout
_KEYBOARD = frozenset({"type", "key"})
# Doing one of these again on an unchanged screen is a model going round in circles.
_REPEATABLE = frozenset({"click", "set", "type", "click_at", "scroll", "paint"})

Ask = Callable[..., Awaitable[str | bool | None]]  # (kind, text), and all of it when the text is shortened
Closer = Callable[[Task, Action], Awaitable[Action]]


@dataclass(frozen=True)
class Refusal:
    """Why an action cannot run: `why` in one fixed word for the log, `text` for the model."""

    why: str
    text: str

    def __str__(self) -> str:
        return self.text


class Executor(OnScreen, Switching):
    """`ask(kind, text)` waits for the user: True/False/ALWAYS for "confirm", text for "question",
    and None when the user said something else instead."""

    def __init__(
        self, worker: Worker, events: Events, commands: CommandRegistry, ask: Ask, shown: Shown, *,
        careful: bool = False, eyes: Eyes | None = None, mode: str = modes.EDITS,
    ) -> None:  # fmt: skip
        if mode not in modes.MODES:
            raise ValueError(f"unknown permission mode {mode!r}")
        self._mode = mode
        self.worker = worker
        self.platform: Platform = worker.platform
        self.events = events
        self.commands = commands
        self.ask = ask
        self.shown = shown
        self.careful = careful
        self.eyes = eyes or Eyes(learn=False, closer=False)
        self.closer: Closer = _as_it_is  # a second look before a click by sight
        self.pause = 0.7
        self._before: Shot | None = None  # the window just before a click by sight
        self.lasting: set[str] = set()  # what a yes covers until Groundjump ends
        self._agreed: tuple[Task, safety.Verdict] | None = None  # the last yes
        self.surface = ""  # what the user chose the last time that it was not clear, see surface.py

    @property
    def convention(self) -> Convention | None:
        """How the current model points at pictures. None: it cannot."""
        return self.eyes.convention

    @property
    def mode(self) -> str:
        """How much to ask. Only the settings and the command line choose it, so there is no setter."""
        return self._mode

    async def perform(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        before = task.troubles
        outcome = await self._perform(task, action, snap)
        denied = outcome is Outcome.DENIED
        refused = task.troubles > before or denied
        task.trace.step(action.do + "!" * refused)
        if refused:
            task.trace.failed(action.do, "user_said_no" if denied else task.why)
        return outcome

    async def _perform(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        # Windows are found by title, not by id, so several can be placed in one reply.
        by_title = action.do == "window" and action.title
        if task.moved and action.do not in {"done", "say"} and not by_title:
            return Outcome.LOOK
        if action.do == "read" and reading.later(task, action, snap):
            return Outcome.LOOK
        try:
            if action.do in PASSIVE and action.do != "read":
                return await self._passive(task, action, snap)
            outcome = await self._active(task, action, snap)
        except Cancelled:
            task.note(f"{action.short()} -> interrupted by the user, possibly half done")
            return Outcome.LOOK
        except (PlatformError, CommandError) as exc:
            return task.trouble(f"{action.short()} -> failed: {exc}", whereabouts(exc).replace(" ", "_"))
        if outcome is Outcome.NEXT:
            if action.do not in {"read", "scroll"}:
                making.worked(task)
            if action.do != "read":  # reading between two useless steps is not getting on
                task.troubles = 0
            # After these the model has something new to read, and lines it has already
            # written are guesses about it.
            if self.careful or action.do in {"read", "scroll"}:
                return Outcome.LOOK
        return outcome

    # -------------------------------------------------------------- passive

    async def _passive(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        if action.do == "done":
            if not task.inbox and (objection := making.objection(task)):
                return task.trouble(f"done -> not yet: {objection}", "unfinished")
            if task.did and not task.inbox and alone.wanted(task.said) and not await self._approved(task, action.text):
                return Outcome.LOOK
            task.closing = action.text
            if not task.inbox:
                self.shown.card(action.text, snap.window.rect if snap.window else None)
            return Outcome.DONE
        if action.do == "say":
            self.shown.card(action.text, snap.window.rect if snap.window else None)
            self.events.emit("say", text=action.text)
            task.note(f"you told the user: {quote(action.text, 200)}")
        elif action.do == "look":
            if needless := look(task, aim.part(task, action, snap, self.convention)):
                return task.trouble(f"{action.short()} -> {needless}", "has_picture")
            return Outcome.LOOK
        elif action.do == "wait":
            if action.until or action.gone:
                return await watching.wait(self, task, action, snap)
            task.want_picture = task.want_picture or bool(task.picture)  # who waits on a picture wants to see what came of it
            with task.trace.span("wait"), suppress(TimeoutError):  # something new from the user ends it
                await asyncio.wait_for(task.redirected.wait(), action.ms / 1000)
            return Outcome.LOOK
        elif action.do == "label":
            self._label(task, action, snap)
        elif action.do in {"mark", "draw", "erase"}:
            return await self._draw(task, action, snap)
        elif action.do == "plan":
            if words := making.start(task, action.steps):
                self.events.emit("say", text=words)
        elif action.do == "tick":
            if wrong := making.tick(task, action.step, await self.worker.run(self.platform.snapshot)):
                return task.trouble(f"{action.short()} -> not done: {wrong}", "not_made")
            assert task.plan
            self.events.emit("say", text=f"{len(task.plan.made)} of {len(task.plan.parts)} parts made.")
        elif action.do == "text_size":
            task.note(f"{action.short()} -> {self.shown.resize(action.to)}")
        elif action.do == "ask":
            answer = await self.ask("question", action.text)
            if answer is None:
                return Outcome.LOOK
            task.said.append(str(answer))
            task.note(f"you asked: {quote(action.text, 200)}. The user answered: {quote(str(answer), 1000)}")
            return Outcome.LOOK
        return Outcome.NEXT

    # --------------------------------------------------------------- active

    async def _active(self, task: Task, action: Action, snap: Snapshot) -> Outcome:
        if action.do == "call":
            return await self._call(task, action, snap)
        if action.do == "repeat":
            return await reflex.repeat(self, task, action, snap)
        if action.do in {"open", "browse", "window", "focus_window"}:
            return await self._switch(task, action, snap)
        if action.do == "paint" and not await self._right_surface(task, action, APP, snap):
            return Outcome.LOOK

        asked = action  # what the model wrote, which is what the history and the check for going in circles use
        if action.x is not None:
            if self.convention is None:
                return task.trouble(f"{action.short()} -> not done: you cannot point at pictures. Use ids from the list, or say that you cannot go on", "cannot_point")
            if action.do == "click_at" and task.painted == task.painted_seen:
                action = await self.closer(task, action)
        if action.do in quiet.HANDS:
            with task.trace.span("quiet"):
                await self.worker.run(quiet.wait, self.platform, task.heard_at, task.action_token)
        with task.trace.span("check"):
            found = await self.worker.run(self._look_up, task, action, snap)
        by_sight = action.do == "paint" or action.x is not None
        if by_sight:  # the list does not show what comes of it, so the next turn gets a picture without asking
            task.want_picture = task.by_sight = True
        if isinstance(found, Refusal):
            return task.trouble(f"{asked.short()} -> not done: {found}", found.why)
        context = found
        # changing back to a colour used before is not going in circles
        what = f"{_fingerprint(asked, context.target)}|{task.painted}"
        attempt = (what, snap.signature())
        if action.do in _REPEATABLE and attempt in task.tried:
            return task.trouble(
                f"{asked.short()} -> not repeated: you already did exactly this on this screen. "
                'Do the next step, or write {"do":"done"} if the task is complete',
                "repeated",
            )
        verdict = safety.check(action, context)
        if verdict.level == safety.BLOCK:
            self.events.emit("say", text=f"I did not do that: {verdict.reason}.")
            return task.trouble(f"{action.short()} -> blocked for safety: {verdict.reason}", "blocked")
        if verdict.level == safety.CONFIRM and not verdict.lasting and reading.forgotten(task, what, snap):
            return task.trouble(
                f"{asked.short()} -> not repeated: you have just done exactly this, the user said yes to it and it worked. "
                'Write {"do":"done"} if that completes the order. Only if it has to happen twice, write it again',
                "forgotten",
            )

        target = context.target or (context.focused if action.do in _KEYBOARD else None)
        caption = _caption(action, target)
        if target and target.rect:
            self.events.highlight(target.rect, caption)
        spot = aim.spot(task, action, target, context.window, self.convention)
        self.events.pointer(spot)
        if verdict.level == safety.CONFIRM and not self.granted(task, verdict):
            answer = await self._confirm(task, verdict, context.window)
            if answer is None:
                return Outcome.LOOK
            if not answer:
                task.note(f"{action.short()} -> the user said no")
                return Outcome.DENIED
            again = await self.worker.run(self._look_up, task, action, snap)
            if isinstance(again, Refusal) or not _same(context, again):
                return task.trouble(f"{action.short()} -> not done: the screen changed while waiting for a yes", "changed_while_asking")
            context = again
            self.remember(task, verdict)
        elif self.careful:
            await asyncio.sleep(self.pause)

        self.events.status("acting", caption)
        with task.trace.span("act"):
            result = await self.worker.run(self._act, task, action, context, timeout=120)
        task.trace.mark("first_action")
        task.tried.add(attempt)
        task.fresh.append(attempt)
        confirmed = verdict.level == safety.CONFIRM and not verdict.lasting  # an edit may well come twice
        task.just_approved = reading.Approved(what, task.turns, reading.frame(snap)) if confirmed else None
        task.painted += action.do == "paint"
        if action.do == "click_at" and self._before and spot:
            task.clicked = self._before, spot
        if action.do == "click" and target:
            task.clicked_last = task.turns, target
        if action.do in {"click", "click_at"}:  # shown once it has really happened
            self.events.pointer(spot, action.how)
        elif action.do == "drag":
            self.events.pointer(spot, "left")
            self.events.pointer(aim.to_screen(task, action.to_x, action.to_y, self.convention), "left")
        # Ids change from screen to screen, so the history has to name what was acted on.
        named = f" on {target.describe()}" if target and action.do != "type" else ""
        task.note(f"{asked.short()}{named} -> {result}")
        return Outcome.NEXT

    def _look_up(self, task: Task, action: Action, snap: Snapshot) -> safety.Context | Refusal:
        """Worker thread. Returns the live context, or the reason the action cannot run."""
        window = self.platform.current_window()
        if window is None:
            return Refusal("no_window", "there is no window to act on")
        if snap.window and window.id != snap.window.id:
            return Refusal("other_window", "a different window is in front now")
        target: Element | None = None
        if action.id is not None:
            known = snap.by_id(action.id)
            if known is None:
                return Refusal("no_element", f"there is no element {action.id} on this screen")
            target = self.platform.refresh(known)
            if target is None or not target.same_target(known):
                return Refusal("gone", "that element is gone or has changed")
            if twins(known, snap.elements) and not self._same_place(known, target, snap):
                return Refusal("list_changed", f"the list around {target.describe()} changed, so it may not be the one you meant any more")
            if action.do in {"click", "set"} and not target.enabled:
                return Refusal("disabled", f"element {action.id} is {target.describe()}, and it is disabled")
            if action.do == "set" and "set" not in target.actions:
                if target.role == "edit":
                    return Refusal("read_only", f"{target.describe()} is read-only: the app fills it in. Press what makes it change")
                return Refusal("not_a_field", f"element {action.id} is {target.describe()}, not something I can set. Check the id")
        elif action.do in {"click_at", "drag", "paint"}:
            point = aim.to_screen(task, action.x, action.y, self.convention)
            if action.do == "paint" and (canvas := aim.marked(task, action, snap, window.rect, self.convention)):
                point = canvas.center
            if point is None:
                return Refusal("no_picture", "you had no picture to point at, or it was an old one")
            if task.shot is None or window.rect != task.shot.rect:
                return Refusal("window_moved", "the window moved since the picture was taken")
            if action.do != "paint" and task.shot and task.painted == task.painted_seen:
                self._before = self.platform.capture()
                if moved_on(task.shot, self._before, point):
                    return Refusal("looks_different", "that place looks different now from your picture")
            target = self.platform.element_at(*point)
            if action.do == "click_at" and not action.label and not safety.readable(target):
                # then the model's own words are all that the safety check has to go on
                return Refusal("no_label", 'nobody can tell what is there. Write it again, and say in "label" what it is')
            if action.do == "click_at" and target and _other_name(action.label, target):
                # A slip of the eye costs a turn, not a wrong click. Meant after all, it only takes the right name
                return Refusal(
                    "other_name", f"you pointed at {target.describe()}, which is not what you named. Point at another place, or name it as it is"
                )
        if action.do == "paint" and (button := self._button_in_the_way(task, action, snap, target, window)):
            return Refusal("button_in_the_way", f"a line would start on {button.describe()}, which is not part of the canvas")
        focused = self.platform.focused() if action.do in _KEYBOARD else None
        return safety.Context(snap, window, target, focused, said="\n".join(task.said), mode=self.mode)

    def _same_place(self, known: Element, live: Element, snap: Snapshot) -> bool:
        """Worker thread. A target with twins still has the same neighbours, in the same places around it."""
        for anchor in anchors(known, snap.elements):
            now = self.platform.refresh(anchor)
            if now is None or not now.same_target(anchor):
                return False
            if known.rect and live.rect and anchor.rect and now.rect:
                before = (known.rect.x - anchor.rect.x, known.rect.y - anchor.rect.y)
                after = (live.rect.x - now.rect.x, live.rect.y - now.rect.y)
                if max(abs(before[0] - after[0]), abs(before[1] - after[1])) > _NUDGE:
                    return False
        return True

    def _canvas(self, task: Task, action: Action, snap: Snapshot, target: Element | None, window: Window | None) -> Rect | None:
        canvas = target.rect if target and action.id is not None else aim.marked(task, action, snap, None, self.convention)
        return canvas.shared(window.rect) if canvas and window and window.rect else None

    def _button_in_the_way(
        self, task: Task, action: Action, snap: Snapshot, target: Element | None, window: Window
    ) -> Element | None:
        """The safety check looks at the middle of the canvas, so a line may not press anything else in it."""
        canvas = self._canvas(task, action, snap, target, window)
        if canvas is None:
            return None
        starts = [Rect(*stroke[0], 1, 1) for stroke in within(action.path, canvas)]
        others = (
            e for e in snap.elements
            if e.clickable and e.rect and e.id != action.id and not safety.is_canvas(e, canvas)
        )  # fmt: skip
        return next((e for e in others if any(e.rect.contains(start) for start in starts)), None)

    def _act(self, task: Task, action: Action, context: safety.Context) -> str:
        """Worker thread. Every branch takes the token, so stop and redirect reach it."""
        platform, token, target = self.platform, task.action_token, context.target
        token.check()
        if action.do == "click":
            platform.click(target, action.how, token)
        elif action.do == "set":
            platform.set_text(target, action.text, token)
        elif action.do == "type":
            platform.type_text(action.text, token)
        elif action.do == "key":
            platform.press(action.keys, action.times, token)
        elif action.do == "scroll":
            platform.scroll(action.dir, action.amount, target, token)
        elif action.do == "read":
            text = platform.read_text(target)
            listed = context.snapshot.by_id(action.id)  # as the model saw it, not as it is now
            known = ". The list already showed all of that, so do not read it again" if listed and text == listed.value else ""
            return "data from the screen: " + quote(text, MAX_READ) + known
        elif action.do == "click_at":
            platform.click_at(*aim.to_screen(task, action.x, action.y, self.convention), action.how, token)
        elif action.do == "drag":
            start = aim.to_screen(task, action.x, action.y, self.convention)
            end = aim.to_screen(task, action.to_x, action.to_y, self.convention)
            platform.drag(*start, *end, token)
        elif action.do == "paint":
            canvas = self._canvas(task, action, context.snapshot, target, context.window)
            if canvas is None:
                raise PlatformError("there is no canvas to draw on")
            platform.paint(within(action.path, canvas), token)
            return "drawn in the app. The list of elements does not show it"
        else:
            raise PlatformError(f"{action.do} is not supported here")
        return "ok"

    # -------------------------------------------------------------- helpers

    def granted(self, task: Task, verdict: safety.Verdict) -> bool:
        if verdict.category == "edit" and verdict.sure and alone.wanted(task.said):
            return True  # the order itself was the yes, see alone.py
        return verdict.grant in task.grants or bool({verdict.grant, verdict.standing} & self.lasting)

    def remember(self, task: Task, verdict: safety.Verdict) -> None:
        """The user said yes."""
        if verdict.grant:
            (self.lasting if verdict.lasting else task.grants).add(verdict.grant)

    async def _approved(self, task: Task, text: str) -> bool:
        """The one approval at the end. What the user wants changed becomes an order in the same task."""
        parts = f"{len(task.plan.made)} of {len(task.plan.parts)} parts are made. " if task.plan else ""
        answer = await self.ask("confirm", f"I am finished. {f'{text} ' if text else ''}{parts}Are you happy with it?")
        if answer is None:
            return False  # a new order, which is already waiting
        if answer is False:
            change = await self.ask("question", "What should I change?")
            if change is None:
                return False
            if not is_no(str(change)) and normalise_words(str(change)) not in {"nothing", "never mind", "nevermind"}:
                task.inbox.append(str(change))
                return False
        return True

    async def _confirm(self, task: Task, verdict: safety.Verdict, window: Window | None, first: str = "") -> bool | None:
        """`first`: what the user has to know before the question."""
        where = f' (in "{window.title}")' if window and window.title not in verdict.reason else ""
        # A model that lost its place may ask to send twice. Say so, so the user can tell.
        again = "You already said yes to this once. Do it again: " if verdict.reason in task.approved else "OK to "
        full = (f"{first}{again}{verdict.detail}{where}?",) if verdict.detail else ()
        answer = await self.ask("confirm", f"{first}{again}{verdict.reason}{where}?", *full, about=verdict.category)
        if answer is True or answer == ALWAYS:
            task.approved.add(verdict.reason)
            self._agreed = task, verdict
            if answer == ALWAYS:
                self.no_more(task)
            return True
        return False if answer is False else None

    def no_more(self, task: Task) -> bool:
        """ "Don't ask me again", about the last yes in this order. False when there was none."""
        if self._agreed is None or self._agreed[0] is not task:
            return False
        verdict = self._agreed[1]
        if verdict.standing:
            self.lasting.add(verdict.standing)
            text = "OK. I will not ask about steps like that here again, until you quit."
        else:
            text = "OK, this once. I always ask before a step like that, so I will ask again next time."
        self.events.emit("say", text=text)
        return True


def _other_name(label: str, target: Element) -> bool:
    """The name of what is under the pointer, when it is clearly not what the model says it is clicking."""
    name, said = set(normalise(target.title).split()), set(normalise(label).split())
    if not name or not said or name <= said or said <= name or score(normalise(label), normalise(target.title)) >= ACCEPT:
        return False
    return True


async def _as_it_is(task: Task, action: Action) -> Action:
    return action


def _fingerprint(action: Action, target: Element | None) -> str:
    """The action with the element's identity in place of its number, which can change. The place
    tells twins apart: a second "Delete" button on the next row is not the same step again."""
    return f"{replace(action, id=None)}|{target.describe() if target else ''}|{target.rect if target else ''}"


def _caption(action: Action, target: Element | None) -> str:
    name = target.title if target else action.label
    if action.do in {"click", "click_at"}:
        return f"Press {name or 'here'}"
    if action.do == "set" and target and target.role == "slider":
        return f"Move {name or 'the slider'}"
    if action.do in {"set", "type"}:
        return f"Type into {name}" if name else "Type"
    if action.do == "key":
        return f"Press {action.keys}"
    if action.do == "scroll":
        return f"Scroll {action.dir}"
    if action.do == "paint":
        return "Draw in the app"
    return action.do.capitalize()


def _same(before: safety.Context, after: safety.Context) -> bool:
    for old, new in ((before.target, after.target), (before.focused, after.focused)):
        if (old is None) != (new is None) or (old and new and not old.same_target(new)):
            return False
    return True

