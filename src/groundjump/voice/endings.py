"""Is the user still in the middle of a sentence? Pure.

People pause to think: "open up a blank ... notepad". The same pause ends "scroll down". How long to
wait for more therefore depends on the words so far, not on one fixed time:

- an order that is clear and can be carried out as it is does not wait at all;
- one that cannot end here ("put this on the", "could you", "format") waits long;
- anything else, such as a longer request for the model, waits a moment.

Whisper writes a full stop after half a sentence too, so only its "..." and "," mean something.
"""

from __future__ import annotations

import re

from ..core.fastpath import clean, is_no, is_stop, is_yes, normalise_words

A_MOMENT, LONG = 0.4, 2.5  # seconds, on top of the pause that has already passed

_ARTICLES = set("a an the my your his her their our its some any every each".split())
_JOINING = set("and or but because if so than then while when plus using called named saying titled".split())
_PREPOSITIONS = set(
    "to of in on with into onto for from at by about as under over between beside behind through around inside like near".split()
)
_MODAL = set("can could would will should shall may might is are was were am be i we lets let".split())
# "a blank ...", but not "the other", which can be the end
_DESCRIBING = set("blank new short long small big large little nice quick simple good different second third first next last".split())
_NEEDS_MORE = set(
    "open press click tap type write set change make put move draw sketch create format add insert give tell show find "
    "launch start circle underline rename turn switch bring use email message remind highlight replace translate summarise "
    "summarize explain read choose select drag play".split()
)
_PHRASAL = set("zoom log sign turn switch carry go hold keep come plug move hang fill step".split())
_QUESTION = set("what whats who whos where wheres which how why when".split())
_OPENING = re.compile(
    r"(?:(?:ok|okay|hey|so|well|um|uh|please|now|right|just|and|also|then|can|could|would|will|you|i|want|need|would like|like|id|"
    r"to|lets|let|me|us|maybe|actually|see) ?)+"
)
_DICTATION = re.compile(r"^(?:type|write|dictate|set|change|say|tell)\b")
_GOES_ON = re.compile(r"^(?:using|with|without|in|into|inside|on|onto|to|for|from|by|at|about|as|of|which|because|until|so that|that)\b")


def only_an_opening(text: str) -> bool:
    """ "Could you ..." and nothing more: there is no order in it yet."""
    return bool(_OPENING.fullmatch(normalise_words(text)))


def unfinished(text: str) -> bool:
    """The sentence cannot end here."""
    if is_stop(text) or is_yes(text) or is_no(text):
        return False
    if re.search(r"(?:\.\.+|…|,|-|:)\s*$", text):
        return True
    words = normalise_words(clean(text)).split()
    if not words or only_an_opening(text):
        return True
    first, last = words[0], words[-1]
    if len(words) == 1:
        return first in _NEEDS_MORE or first in _ARTICLES | _JOINING | _PREPOSITIONS | _MODAL
    if last in _ARTICLES | _JOINING:
        return True
    if last in _PREPOSITIONS:  # "zoom in", "turn it on", "what is this for"
        return not (first in _QUESTION or (first in _PHRASAL and last in {"in", "on", "over", "by", "through"}))
    return last in _DESCRIBING and words[-2] in _ARTICLES


def patience(text: str, known: bool) -> float:
    """Seconds to wait for more. `known`: this is a simple order that can be carried out right now."""
    if is_stop(text) or is_yes(text) or is_no(text):
        return 0.0
    if unfinished(text):
        return LONG
    return 0.0 if known and not _DICTATION.match(normalise_words(clean(text))) else A_MOMENT


def goes_on(text: str) -> bool:
    """This is the rest of a sentence, not a new order: "using Markdown in the notepad"."""
    return bool(_GOES_ON.match(normalise_words(text)))
