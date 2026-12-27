"""What the user's words mean while a yes or no is being waited for. Pure, and strict.

A whole sentence has to be an answer. One word more, such as "yes and open Notepad", makes it an order, because a
yes lets something happen that cannot be taken back. Only the assistant's own name may be in it as well: people say
"yes, Bob", and "yes and then Bob" is one that trails off. "Yes and Bob" is not, since it can mean a person.
"""

from __future__ import annotations

import re

from .fastpath import AGREE, REFUSE, SENDS, is_no, is_yes, normalise_words

ALWAYS = "always"  # yes, and no more questions like this one

_IT = r"(?:this|that|it|these|those|them)"
_WHEN = r"(?:again|any ?more|every time|each time|all the time|next time)"
_NOT = r"(?:dont|do not|never|(?:you )?(?:dont|do not) (?:need|have) to|(?:theres |there is )?no need to)"
_STANDING = (
    rf"(?:{_NOT} (?:keep )?ask(?:ing)?(?: me)?(?: (?:for permission|to confirm))?(?: (?:about |for )?{_IT})? {_WHEN}(?: (?:about |for )?{_IT})?"
    rf"|stop asking(?: me)?(?: (?:about )?{_IT})?(?: {_WHEN})?"
    rf"|always(?: yes| (?:allow|do) {_IT})?|yes always|yes to all(?: of {_IT})?)"
)
_FILL = rf"(?:{AGREE}|and|but|just|please|then|so|thanks|thank you)"
_ALWAYS = re.compile(rf"(?:{_FILL} )*{_STANDING}(?: {_FILL})*")
_NEVER = re.compile(rf"{REFUSE}(?: (?:and|please))* {_STANDING}(?: please)?")


def answer(text: str, name: str, about: str) -> bool | str | None:
    """What this says to the question that is open. `about`: the category of that, see safety.Verdict. "Send it" agrees
    to sending. To "OK to close Mail?" it is a new order."""
    said = reply(text, name)
    return None if said and about != "send" and f" {SENDS} " in f" {without_name(text, name)} " else said


def reply(text: str, name: str = "") -> bool | str | None:
    """True, False, ALWAYS, or None when this is something else, such as a new order. Whether it sounds like an answer:
    before anything is done, `answer` has to agree."""
    said = without_name(text, name)
    if is_no(said) or _NEVER.fullmatch(said):  # "no, and don't ask me again" allows nothing
        return False
    if _ALWAYS.fullmatch(said):
        return ALWAYS
    return True if is_yes(said) else None


def names(text: str, name: str) -> bool:
    """Whether the assistant's name is in it, as it is written."""
    called = normalise_words(name)
    return bool(called) and f" {called} " in f" {normalise_words(text)} "


def without_name(text: str, name: str) -> str:
    """The words without the name, and without the "and then" of a sentence that ends in it. In the middle the name
    only goes after a yes or no, as in "yes, Bob, please": "don't ask Bob again" is about somebody."""
    words, called = normalise_words(text), normalise_words(name)
    if not names(text, name):
        return words
    words = re.sub(rf"^{re.escape(called)} | (?:and then )?{re.escape(called)}$", "", words)
    before, found, after = words.partition(f" {called} ")
    return f"{before} {after}" if found and (is_yes(before) or is_no(before)) else words
