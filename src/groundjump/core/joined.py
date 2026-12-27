"""Two simple orders in one sentence, joined by "and" or a comma: "open Chrome and go to YouTube". Pure.

"then" always begins a new step, see fastpath.split_steps. "And" does not: it is also inside names ("Save and close"),
in searches ("salt and pepper") and in text to type. So a step is only cut in two when the model would get it otherwise,
and when all of this holds:

- the words after the joint begin an order, and are more than a bare verb;
- the words before it are a simple order on this screen;
- nothing on screen has a name with that joint in it;
- the sentence has no condition, correction or "not" in it, because those can be about the first half too;
- after words to type or to set, the second half presses a key or something that is on screen now: "type hello and press enter".
  Anything else may still be text, as in "type rock and open the door", so the model gets it;
- nothing is to be typed or set in the second half with more words joined to it, because no one can tell where that text ends.

The second half is planned later, on the screen that the first half leaves. If it is not simple, the model gets the
whole order and is told what ran already, as after "then".
"""

from __future__ import annotations

import re
from collections.abc import Callable

from .ahead import DOUBT, JOINT
from .elements import Snapshot
from .fastpath import clean, is_whole, normalise_words, opens_an_order, plan
from .matching import normalise

_WRITES = re.compile(r"\b(?:type|dictate|set|change)\b", re.I)
_PRESSES = re.compile(r"(?:press|click|hit|tap|push)\b", re.I)


def halves(step: str, snap: Snapshot, shortcuts: dict[str, str], has_app: Callable[[str], bool]) -> tuple[str, str] | None:
    """(the order to do now, the rest), for a step that is not a simple order as a whole."""
    if DOUBT.search(step.replace("’", "'")):
        return None
    for joint in JOINT.finditer(step):
        first, rest = step[: joint.start()].strip(" ,"), step[joint.end() :].strip()
        if not _begins(rest):
            continue
        if _in_a_name(first, joint[0], rest, snap) or _endless(rest) or not plan(first, snap, shortcuts, has_app):
            return None
        if _WRITES.match(clean(first)) and not (_PRESSES.match(clean(rest)) and plan(rest, snap, shortcuts, has_app)):
            return None
        return first, rest
    return None


def _begins(rest: str) -> bool:
    piece = normalise_words(clean(JOINT.split(rest, maxsplit=1)[0]))
    first, _, more = piece.partition(" ")
    return bool(first) and opens_an_order(first) and (bool(more) or is_whole(piece))


def _in_a_name(first: str, joint: str, rest: str, snap: Snapshot) -> bool:
    if not first:
        return False
    around = f" {normalise(first.split()[-1] + joint + rest.split()[0])} "
    names = [*(e.name for e in snap.elements), *(w.title for w in snap.windows)]
    return any(around in f" {normalise(name)} " for name in names)


def _endless(rest: str) -> bool:
    writes = _WRITES.search(rest)
    return bool(writes and JOINT.search(rest, writes.end()))
