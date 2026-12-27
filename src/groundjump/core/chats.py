"""Where Enter sends a message to somebody: chat apps, chat pages in a browser, and fields that say so. Pure.

Many chats have no Send button, or show it only once there is something to send, so the buttons on screen do not tell.

shortcut: a chat box on a page that is none of these, with a field that does not say what it is for, is not noticed. Add the
page here when one turns up.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from . import editing
from . import safety_words as words
from .elements import Element, Snapshot, Window
from .safety_words import plain

_PAGES = re.compile(
    r"(?:www\.)?(?:[\w-]+\.slack\.com/|teams\.(?:microsoft\.com|live\.com|cloud\.microsoft)/|(?:ptb\.|canary\.)?discord\.com/(?:channels|app)|"
    r"web\.whatsapp\.com/|web\.telegram\.org/|messenger\.com/|(?:[\w-]+\.)?facebook\.com/messages|instagram\.com/direct|"
    r"messages\.google\.com/|chat\.google\.com/|mail\.google\.com/(?:chat|mail/[^#]*#chat)|voice\.google\.com/|meet\.google\.com/|"
    r"(?:x|twitter)\.com/(?:messages|i/chat)|linkedin\.com/messaging|chat\.reddit\.com/|reddit\.com/chat|tiktok\.com/messages|"
    r"app\.element\.io/|web\.skype\.com/|(?:web\.)?snapchat\.com/|web\.wechat\.com/|wx\.qq\.com/|web\.threema\.ch/|app\.zoom\.us/|web\.webex\.com/)"
)
# Only when the address cannot be read, because a page picks its own title
_TITLES = re.compile(r"\b(?:slack|microsoft teams|discord|whatsapp|telegram|messenger|google chat|skype|webex)\b")
_FIELDS = re.compile(
    r"(?:type|write|send|enter) (?:a |an |your )?(?:\w+ )?message\b|message (?:to|in) |nachricht (?:an |schreiben|eingeben)|"
    r"(?:écrire|écrivez|envoyer) un message|(?:escribe|escribir|enviar) un mensaje"
)


def page(url: str) -> bool:
    parts = urlsplit(url)
    return bool(_PAGES.match(f"{(parts.hostname or '').casefold()}{parts.path or '/'}#{parts.fragment}"))


def sends(field: Element | None, app: str, window: Window | None, snapshot: Snapshot) -> bool:
    """Whether Enter in this field, or anywhere when it is not known, sends a message."""
    if app in words.MESSENGERS or (field and _FIELDS.match(plain(field.title))):
        return True
    if app not in words.BROWSERS:
        return False
    if url := editing.address(snapshot):
        return page(url)
    return bool(window and _TITLES.search(plain(window.title)))
