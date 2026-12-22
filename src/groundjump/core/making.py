"""Work that has to be built, such as a presentation or a report: a plan that lasts, and a second look at "done". Pure.

A model sees only the screen and its own past steps. So one filled slide looked like the finished presentation, and nobody
objected. Now it writes the parts down first, as an outline: a small model that plans whole texts makes them thin, and then
only copies them. The list is shown to it in every turn, and:

- a part is ticked only after something was done for it, and not while the screen shows an empty placeholder;
- "done" with parts missing is questioned, as is "done" without a plan when the order is for such a work;
- "done" in the same reply as the last tick waits until the model has seen that part on the screen;
- the same objection comes once. A model that insists is believed, so nothing here can keep a task from ending.

The user's newest words win: a new plan replaces the old one, and keeps the ticks of the parts that stay the same.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .elements import quote
from .fastpath import normalise_words

if TYPE_CHECKING:
    from .elements import Snapshot
    from .task import Task

TURNS_PER_PART = 8  # on top of the usual limit of a task
_VERB = r"(?:make|create|build|write|prepare|put together|draft|design|produce|generate|do|need|want|give me)"
_WORK = (
    r"(?:presentations?|(?:slide ?|pitch ?)?decks?|slides|slide ?shows?|power ?points?|keynotes?|reports?|essays?|proposals?|business plans?|"
    r"brochures?|newsletters?|handouts?|white ?papers?|case stud(?:y|ies)|spreadsheets?)"
)
# "I want to close all presentations", "do you see a report" and "make sure all slides fit" make nothing.
# "make the slides bigger" changes a work that is there, and "a blank presentation" is only opened
_MAKES = re.compile(rf"\b{_VERB} (?!(?:to|you|we|i|they|sure)\b)(?:(?!(?:the|this|that|these|those|my|it|blank|empty|copy)\b)\w+ ){{0,6}}?{_WORK}\b(?! (?:bigger|smaller|full))")
_SLIDES = re.compile(r"\b(?:presentations?|decks?|slidedecks?|slides|slide ?shows?|power ?points?|keynotes?)\b")

_PLACEHOLDER = re.compile(r"\b(?:click|tap|double-click|type) (?:here )?to (?:add|enter|edit|insert)\b|\bplaceholder\b", re.I)

_FIRST = (
    'This order is for something to be made, and it has to be complete, not a start. First write a "plan": an outline, with the heading of '
    "every part and what it is about. The full text comes when you make that part. Go on with part 1 in "
    'the same reply, and "tick" it once it is filled in. If the user gave no subject, ask for it. Never make up facts about the user or their company'
)
_DECK = (
    "Unless the user says otherwise, a presentation has 6 to 8 slides: a title, one idea on each slide after it, and an ending. Each has a "
    "heading and 3 to 5 specific points. A heading alone is not a slide"
)
_PLACE = (
    "It needs a slide of its own: if the slide on the screen has text already, add one new slide, never several at once, and end your reply. "
    "Never write over a part that is made"
)
_POINTS = ": 3 to 5 specific points with facts in them, each a short line of its own (\\n between them), not one sentence"


@dataclass
class Plan:
    parts: list[str]
    made: set[int] = field(default_factory=set)  # indexes into parts
    worked: int = 0  # the last turn in which something was done
    ticked: int = 0  # the last turn in which a part was ticked
    doubted: set[int] = field(default_factory=set)  # parts whose tick was refused because of something empty

    @property
    def left(self) -> list[int]:
        return [n for n in range(len(self.parts)) if n not in self.made]


def is_work(orders: list[str]) -> bool:
    """Whether the user wants something made that has several parts."""
    return any(_MAKES.search(normalise_words(order)) for order in orders)


def _is_deck(task: Task) -> bool:
    return any(_SLIDES.search(normalise_words(goal)) for goal in task.goals)


def start(task: Task, parts: tuple[str, ...]) -> str:
    """Take a plan from the model. Returns words for the user."""
    old = task.plan
    made = {old.parts[n] for n in old.made} if old else set()
    # work done under the old plan still counts for a tick in the new one
    worked, ticked = (old.worked, old.ticked) if old else (0, task.turns)
    task.plan = Plan(list(parts), {n for n, part in enumerate(parts) if part in made}, worked, ticked)
    task.note(f"you wrote a plan with {len(parts)} parts")
    return f"I will make {len(parts)} parts." if len(parts) > 1 else ""


def tick(task: Task, number: int, now: Snapshot) -> str:
    """Mark a part as made. Returns what is wrong with that, or "". `now`: the screen, read after the last step."""
    plan = task.plan
    if plan is None or not 1 <= number <= len(plan.parts):
        return "there is no such part in your plan"
    if plan.worked < plan.ticked and plan.ticked != task.turns or not plan.worked:
        return "nothing was done since the last one. Make this part first"
    empty = [quote(e.name, 60) for e in now.elements if "set" in e.actions and not e.value.strip() and _PLACEHOLDER.search(e.name)]
    if empty and number not in plan.doubted:  # once, because a box may be left empty on purpose
        plan.doubted.add(number)
        return f"still empty on the screen: {', '.join(empty[:5])}. Fill that in, or remove it"
    plan.made.add(number - 1)
    plan.ticked = task.turns
    return ""


def worked(task: Task) -> None:
    """Something was done on the computer."""
    task.did = True
    if task.plan:
        task.plan.worked = task.turns


def resumed(task: Task, old: Task) -> None:
    """Go on with the plan of a stopped order. Turns are counted anew, but a part that was filled in and not ticked yet can
    still be ticked. Otherwise the model would have to make it twice."""
    task.did, task.plan = old.did, old.plan
    if plan := task.plan:
        plan.worked, plan.ticked = int(plan.worked > 0 and plan.worked >= plan.ticked), 0


def objection(task: Task) -> str:
    """Why "done" is not taken yet, or ""."""
    plan = task.plan
    if plan is None:
        now = "no plan" if task.did and is_work(task.goals) else ""
        text = "you made this without a plan. Is it complete, with every part filled in? If not, write a plan of what is missing and make that"
    elif not plan.left and plan.ticked == task.turns:  # it has not seen the last part on the screen yet
        now = "unseen"
        text = "look at the screen first. Is any heading or text box still empty, or anything there twice? Put that right, also on earlier parts"
    else:
        now = f"left {plan.left}" if plan.left else ""
        text = f"these parts of your plan are not ticked: {', '.join(str(n + 1) for n in plan.left)}. Make them, or tick what is there already"
    if not now or now == task.objected:
        return ""
    task.objected = now
    return f'{text}. If you cannot, or if the user no longer wants it, write "done" again and say so in "text"'


def notes(task: Task) -> str:
    """What the model is told about it in this turn."""
    plan = task.plan
    if plan is None:
        if not is_work(task.goals):
            return ""
        return f"{_FIRST}. {_DECK}." if _is_deck(task) else f"{_FIRST}."
    lines = ["Your plan, where [x] is made:"]
    lines += [f"{n + 1}. [{'x' if n in plan.made else ' '}] {part}" for n, part in enumerate(plan.parts)]
    if plan.left:
        lines.append(f'If part {plan.left[0] + 1} is there already, only "tick" it. Do not make it twice.')
        lines.append(
            f"Go on with part {plan.left[0] + 1}. {_PLACE if _is_deck(task) else 'Never write over a part that is made'}. The plan is only the outline: now write its full text, with more in it than the plan says"
            f"{_POINTS if _is_deck(task) else ''}. Fill in the heading and the text, then \"tick\" it. Write all the lines you already know at once"
        )
    else:
        lines.append('Every part is made. If the screen shows an empty placeholder or text that does not fit, put that right. Then write "done".')
    return "\n".join(lines)
