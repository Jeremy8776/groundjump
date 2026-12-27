"""Takes secrets out of the text that goes to an online model. Pure, works on text only.

Hidden: keys and tokens with a known form, long random strings, payment card numbers, one-time codes, and whatever stands
in a field for bank or identity details, by the name of that field. Passwords and PINs never get this far, see Element.secret.
What is left alone matters as much, because a model cannot work with a screen full of holes: ordinary names,
dates, prices, phone and order numbers, file names, web addresses, commit ids and the word "password" itself.

A code is only hidden where the text around it says that it is one, and not when the user's own order is
about a code. This is a net with holes, not a promise: a secret without any of these signs goes through,
and a picture shows whatever the window shows.
"""

from __future__ import annotations

import re

from .safety_words import PERSONAL_FIELD, plain

HIDDEN = "[hidden]"
NOTE = f"{HIDDEN} stands for something private that you are not shown. You can still use the element by its id."

_TOKENS = re.compile(
    r"\bsk-[\w-]{16,}|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}|\bxox[abeprs]-[\w-]{10,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bAIza[\w-]{30,}"
    r"|\bglpat-[\w-]{16,}|\b[rs]k_(?:live|test)_\w{16,}|\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|(?=\")|$)"
)
_LONG = re.compile(r"(?<![\w/.\\:=?&%-])[A-Za-z0-9+_-]{24,}={0,2}(?![\w/.\\])")
_CARD = re.compile(r"(?<![\d.,-])\d(?:[ -]?\d){12,18}(?![\d-])")
_SAYS_CODE = re.compile(
    r"\b(?:verification|security|confirmation|login|log-in|sign-in|one[- ]time|access|authentication|2fa|two[- ]factor)[\s-]+(?:code|pin|passcode|password)\b"
    r"|\b(?:otp|passcode|2fa code)\b|\bcode (?:is|to (?:sign|log) in|expires)\b", re.I)  # fmt: skip
_CODE = re.compile(r"(?<![\w.,:/£$€+-])(?:\d{4,8}|\d{3}[ -]\d{3,4}|[A-Z]{1,2}-\d{4,8})(?![\w/:%]|[.,-]\d)")
_ALONE = re.compile(r"\"(?:\d{6,8}|\d{3}[ -]\d{3,4})\"")
_ABOUT_CODES = re.compile(r"\b(?:codes?|otp|pin|passcode|2fa)\b", re.I)
# A field and its value, as Element.line, reading.py and the note after a "read" write them
_TEXT = r'"(?:[^"\\\n]|\\.)*"'
_FIELD = re.compile(
    rf'(?P<field>\b(?:edit|document|combobox|spinner) "(?P<name>[^\n]{{0,130}}?)")(?P<says> value=| = | -> data from the screen: ){_TEXT}(?P<before> \(before: {_TEXT}\))?'
)
_IS_CODE = re.compile(r"\b(?:one time|verification) code\b")
_YEAR = re.compile(r"(?:19|20)\d\d")


def hide(text: str, order: str = "") -> str:
    """`text` as the model would see it, line by line as Snapshot.render writes it. `order`: the user's own words."""
    about_codes = bool(_ABOUT_CODES.search(order))
    text = _FIELD.sub(lambda m: _personal(m, about_codes), text)
    text = _TOKENS.sub(HIDDEN, text)
    text = _LONG.sub(lambda m: HIDDEN if _random(m[0]) else m[0], text)
    text = _CARD.sub(lambda m: HIDDEN if _luhn(m[0]) else m[0], text)
    if about_codes or not _SAYS_CODE.search(text):
        return text
    lines = [
        _CODE.sub(lambda m: m[0] if _YEAR.fullmatch(m[0]) else HIDDEN, line) if _SAYS_CODE.search(line) else line
        for line in text.split("\n")
    ]
    return _ALONE.sub(f'"{HIDDEN}"', "\n".join(lines))  # the code often stands in an element of its own


def _personal(found: re.Match[str], about_codes: bool) -> str:
    name = plain(found["name"])
    if not PERSONAL_FIELD.search(name) or (about_codes and _IS_CODE.search(name)):
        return found[0]
    return f'{found["field"]}{found["says"]}"{HIDDEN}"'


def _random(word: str) -> bool:
    """Small and capital letters and several digits, all mixed: a key, not a name or a commit id."""
    digits = sum(c.isdigit() for c in word)
    changes = sum(_kind(a) != _kind(b) for a, b in zip(word, word[1:], strict=False))
    return digits >= 3 and any(c.islower() for c in word) and any(c.isupper() for c in word) and changes * 3 >= len(word)


def _kind(char: str) -> int:
    return 0 if char.isdigit() else 1 if char.islower() else 2 if char.isupper() else 3


def _luhn(number: str) -> bool:
    """The check digit that every payment card has. One in ten other numbers of this length has it too."""
    digits = [int(c) for c in reversed(number) if c.isdigit()]
    return digits[-1] != 0 and sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits)) % 10 == 0
