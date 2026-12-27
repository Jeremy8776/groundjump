"""Words to write, or an instruction about them? "Type hello" is text. "Type my name" and "type hello in the search box" are not. Pure.

The fast path writes only what is clearly text. Everything here answers "may this be an instruction?", and one yes sends the order to the
model, which can still write the words as they are. The other mistake cannot be put right: the instruction ends up in the document.

What stays text: "first this then that", "salt and pepper", "I live in the city", "my name is Bob", "this is great", "on my way",
"call me now".
"""

from __future__ import annotations

import re
from collections.abc import Callable

from .arrange import find_window
from .elements import Snapshot
from .matching import find

# "... and press enter": more to do after the text
_MORE = re.compile(
    r"(?:,|;|\.|\band\b|\bthen\b)\s*(?:then\s+|also\s+)*(?:press|click|hit|tap|push|send|submit|save|enter|open|close|copy|paste|cut|select|scroll|go to|go back|"
    r"switch|delete|undo|print|make it|make that|put it|put that|move it|move to|format|underline|highlight|search|set|change|type)\b", re.I)  # fmt: skip
_AND_SET = re.compile(r"(?:,|\band\b|\bthen\b)\s*(?:the\s+)?[\w-]+(?:\s+[\w-]+)?\s+to\s+\S", re.I)  # "hello and title to bye"

_IT = r"(?:it|that|this|them|those|these|the same(?: thing)?)"
_MINE = (
    r"(?:my|your|his|her|our|their) (?:[\w]+ ){0,2}(?:names?|surname|initials|e ?mails?|address(?:es)?|phone|mobile|numbers?|postcode|birthdays?|"
    r"date of birth|age|company|employer|job title|title|signature|details|password|pin|website|url|username|handle)"
)
_LOOKED_UP = (
    r"(?:(?:the|todays|tomorrows|yesterdays|this) (?:\w+ ){0,3}(?:time|day|week|month|year|weekday)|"  # "a new day" is text
    r"(?:the|todays|tomorrows|yesterdays|this|a|an) (?:\w+ ){0,3}(?:date|answer|result|results|total|sum|average|"
    r"number|code|password|link|url|address|name|title|caption|quote|translation|weather|temperature|definition))(?: (?:of|for|from|in|on|to|today|here) ?.*)?"
)
# "the word hello", "a comma": what to write is described, not said
_NAMED = (
    r"(?:the (?:words?|letters?|numbers?|figures?|digits?|phrase|sentence|symbol|character)\b.*"
    r"|(?:an? |the )?(?:comma|full stop|period|question mark|exclamation mark|colon|semicolon|dash|hyphen|space|new line|newline|line break|tab|"
    r"(?:at|pound|euro|dollar|percent|hash|plus|minus|degree|copyright) (?:sign|symbol)|smiley(?: face)?|emoji|bullet(?: point)?|(?:open |close )?brackets?))"
)
_VAGUE = r"(?:something|anything|whatever|some|any|random)\b.*|(?:\d+|a few|a hundred|a thousand|several) (?:random )?(?:words?|lines?|sentences?|paragraphs?)\b.*"
_SAID = r"what (?:i|you|he|she|it|they|we|the \w+) (?:\w+ ){0,3}(?:said|say|says|wrote|copied|selected|told|typed|have|see|reads|show|shows|means?)\b.*"
_REFERS = re.compile(
    rf"{_IT}(?: (?:again|here|there|out|up|below|above|underneath|now|once more|for me|(?:in|into|on|as|to|at) .*|\w+ times|twice))*"
    rf"|{_MINE}|{_LOOKED_UP}|{_NAMED}|{_VAGUE}|{_SAID}|.*\b(?:words|lines|sentences|paragraphs) (?:about|on|describing)\b.*"
)
_PLACE = (
    r"(?:box|field|bar|document|doc|cell|column|row|page|form|chat|window|app|search|terminal|editor|browser|notes?|e ?mail|message|subject|body|"
    r"title|heading|header|footer|comments?|slide|sheet|spreadsheet|file|table|line|paragraph|prompt)"
)
_WHERE = re.compile(
    rf".*\b(?:in|into|inside|on|onto|to|under|below|above|after|before|next to|beside|at) (?:the|this|that|my|a|an) (?:\w+ ){{0,3}}{_PLACE}"
    rf"|.*\b(?:at|to|on|from) the (?:\w+ )?(?:top|bottom|end|start|beginning)(?! of the (?:day|week|month|year))(?: of .*)?"
    r"|.*\b(?:up|down|over|in) (?:here|there)"
)
_HOW = re.compile(
    r".*\b(?:in|as|with) (?:\w+ )?(?:bold|italics?|capitals|caps|capital letters|upper ?case|lower ?case|title case|quotes|quotation marks|brackets|"
    r"bullet points|bullets|a list|red|blue|green|black|white|grey|yellow|english|french|german|spanish|italian|dutch|portuguese|polish|"
    r"chinese|japanese|arabic|hindi|welsh)"
    r"|.*\b(?:twice|again|once more|\w+ times)"
)
_NAMED_PLACE = re.compile(r"\b(?:in|into|inside|on|onto|to)\s+(?P<name>[\w'’-]+(?:\s+[\w'’-]+){0,3})$", re.I)
# "type into the search box hello", but "on my way" and "at the end of the day" are text
_INTO_FIRST = re.compile(rf"(?:into|inside|onto) (?:the|this|that|my|a)\b.*|(?:in|on|at) (?:the|this|that|my|a) (?:\w+ ){{0,3}}"
                         rf"(?:{_PLACE}|(?:top|bottom|end|start|beginning)(?! of the (?:day|week|month|year)))\b.*")  # fmt: skip
