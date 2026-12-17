"""Which step of a sentence may run while the user is still saying the rest of it. Pure.

"Open Notepad and then write a poem": once "and then" has been said, the first step is complete, whatever
comes next. So it may run at once, if it is harmless. Both halves of that are strict:

- complete: the words after it show that the next step has begun. The end of what was heard so far is never
  enough, because "open Notepad" can become "open Notepad plus plus";
- harmless: it only opens an app, brings a window to the front or scrolls. Everything that sends, deletes, types,
  presses, pays, opens an address or could need a yes waits for the end of the sentence.

A sentence that corrects itself ("open Notepad, no, ...") or is about a condition ("when it is done, ...") never
starts early. A correction that comes after the step has run is for the whole sentence to sort out: see talking.py.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from .actions import Action
from .elements import Snapshot
from .fastpath import clean, is_stop, normalise_words, opens_an_order, plan, split_steps
from .safety import ALLOW, Context, check, risky

HARMLESS = frozenset({"open", "focus_window", "scroll"})
# "and" and a comma can also be inside a name, so after those the next word has to begin an order
_NEXT = re.compile(r"\s*(?:,\s*)?\b(?:and\s+then|then)\b[\s,]*|\s*,\s*(?:and\s+)?|\s+and\s+", re.I)
_CERTAIN = re.compile(r"\bthen\b", re.I)
_DOUBT = re.compile(
    r"\b(?:no|nope|not|dont|don't|never|actually|sorry|wait|hang on|hold on|i mean|i meant|instead|rather|stop|cancel|forget|"
    r"if|unless|when|once|after|before|until|as soon as)\b", re.I)  # fmt: skip
_PROGRAM = re.compile(r"\b(?:setup|install(?:er)?|uninstall(?:er)?|update(?:r)?|reset|shut ?down|restart|log ?off|sign ?out)\b", re.I)


def first_step(heard: str) -> str:
    """The first step of a sentence that may still be going on, or "" while it is not clear that it is complete."""
    if _DOUBT.search(heard.replace("’", "'")):
        return ""
    for joint in _NEXT.finditer(heard):
        after = re.match(r"\w+", heard[joint.end() :])
        if _CERTAIN.search(joint[0]) or (after and opens_an_order(after[0].casefold())):
            return heard[: joint.start()].strip(" ,")
    return ""


def harmless(actions: list[Action] | None, snap: Snapshot) -> bool:
    """One action that loses nothing when it turns out to be the wrong one, and that the safety check lets pass."""
    if not actions or len(actions) != 1 or actions[0].do not in HARMLESS:
        return False
    action = actions[0]
    if action.do == "open" and (risky(action.app, "button") or _PROGRAM.search(action.app)):
        return False
    # with no window, which also means that the screen has not been read yet, the check refuses to scroll
    return check(action, Context(snap, snap.window)).level == ALLOW


def early_plan(step: str, snap: Snapshot, shortcuts: dict[str, str], has_app: Callable[[str], bool]) -> list[Action] | None:
    """The action for this step, if it may run before the sentence has ended."""
    actions = plan(step, snap, shortcuts, has_app) if step else None
    return actions if harmless(actions, snap) else None


def rest_of(sentence: str, done: str) -> list[str] | None:
    """The steps after the one that has run already. None when the sentence turned out to begin differently, so
    that the step in it, if there is one, is not the one that ran."""
    wanted = normalise_words(clean(done))
    for joint in _NEXT.finditer(sentence):
        if normalise_words(clean(sentence[: joint.start()])) == wanted:
            rest = sentence[joint.end() :].strip()
            return split_steps(rest) if re.search(r"\w", rest) and not is_stop(rest) else []
    return [] if normalise_words(clean(sentence)) == wanted else None
