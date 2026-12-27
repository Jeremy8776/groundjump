"""How much Groundjump asks: the three permission modes, and where a question may be left out at all.

`ask`: every risky step is a question. `edits`: one yes covers the ordinary edits in a document, see editing.py.
`auto`: those edits, and clicks on what cannot be read, need no question.

Invariants: no mode allows more than that. Sending, paying, deleting files, installing, closing, commands, security
switches and new web addresses are never `Verdict.edit`, so they never get here. BLOCK stays BLOCK. The mode comes from
the settings file or the command line when Groundjump starts, and nothing can change it while it runs.

A click on something without a name could be the Send button of a chat. So outside documents it also depends on the
place: `place` is "" where a control that cannot be read is too likely to be one of the things above.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from ..addresses import ONLINE, is_numeric
from ..addresses import place as network
from . import chats, editing
from . import safety_words as words
from .elements import Snapshot, Window

ASK, EDITS, AUTO = "ask", "edits", "auto"
MODES = {
    ASK: "asks before every risky step",
    EDITS: "one yes covers the ordinary edits in a document",
    AUTO: "edits in documents and clicks it cannot read run without a question",
}
_ELSEWHERE = (
    words.GUARDED_APPS | words.SECURITY_APPS | words.TERMINALS | words.CODE_EDITORS | words.LAUNCHERS | words.FILE_MANAGERS
    | words.MESSENGERS | words.MAIL | words.SYSTEM_APPS
)  # fmt: skip
_INSTALLER = re.compile(r"\b(?:setup|install(?:er)?|uninstall(?:er)?|update(?:r)?)\b|^msiexec|^unins\d")
# Pages where what cannot be read may well send or pay.
_PAGES = re.compile(
    r"^(?:mail\.|outlook\.|(?:web|app|chat|messages|teams|voice)\.|(?:www\.)?(?:messenger|discord|paypal|icloud)\.com|(?:www\.)?x\.com/messages|"
    r"(?:www\.)?(?:linkedin|facebook|instagram)\.com/(?:messag|direct))"
    r"|(?:^|[./_-])(?:check-?out|cart|basket|pay|payments?|billing|bank(?:ing)?|orders?|wallet)(?:[./_-]|$)"
)


def described(mode: str) -> str:
    return f"{mode}. {MODES[mode][0].upper()}{MODES[mode][1:]}"


def place(app: str, window: Window | None, snapshot: Snapshot) -> str:
    """A name for the program, or for the site in a browser, where steps that cannot be read may go unasked, or ""."""
    if window is None or window.framed or not app or app in _ELSEWHERE:
        return ""
    if app not in words.BROWSERS:
        return "" if _INSTALLER.search(f"{app} {window.title.casefold()}") else f"{app}:{window.pid or window.id}"
    url = editing.address(snapshot) or ""
    parts = urlsplit(url)
    host = (parts.hostname or "").casefold()
    if "." not in host or network(url) != ONLINE or is_numeric(host):  # no address, or a router
        return ""
    if _PAGES.search(f"{host}{parts.path}".casefold()) or chats.page(url):
        return ""
    return f"{app}:{host}"
