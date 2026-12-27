"""Match spoken names against on-screen elements without a model.

Rule: return an element only when there is one clear winner. A near tie returns None so the
model (or the user) decides, because pressing the wrong button costs more than a model call.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from difflib import SequenceMatcher

from .elements import Element

ACCEPT = 0.8
MARGIN = 0.05
_TYPO = 0.84  # how alike two spellings of one thing are

_NUMBERS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "plus": "+", "minus": "-",
    "times": "*", "equals": "=",
}  # fmt: skip
_SYMBOLS = {"+": " plus ", "-": " ", "&": " and ", "=": " equals "}
_ROLE_WORDS = {
    "button": {"button", "splitbutton"},
    "tab": {"tab"},
    "link": {"link"},
    "menu": {"menuitem", "menu"},
    "checkbox": {"checkbox"},
    "box": {"checkbox", "edit", "combobox"},
    "field": {"edit", "combobox", "document"},
    "item": {"listitem", "treeitem", "menuitem"},
    "icon": {"button", "image", "listitem"},
    "option": {"radiobutton", "listitem", "menuitem"},
}
_NEGATIONS = {"not", "dont", "doesnt", "never", "no", "without", "cannot", "cant"}
_FILLERS = {"the", "a", "an", "of", "to", "my"}
_LEADING = re.compile(r"^(?:the|a|an|on|my|this|that)\s+")
_WRITTEN = re.compile(r'^\s*([a-z]+) "(.+?)"(?: = "(.*)")?\s*$')


_AMERICAN = {
    british + end: american + end
    for british, american, ends in (
        ("colour", "color", ("", "s", "ed", "ful")), ("favourite", "favorite", ("", "s")), ("behaviour", "behavior", ("", "s")),
        ("neighbour", "neighbor", ("", "s")), ("grey", "gray", ("", "s", "scale")), ("centre", "center", ("", "s")), ("centred", "centered", ("",)),
        ("theatre", "theater", ("", "s")), ("metre", "meter", ("", "s")), ("litre", "liter", ("", "s")), ("dialogue", "dialog", ("", "s")),
        ("catalogue", "catalog", ("", "s")), ("programme", "program", ("", "s")), ("licence", "license", ("", "s")), ("defence", "defense", ("",)),
        ("cancelled", "canceled", ("",)), ("travelling", "traveling", ("",)), ("analyse", "analyze", ("", "r")),
        *((stem + "is", stem + "iz", ("e", "ed", "er", "ing", "ation")) for stem in (
            "organ", "custom", "personal", "synchron", "maxim", "minim", "optim", "summar", "capital", "categor", "visual", "author", "local")),
    )
    for end in ends
}  # fmt: skip


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold().replace("…", "").replace("'", "").replace("’", "")
    stripped = text.strip()
    if stripped in _SYMBOLS:
        return _NUMBERS.get(_SYMBOLS[stripped].strip(), stripped)
    for symbol, word in _SYMBOLS.items():
        text = text.replace(symbol, word)
    words = re.sub(r"[^\w\s*]", " ", text).split()
    return " ".join(_NUMBERS.get(w, w) for w in words)


def score(query: str, name: str) -> float:
    """Both arguments must already be normalised."""
    if not query or not name:
        return 0.0
    query, name = _one_spelling(query), _one_spelling(name)
    if query == name:
        return 1.0
    if query.replace(" ", "") == name.replace(" ", ""):
        return 0.97
    asked, offered = query.split(), name.split()
    if _NEGATIONS & set(asked) != _NEGATIONS & set(offered):
        return 0.0  # "save changes" is not "Don't save changes"
    if name.startswith(query + " "):
        return 0.9
    if len(asked) >= 2 and set(asked) <= set(offered):
        return 0.86
    if len(query) < 4:  # "up" vs "top": too short for a fuzzy guess
        return 0.0
    ratio = SequenceMatcher(None, query, name).ratio()
    return ratio * 0.95 if ratio >= _TYPO and _misspelt(asked, offered) else 0.0


def _one_spelling(words: str) -> str:
    return " ".join(_AMERICAN.get(word, word) for word in words.split())


def _misspelt(asked: list[str], offered: list[str]) -> bool:
    """Whether two names that look alike can be one name, written or heard differently. As a whole "chapter 12" is close to
    "Chapter 13", "subscribe" to "Unsubscribe" and "turn on Wi-Fi" to "Turn off Wi-Fi". So each word has to be close on its own."""
    left = list((Counter(asked) - Counter(offered)).elements())
    right = list((Counter(offered) - Counter(asked)).elements())
    if "".join(left) == "".join(right):  # "log in" and "login"
        return True
    if len(left) != len(right):
        left, right = ([word for word in words if word not in _FILLERS] for words in (left, right))
    return len(left) == len(right) and all(map(_same_word, left, right))


def _same_word(one: str, other: str) -> bool:
    if any(char.isdigit() for char in one + other):
        return one == other
    # an opposite mostly begins differently: un-, de-, dis-, in- and re-
    return one[0] == other[0] and SequenceMatcher(None, one, other).ratio() >= _TYPO


def written(text: str) -> tuple[str, str, str | None] | None:
    """Role, name and value, when a model copies an element the way the history shows it: `button "Centre"`. Taken
    as plain words, "button centre" is close enough to "Bottom centre" to press that one instead."""
    match = _WRITTEN.match(text)
    return (match[1], match[2], match[3]) if match else None


def find(query: str, elements: Iterable[Element], *, need: str = "click") -> tuple[Element | None, float]:
    """Best unique match. `need` is "click", "set" or "see". Score is 0.0 when nothing is clear."""
    exact = written(query)
    if exact:
        query = exact[1]
        elements = [e for e in elements if e.role == exact[0]]
    spoken = normalise(query)
    while (shorter := _LEADING.sub("", spoken)) != spoken:
        spoken = shorter
    variants: list[tuple[str, set[str] | None, float]] = [(spoken, None, 0.0)]
    head, _, last = spoken.rpartition(" ")
    if head and last in _ROLE_WORDS:
        variants.append((head, _ROLE_WORDS[last], 0.01))
    first, _, rest = spoken.partition(" ")
    if rest and first in _ROLE_WORDS:
        variants.append((rest, _ROLE_WORDS[first], 0.01))

    scored: list[tuple[float, Element]] = []
    for element in elements:
        if not _usable(element, need):
            continue
        name = normalise(element.name)
        best = max(
            (score(text, name) - cost for text, roles, cost in variants if roles is None or element.role in roles),
            default=0.0,
        )
        if best >= ACCEPT:
            scored.append((best, element))
    if not scored:
        return None, 0.0
    top = max(s for s, _ in scored)
    rivals = [e for s, e in scored if s > top - MARGIN]
    winner = _innermost(rivals)
    return (winner, top) if winner else (None, 0.0)


def _usable(element: Element, need: str) -> bool:
    if need == "see":
        return element.rect is not None and element.rect.area > 0
    if not element.enabled:
        return False
    if need == "set":
        return "set" in element.actions
    return element.clickable or ("set" in element.actions and element.role != "slider")  # pressing one moves it


def _innermost(rivals: list[Element]) -> Element | None:
    """One thing is often exposed twice (a list item and the link inside it). Take the inner one."""
    if len(rivals) == 1:
        return rivals[0]
    if any(e.rect is None for e in rivals):
        return None
    smallest = min(rivals, key=lambda e: e.rect.area)  # type: ignore[union-attr]
    nested = all(e is smallest or e.rect.contains(smallest.rect) for e in rivals)  # type: ignore[union-attr]
    return smallest if nested else None
