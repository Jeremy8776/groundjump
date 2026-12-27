"""Which installed app a spoken name means. Pure, and the same on each system.

People leave out the maker, the year and "beta": "Chrome" is "Google Chrome", and "Photoshop" is "Adobe Photoshop 2027".
Such a short name counts as a full one, but only when it fits a single app. A beta gives way to the finished version.
All names here are normalised, see matching.normalise.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection

from .matching import ACCEPT, normalise, score

_MAKER = re.compile(r"^(?:google|microsoft|mozilla|adobe|apple)\s+")
_EDITION = re.compile(r"\s+(?:beta|preview|20\d\d)$")
_ARTICLE, _KIND = re.compile(r"^(?:the|my)\s+", re.I), re.compile(r"\s+(?:app|application|program|browser)$", re.I)
_UNFINISHED = re.compile(r"\s(?:beta|preview)$")


def named(wanted: str, installed: Collection[str]) -> str:
    """The app with this name, or this short name, else "". No guessing, so it is safe without a model."""
    if wanted in installed:
        return wanted
    fits = [name for name in installed if wanted and wanted in _short(name)]
    finished = [name for name in fits if not _UNFINISHED.search(name)]
    fits = finished or fits
    return fits[0] if len(fits) == 1 else ""


def spoken_app(what: str, has_app: Callable[[str], bool]) -> str:
    """The app in "the calculator", "calculator app" or "Chrome browser", else ""."""
    plain = _KIND.sub("", what)
    without = _ARTICLE.sub("", plain)
    if plain == what and normalise(without) == "settings":
        without = plain  # "the settings" are those of the app in front, and "settings" those of the computer
    return next((name for name in (what, plain, without) if name and has_app(name)), "")


def closest(wanted: str, installed: Collection[str]) -> str:
    """The same, else the most similar name, else ""."""
    if exact := named(wanted, installed):
        return exact
    best = max(installed, key=lambda name: score(wanted, name), default="")
    return best if score(wanted, best) >= ACCEPT else ""


def _short(name: str) -> set[str]:
    """ "adobe photoshop 2027" -> "photoshop 2027", "adobe photoshop" and "photoshop"."""
    plain = _EDITION.sub("", name)
    return {_MAKER.sub("", name), plain, _MAKER.sub("", plain)}
