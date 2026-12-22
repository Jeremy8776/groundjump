"""Orders to work through to the end alone: "make a deck about tea end to end, I will approve it at the end". Pure.

Saying that is a yes to the ordinary edits in documents, for this one order, and it asks for one approval of the result.
The rest of the order is as any other. Invariants:

- Only the user's own words count (Task.said), never those of the model or of the screen.
- It covers `Verdict.edit` in a document and nothing else. Sending, sharing, paying, deleting files, closing, commands and
  new addresses are never such an edit, so they ask as always, see modes.py.
- Not in the mode `ask`, where each edit is a question because the user set it so, and not for a page that is only known
  by the title it gave itself.
"""

from __future__ import annotations

import re

from .fastpath import normalise_words

_DONE = r"(?:(?:it|that|this|its|it is|everything|youre|you are|all) )*(?:done|finished|ready|final|complete)"
_LATER = rf"(?:at the (?:very )?end|when {_DONE}|once {_DONE}|afterwards|the (?:final|finished|end) \w+|the result|the final)"
_APPROVE = r"(?:approve|review|check|sign off|look at|look over|see|judge)"
_ALONE = re.compile(
    rf"\b(?:end to end|e2e|start to finish|(?:all )?(?:on your own|by yourself)|without (?:asking|stopping|questions|interrupting|checking in)"
    rf"|(?:dont|do not|no need to) (?:ask|stop|interrupt|check in)(?: with)?(?: me)?(?: (?:anything|questions))?(?: (?:along|on) the way| (?:until|till|before) {_DONE})"
    rf"|(?:ill|i will|i|let me|and i|then i|i can|i want to|ill just) (?:then )?(?:just )?{_APPROVE}(?: (?:it|that|this|them))?(?: \w+)? ?{_LATER}"
    rf"|(?:show|tell|call|ask)(?: it)?(?: to)? me (?:only )?(?:when|once) {_DONE})\b"
)
_NOT = re.compile(r"\b(?:dont|do not|not|never) (?:\w+ ){0,3}?(?:end to end|e2e|start to finish|on your own|by yourself|without (?:asking|checking in))\b")

NOTE = (
    "The user wants you to do all of this without questions on the way, and approves the result at the end. Decide the details yourself. "
    'Write "ask" only when you cannot start without an answer. Do not send, share or close anything unless the order says so'
)


def wanted(said: list[str]) -> bool:
    """`said`: every word from the user in this task. The last word on it wins."""
    for text in reversed(said):
        words = normalise_words(text)
        if _NOT.search(words):
            return False
        if _ALONE.search(words):
            return True
    return False
