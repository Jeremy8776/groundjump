"""Everyday orders that need no model: websites, searches, browser tabs, zoom, sound and closing a window. Pure.

A part of the fast path, see fastpath.plan. The same rule holds: None is always safe, because the model gets the
order then. So everything here has to be clear from the words and the screen:

- Browser keys are only for a browser. Ctrl+W closes a tab there, and loses work elsewhere.
- "Search for ..." goes to the web only when the user says so, or when a browser is in front whose page has no search of
  its own. In a mail app it means the mail.
- What is searched for comes from the user's words alone, never from the screen: "google this" is for the model.
- Nothing here decides what is allowed. The actions pass the same safety check as all others, so closing a window asks.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import quote_plus

from ..addresses import host_of
from . import editing, web
from . import safety_words as words_
from .actions import Action
from .appnames import spoken_app
from .arrange import find_window
from .elements import Element, Snapshot, Window
from .matching import find, normalise

EXACT = 0.97  # a name as it is written on screen, give or take spaces and capitals

# -------------------------------------------------------------------- keys

_PAGE = r"(?: (?:the|this) (?:page|tab|site|website)| this| it)?"
_IN_BROWSER = {
    "close_tab": r"close (?:(?:this|the|that|my) )?(?:current )?tab",
    "new_tab": r"(?:open )?(?:a |another )?(?:new|blank) tab|open another tab",
    "reopen_tab": r"(?:reopen|bring back|restore) (?:(?:the|that|my) )?(?:last )?(?:closed )?tab",
    "next_tab": r"(?:(?:go|switch|move) to )?(?:the )?next tab",
    "previous_tab": r"(?:(?:go|switch|move) (?:back )?to )?(?:the )?previous tab",
    "new_window": r"(?:open )?(?:a |another )?new (?:browser )?window",
    "reload": rf"(?:refresh|reload){_PAGE}",
    "forward": r"(?:go )?forward(?: (?:a|one) page)?",
    "back": r"(?:go )?back (?:a|one) page",
    "zoom_in": r"zoom in(?P<more> a bit| a little| a lot| more)?",
    "zoom_out": r"zoom out(?P<more> a bit| a little| a lot| more)?",
    "zoom_reset": r"reset (?:the )?zoom|zoom reset",
}
_ANYWHERE = {
    "copy": r"copy (?:this|it)",
    "paste": r"paste (?:it|this|that)(?: here| in)?|paste (?:here|in)",
    "select_all": r"select everything",
    "undo": r"undo (?:it|this)",
    "desktop": r"show (?:me )?(?:the|my) desktop",
}
_SAVE = re.compile(r"save (?:this|it|that|my work|(?:the|this|my) (?:file|document))")
_SOUND, _MORE = r"(?:the )?(?:volume|sound)", r"(?P<more> a bit| a little| a lot| more)?"
_TRACK = r"(?:song|track)"
_PLAYING = {
    "volume_up": rf"(?:turn {_SOUND} up|(?:turn up|raise|increase) {_SOUND}|(?:volume|sound) up|louder|make it louder){_MORE}",
    "volume_down": rf"(?:turn {_SOUND} down|(?:turn down|lower|reduce|decrease) {_SOUND}|(?:volume|sound) down|quieter|make it quieter){_MORE}",
    "mute": r"(?:un)?mute(?: (?:the )?(?:volume|sound|audio|computer|pc))?",
    "play_pause": rf"(?:pause|unpause|resume|stop) (?:the|my|this) (?:music|{_TRACK}|video|podcast)|play the music",
    "next_track": rf"(?:play |skip to )?(?:the )?next {_TRACK}|skip (?:this |the )?{_TRACK}",
    "previous_track": rf"(?:play |go back to )?(?:the )?previous {_TRACK}",
}
_IN_BROWSER, _ANYWHERE, _PLAYING = (
    {name: re.compile(shape) for name, shape in table.items()} for table in (_IN_BROWSER, _ANYWHERE, _PLAYING)
)
_VOLUME = {"": 5, "more": 5, "a bit": 2, "a little": 2, "a lot": 10}  # presses, each of them 2% on Windows
_ZOOM = {"": 1, "more": 1, "a bit": 1, "a little": 1, "a lot": 3}

# ------------------------------------------------------------------- words

_CLOSE = re.compile(r"close (?P<what>.+)")
_THIS_WINDOW = re.compile(r"(?:(?:this|the|that|current) )?(?:current )?(?:window|app|program)")
_VISIT = re.compile(
    r"^(?P<v>go to|take me to|open up|pull up|bring up|visit|navigate to|head (?:over )?to|browse to)\s+(?P<what>.+)$", re.I)  # fmt: skip
_OPENS = {"open up", "pull up", "bring up"}
_BROWSER_NAME = re.compile(r"\s+[-–—]\s+(?:[^-–—]*\s)?(?:google chrome|microsoft\W+edge|mozilla firefox|brave|opera|vivaldi|chromium)$", re.I)

_ENGINES = {
    "google": "https://www.google.com/search?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
}
_PLACE = r"(?P<where>google|youtube|wikipedia|(?:the )?(?:web|internet))"
_SEARCHES = (
    re.compile(rf"^(?:search|look)\s+(?:(?:on|in)\s+)?{_PLACE}\s+for\s+(?P<query>.+)$", re.I),
    re.compile(rf"^(?:search\s+for|search|look\s+up|look\s+for)\s+(?P<query>.+?)\s+(?:on\s+{_PLACE}|online)$", re.I),
    re.compile(r"^google\s+(?:for\s+)?(?P<query>.+)$", re.I),
)
_SEARCH_HERE = re.compile(r"^(?:search\s+for|look\s+up)\s+(?P<query>.+)$", re.I)
# "this" is on the screen, and "my notes" are not on the web
_NOT_FOR_THE_WEB = re.compile(r"\b(?:this|that|these|those|it|them|my|our|here|selected|files?|folders?|e-?mails?)\b", re.I)
_MORE_TO_DO = re.compile(
    r"(?:,|\band\b)\s*(?:then\s+)?(?:open|click|press|play|select|choose|pick|scroll|copy|paste|save|send|tell|show|read|find|give|write|make|"
    r"put|type|go|buy|book|order|add|email|summari[sz]e|download|watch|compare|explain|let|see|check|draw|close|search|look|google)\b", re.I)  # fmt: skip


def plan(
    order: str, words: str, snapshot: Snapshot, shortcuts: dict[str, str], has_app: Callable[[str], bool]
) -> list[Action] | None:
    """`order`: what the user said, cleaned. `words`: the same in small letters without punctuation."""
    return (
        _sound(words, snapshot, shortcuts)
        or _keys(words, snapshot, shortcuts)
        or _close(words, snapshot, shortcuts)
        or _search(order, snapshot, has_app)
        or _visit(order, snapshot, has_app)
    )


def in_browser(snapshot: Snapshot) -> bool:
    return bool(snapshot.window and snapshot.window.app.casefold() in words_.BROWSERS)


def _exact(name: str, snapshot: Snapshot) -> Element | None:
    element, quality = find(name, snapshot.elements)
    return element if quality >= EXACT else None


def _press(name: str, shortcuts: dict[str, str], times: int = 1) -> list[Action] | None:
    return [Action("key", keys=shortcuts[name], times=times)] if name in shortcuts else None


def _said(table: dict[str, re.Pattern[str]], words: str) -> tuple[str, str]:
    """(which of them it is, how much), or two empty strings."""
    for name, shape in table.items():
        if match := shape.fullmatch(words):
            return name, (match.groupdict().get("more") or "").strip()
    return "", ""


def _sound(words: str, snapshot: Snapshot, shortcuts: dict[str, str]) -> list[Action] | None:
    name, more = _said(_PLAYING, words)
    if words in {"mute", "unmute"} and any(e.clickable and "mute" in normalise(e.name) for e in snapshot.elements):
        return None  # in a call that is the microphone
    return _press(name, shortcuts, _VOLUME[more] if name.startswith("volume") else 1)


def _keys(words: str, snapshot: Snapshot, shortcuts: dict[str, str]) -> list[Action] | None:
    if name := _said(_ANYWHERE, words)[0]:
        return _press(name, shortcuts)
    browser = in_browser(snapshot)
    if _SAVE.fullmatch(words):  # in a browser, the key saves the page as a file
        return None if browser else _press("save", shortcuts)
    name, more = _said(_IN_BROWSER, words)
    if name.startswith("zoom") and (element := _exact(words, snapshot)):
        return [Action("click", id=element.id)]  # a map has its own
    return _press(name, shortcuts, _ZOOM[more]) if browser else None


def _close(words: str, snapshot: Snapshot, shortcuts: dict[str, str]) -> list[Action] | None:
    """The window in front. The safety check asks first. Any other window has to come to the front, so the model does that."""
    match = _CLOSE.fullmatch(words)
    if not match or snapshot.window is None or _exact(words, snapshot) or _exact(match["what"], snapshot):
        return None
    if not _THIS_WINDOW.fullmatch(match["what"]):
        window = find_window(match["what"], snapshot.windows)
        if window is None or window.id != snapshot.window.id or not _is_its_app(match["what"], window):
            return None
    return _press("close_window", shortcuts)


def _is_its_app(what: str, window: Window) -> bool:
    """ "close Chrome", but not "close Gmail", which is a tab."""
    asked, app = set(normalise(what).split()), normalise(window.app)
    return bool(app) and (app in asked or asked <= set(app.split()))


def _search(order: str, snapshot: Snapshot, has_app: Callable[[str], bool]) -> list[Action] | None:
    if order.casefold().startswith("google "):  # "google maps" is a place to go to, and "google chrome" an app
        if site := web.named_site(order):
            return [Action("browse", url=site)]
        if has_app(order):
            return None
    match = next((found for shape in _SEARCHES if (found := shape.match(order))), None)
    if match is None and in_browser(snapshot) and not _own_search(snapshot):
        match = _SEARCH_HERE.match(order)
    if match is None:
        return None
    query, where = match["query"].strip(), (match.groupdict().get("where") or "google").casefold()
    if _NOT_FOR_THE_WEB.search(query) or _MORE_TO_DO.search(query):
        return None
    url = _ENGINES.get(where, _ENGINES["google"]) + quote_plus(query)
    return [Action("browse", url=url)] if len(url) <= web.LONG else None


def _own_search(snapshot: Snapshot) -> bool:
    """Whether the page in this browser has a search of its own, so that "search for" may mean that one."""
    if host_of(editing.address(snapshot) or "").removeprefix("www.") in {"google.com", "google.co.uk", "bing.com", "duckduckgo.com"}:
        return False
    names = (words_.plain(e.title) for e in snapshot.elements if e.role in {"edit", "combobox"})
    return any(words_.SEARCH_FIELD.search(name) and not words_.ADDRESS_BAR.search(name) for name in names)


def _visit(order: str, snapshot: Snapshot, has_app: Callable[[str], bool]) -> list[Action] | None:
    """ "go to YouTube": the window that shows it, else what is called that on screen, else the site."""
    match = _VISIT.match(order)
    if match is None:
        return None
    verb, what = " ".join(match["v"].casefold().split()), match["what"]
    site = web.named_site(what)
    window = other_window(what, snapshot)
    if window and not (site and not _shows(what, window)):
        return [Action("focus_window", title=window.title)]
    if element := _exact(what, snapshot):
        return [Action("click", id=element.id)]
    if verb in _OPENS and (app := spoken_app(what, has_app)):
        return [Action("open", app=app)]
    return [Action("browse", url=site)] if site else None


def other_window(what: str, snapshot: Snapshot) -> Window | None:
    """The window in "go to ...". What has exactly that name on this screen wins over the window in front, and over a window
    that only has the name as a part of its app's: "System" in Settings is a page, and not SystemSettings."""
    on_screen = _exact(what, snapshot)
    window = find_window(what, snapshot.windows, front=snapshot.window, loose=on_screen is None)
    here = window and snapshot.window and window.id == snapshot.window.id
    return None if on_screen and here else window


def _shows(site: str, window: Window) -> bool:
    """Whether the page has that name, and not only the browser: "google" is in every title of Google Chrome."""
    return set(normalise(site).split()) <= set(normalise(_BROWSER_NAME.sub("", window.title)).split())
