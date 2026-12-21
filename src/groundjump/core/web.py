"""Web addresses: which ones may be opened, which ones need a yes, and the ones people call by name.

An address can carry text from the screen to whoever owns the site, in its path or even in the name of the site.
So a page opens without a question only when nothing in its address can come from the screen: the user named the
site, or it is one of the well-known ones below.
"""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

from ..addresses import ONLINE, host_of, is_numeric, place

SITES = {
    "gmail": "https://mail.google.com/", "google": "https://www.google.com/", "youtube": "https://www.youtube.com/",
    "google calendar": "https://calendar.google.com/", "google drive": "https://drive.google.com/",
    "google docs": "https://docs.google.com/", "google maps": "https://www.google.com/maps",
    "github": "https://github.com/", "wikipedia": "https://en.wikipedia.org/", "linkedin": "https://www.linkedin.com/",
    "reddit": "https://www.reddit.com/", "netflix": "https://www.netflix.com/", "bbc news": "https://www.bbc.co.uk/news",
    "whatsapp web": "https://web.whatsapp.com/", "outlook web": "https://outlook.live.com/", "amazon": "https://www.amazon.co.uk/",
    "claude": "https://claude.ai/", "chatgpt": "https://chatgpt.com/",
}  # fmt: skip
# Also called by name, but not well-known in the sense above: a page there opens without a question only when the user named it
_BY_NAME = SITES | {
    "bbc": "https://www.bbc.co.uk/", "google sheets": "https://docs.google.com/spreadsheets/", "google slides": "https://docs.google.com/presentation/",
    "google photos": "https://photos.google.com/", "facebook": "https://www.facebook.com/", "instagram": "https://www.instagram.com/",
    "tiktok": "https://www.tiktok.com/", "ebay": "https://www.ebay.co.uk/", "stack overflow": "https://stackoverflow.com/",
    "hugging face": "https://huggingface.co/",
}  # fmt: skip
# Words in an address reach the site's owner. For these that is what a search is for.
_SEARCH = {"www.google.com", "google.com", "www.google.co.uk", "www.bing.com", "duckduckgo.com", "www.youtube.com", "en.wikipedia.org"}  # fmt: skip
_DOMAIN = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?$", re.I)
LONG = 120
_KNOWN = {host_of(url) for url in SITES.values()} | _SEARCH
_SECOND = {"co", "com", "org", "net", "gov", "ac", "edu"}  # as in bbc.co.uk
_LOCAL_SCHEME = re.compile(r"^(?:javascript|file|data|about|chrome|edge|view-source|ms-[\w-]+):", re.I)


def address(text: str) -> str:
    """A complete https address, or "" when this is not one that may be opened."""
    text = text.strip()
    if "://" not in text and _DOMAIN.match(text):
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
    except ValueError:
        return ""
    plain = text.isprintable() and not re.search(r"[\s\"'<>\\]", text)
    ok = parts.scheme in {"http", "https"} and "." in host and "@" not in parts.netloc and plain
    return text if ok else ""


def named_site(name: str) -> str:
    """ "gmail" or "bbc.co.uk" -> its address. "" for anything else."""
    name = re.sub(r"^(?:the|my)\s+|\s+(?:website|site|page)$", "", name.strip().casefold())
    name = re.sub(r"\s+dot\s+", ".", name)
    return _BY_NAME.get(name) or (address(name) if _DOMAIN.match(name) else "")


def carries_data(url: str) -> bool:
    """Could this address be used to pass something from the screen to a stranger?"""
    parts = urlsplit(url)
    return len(url) > LONG or (bool(parts.query or parts.fragment) and parts.hostname not in _SEARCH)


def needs_yes(url: str, said: str) -> bool:
    """Whether to ask before opening `url`, which has passed `address`. `said`: the user's own words, all of them."""
    host = host_of(url)
    words = said.casefold().replace(" dot ", ".")
    if place(url) != ONLINE or is_numeric(host):  # a router, or a program on this computer: opening a page can change it
        return not (_names(words, host) and _all_said(_pieces(url), words))
    if carries_data(url):
        return True
    if host in _KNOWN or _names(words, host):
        return False
    return not _all_said(_labels(host) + _pieces(url), words)


def typed(text: str) -> str:
    """Where a browser goes when this is typed into its address bar: an address, or "" for a search."""
    text = text.strip()
    if _LOCAL_SCHEME.match(text):
        return text
    whole = text if "://" in text else "http://" + text
    host = host_of(whole.replace(" ", "%20"))
    if not host or "%" in host:
        return ""
    goes = "." in host or "://" in text or host == "localhost" or bool(re.match(r"[^/\s]+:\d+(?:/|$)", text))
    return whole.replace(" ", "%20") if goes else ""


def _names(words: str, host: str) -> bool:
    """The user said this very host, with or without www."""
    bare = re.escape(host.removeprefix("www."))
    return bool(bare) and bool(re.search(rf"(?<![\w.@-])(?:www\.)?{bare}(?![\w-]|\.\w)", words))


def _labels(host: str) -> list[str]:
    """The parts of a host that somebody chose: www.the-guardian.co.uk -> theguardian."""
    labels = host.removeprefix("www.").split(".")[:-1]
    if len(labels) > 1 and labels[-1] in _SECOND:
        labels.pop()
    return [label.replace("-", "") for label in labels]


def _pieces(url: str) -> list[str]:
    parts = urlsplit(url)
    port = parts.netloc.rpartition(":")[2] if re.search(r":\d+$", parts.netloc) else ""
    return [p for p in re.split(r"[\W_]+", unquote(" ".join((port, parts.path, parts.query, parts.fragment))).casefold()) if p]


def _all_said(pieces: list[str], words: str) -> bool:
    """Every piece is a word of the user, or a few of them in a row: "the guardian" is theguardian."""
    heard = re.findall(r"\w+", words.replace("'", ""))
    runs = {"".join(heard[i:j]) for i in range(len(heard)) for j in range(i + 1, min(i + 5, len(heard) + 1))}
    return all(piece in runs for piece in pieces)
