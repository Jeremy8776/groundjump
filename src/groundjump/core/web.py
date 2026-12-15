"""Web addresses: which ones may be opened, and the ones people call by name."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

SITES = {
    "gmail": "https://mail.google.com/", "google": "https://www.google.com/", "youtube": "https://www.youtube.com/",
    "google calendar": "https://calendar.google.com/", "google drive": "https://drive.google.com/",
    "google docs": "https://docs.google.com/", "google maps": "https://www.google.com/maps",
    "github": "https://github.com/", "wikipedia": "https://en.wikipedia.org/", "linkedin": "https://www.linkedin.com/",
    "reddit": "https://www.reddit.com/", "netflix": "https://www.netflix.com/", "bbc news": "https://www.bbc.co.uk/news",
    "whatsapp web": "https://web.whatsapp.com/", "outlook web": "https://outlook.live.com/", "amazon": "https://www.amazon.co.uk/",
    "claude": "https://claude.ai/", "chatgpt": "https://chatgpt.com/",
}  # fmt: skip
# Words in an address reach the site's owner. For these that is what a search is for.
_SEARCH = {"www.google.com", "google.com", "www.google.co.uk", "www.bing.com", "duckduckgo.com", "www.youtube.com", "en.wikipedia.org"}  # fmt: skip
_DOMAIN = re.compile(r"^(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?$", re.I)
LONG = 120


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
    return SITES.get(name) or (address(name) if _DOMAIN.match(name) else "")


def carries_data(url: str) -> bool:
    """Could this address be used to pass something from the screen to a stranger?"""
    parts = urlsplit(url)
    return len(url) > LONG or (bool(parts.query or parts.fragment) and parts.hostname not in _SEARCH)