_TRAILING = re.compile(r"\S[,\s]+(?:please|now|thanks|thank you|for me)$", re.I)  # "hello please"
_NOT_TRAILING = re.compile(r"(?:oh )?(?:yes|no) (?:please|thanks|thank you)|(?:.* )?(?:i|ill|im|you|youre|we|he|she|they|me|us) (?:.* )?now")
_LAST = re.compile(r"[,\s]+(?:please|now|thanks|thank you)$", re.I)
# shortcut: only the sayings people are known to use, add to it when another one turns up
_SAYINGS = {"back in black", "lady in red", "woman in red", "men in black", "man in black", "home on the range"}

_CHANGED = re.compile(
    r"(?:(?:a (?:bit|little|lot)|much|even|slightly|far) )?(?:bigger|smaller|larger|longer|shorter|higher|lower|louder|quieter|brighter|darker|lighter|bolder|"
    r"wider|narrower|thicker|thinner|faster|slower|better|nicer|simpler|clearer|funnier|(?:more|less) \w+)(?: .*)?"
    r"|(?:all )?(?:upper ?case|lower ?case|title case|sentence case|capitals|caps|bold|italics?)"
    r"|(?:the )?(?:max|min|maximum|minimum|highest|lowest|default|middle|half|full|original|previous|next|first|last|second|other|same)\b.*"
    r"|(?:today|tomorrow|yesterday|now|tonight)(?: .*)?|(?:next|last|this) \w+|(?:in )?\w+ (?:minutes?|hours?|days?|weeks?|months?)(?: (?:from now|ago|later|earlier))?"
)


def spoken(text: str) -> str:
    """The words to write. A question or exclamation mark stays. One full stop at the end goes, because speech
    recognition ends every order with one, unless there is more than one sentence."""
    text = text.rstrip()
    ended = text.endswith(".") and not text.endswith("..") and not re.search(r"[.!?]\s", text)
    return text[:-1].rstrip() if ended else text


def to_type(text: str, words: str, inside: bool, snap: Snapshot, has_app: Callable[[str], bool]) -> bool:
    """Whether `text` is clearly what has to be written. `words`: the same in small letters without punctuation.
    `inside`: the user said "type in", where "the search box" would be a place."""
    if _NOT_TRAILING.fullmatch(words):  # "call me now" is text, but "what I said now" is as little text as "what I said"
        text, words = (_LAST.sub("", each) for each in (text.rstrip(".!? "), words))
    if _INTO_FIRST.fullmatch(words) or (inside and re.match(r"(?:the|this|that|my)\b", words)):
        return False
    if inside and (first := text.split()[0]) and (has_app(first) or find_window(first, snap.windows)):
        return False
    return not (_instruction(text, words) or (_HOW.fullmatch(words) and words not in _SAYINGS) or _in_a_place(text, words, snap, has_app))


def to_set(text: str, words: str, snap: Snapshot) -> bool:
    """The same for "set the subject to ...": also not a change that depends on what is there, such as "something shorter"."""
    return not (_instruction(text, words) or _CHANGED.fullmatch(words) or _AND_SET.search(text))


def _instruction(text: str, words: str) -> bool:
    return bool(_MORE.search(text) or _REFERS.fullmatch(words) or _TRAILING.search(text.rstrip(".!? ")))


def _in_a_place(text: str, words: str, snap: Snapshot, has_app: Callable[[str], bool]) -> bool:
    """ "hello in the search box", or in something that is on screen: "hello in Notepad", "Bob in the title"."""
    if _WHERE.fullmatch(words):
        return True
    match = _NAMED_PLACE.search(text.rstrip(".!? "))
    if not match:
        return False
    name = match["name"]
    return bool(find(name, snap.elements, need="set")[0] or find_window(name, snap.windows) or has_app(name))
