"""Decides whether speech from an open microphone was meant for Groundjump.

An order starts with the name. After that there is a short window in which the name can be left
out, so a conversation feels natural: "Groundjump, press Save" ... "and scroll down". The window
also opens when Groundjump asks something. It always closes by itself, so talk in the room (or a
"yes" to somebody else) cannot steer a task or approve an action later on.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from difflib import SequenceMatcher

from ..core import answers
from ..core.fastpath import is_stop, normalise_words
from .endings import only_an_opening

WINDOW_SECONDS = 10.0
# What Whisper tends to write for breathing, clicks and music, and what people say to nobody in particular.
_CHATTER = re.compile(
    r"(?:(?:you|so|oh|ah|u[hm]+|e(?:r|rm)+|h?m+|mm ?hmm?|uh ?huh|wow|ok|okay|yeah|yep|alright|right|great|nice|cool|lovely|perfect|brilliant|"
    r"cheers|(?:im )?sorry|bye|goodbye|see you(?: (?:later|soon|next time|in the next (?:one|video)))?|"
    r"(?:many )?thanks|thank you|(?:very|so) much|a lot|for watching|(?:please )?(?:like and )?subscribe(?: to (?:my|the) channel)?) ?)+"
)


_OPENERS = set("hey hay hi hello yo ok okay oh so um uh erm er and now right please alright then well excuse me no".split())


def is_chatter(text: str) -> bool:
    """ "Thank you. Thank you.", "okay", "mm-hmm": no order, and no reason to interrupt one."""
    return bool(_CHATTER.fullmatch(normalise_words(text)))


def _skeleton(text: str) -> str:
    """How a word sounds, roughly: no vowels, and no difference between letters that get mixed up."""
    letters = re.sub(r"[aeiouyhw\W_]", "", text.casefold()).translate(str.maketrans("dbzcqg", "tpskkk"))
    return re.sub(r"(.)\1+", r"\1", letters)


def addressed(text: str, name: str) -> str | None:
    """What was said after the name, "" for only the name, or None when the name is missing.

    Compares sounds, not spelling, because Whisper also writes "ground jump", "Grand jump" or, for
    "hey Groundjump", "Haygroundjump"."""
    words = list(re.finditer(r"\w+", text))
    while words and words[0][0].casefold() in _OPENERS:
        words = words[1:]
    wanted = _skeleton(name)
    by_sound = len(wanted) > 4
    best, end = 0.84, None
    for count in range(1, min(4, len(words)) + 1):
        joined = "".join(word[0] for word in words[:count])
        if by_sound:
            heard, target = _skeleton(joined), wanted
        else:  # too short to go by sound: "Mary" and "more" would be the same
            heard, target = joined.casefold(), "".join(re.findall(r"\w+", name.casefold()))
        ratio = SequenceMatcher(None, heard, target).ratio()
        # "Gran jumped in the car" is about somebody else, "ground jumped, scroll down" is not
        told = re.match(r"\w*ed\s+\w", text[words[count - 1].start():]) and not name.casefold().endswith("ed")
        if ratio > best and abs(len(heard) - len(target)) < 2 and not told:
            best, end = ratio, words[count - 1].end()
    if end is None:
        return None
    rest = text[end:].lstrip(" ,.:;!?-").strip()
    again = addressed(rest, name) if rest else None  # "Groundjump. Groundjump, stop."
    return rest if again is None else again


def called_last(text: str, name: str) -> str | None:
    """What was said before the name, for "scroll down, Groundjump". None when it does not end like that."""
    order, comma, last = text.rpartition(",")
    return order.strip() if comma and order.strip() and addressed(last, name) == "" else None


def only_a_misheard_name(text: str, name: str) -> bool:
    """ "Brown jump" on its own. Looser than `addressed`, so it may only prevent an order, never give one."""
    heard, target = _skeleton(text), _skeleton(name)
    close = SequenceMatcher(None, heard, target).ratio() > 0.7 and abs(len(heard) - len(target)) < 2
    return len(target) > 4 and len(text.split()) < 3 and close


class Attention:
    def __init__(
        self,
        name: str,
        clock: Callable[[], float] = time.monotonic,
        *,
        on_wake: Callable[[], None] = lambda: None,
        on_ignored: Callable[[str], None] = lambda text: None,
    ) -> None:
        """`on_wake`: only the name was said. `on_ignored`: this was said without the name."""
        self.name = name
        self._on_wake, self._on_ignored = on_wake, on_ignored
        self._clock = clock
        self._until = 0.0

    def wake(self) -> None:
        """For the next few seconds the name is not needed."""
        self._until = self._clock() + WINDOW_SECONDS

    def order(self, text: str, *, confirming: bool = False, asking: bool = False) -> str | None:
        """The order in `text`, or None. `confirming` means a yes or no is being waited for, and
        `asking` an answer of any kind."""
        order, then = self._judge(text, confirming, asking, awake=False)
        if then in {"wake", "call"}:
            self.wake()
        if then == "call":
            self._on_wake()
        elif then == "ignored":
            self._on_ignored(text)
        return order

    def peek(self, text: str, *, confirming: bool = False, asking: bool = False, awake: bool = False) -> str | None:
        """What `order` would give now, with no side effects: for words that may be thrown away.
        `awake`: count the window as open, as `order` would after a `wake`."""
        return self._judge(text, confirming, asking, awake=awake)[0]

    def _judge(self, text: str, confirming: bool, asking: bool, *, awake: bool) -> tuple[str | None, str]:
        """(order, what to do then): "" nothing, "wake", "call" (wake and say so) or "ignored"."""
        if is_stop(text):  # always counts, because stopping by mistake is cheap
            return text, ""
        if confirming and answers.names(text, self.name) and answers.reply(text, self.name) is not None:
            return answers.without_name(text, self.name), "wake"  # "yes and then Bob". So it is not for somebody else
        named = addressed(text, self.name)
        if named is None:
            named = called_last(text, self.name)
        answer = (confirming or asking) and answers.reply(named or text) is not None
        if named is not None:
            if not named or (is_chatter(named) and not answer and not only_an_opening(named)):
                return None, "call"
            return named, "wake"
        if is_chatter(text) and not answer:
            return None, ""
        if (self._clock() > self._until and not awake) or (confirming and answers.reply(text) is None):
            return None, "ignored"
        if only_a_misheard_name(text, self.name):
            return None, "call"
        return text, "wake"
