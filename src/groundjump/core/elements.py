"""What the engine knows about the screen: windows, elements, and a text rendering for models.

A Snapshot is plain data from any platform backend. `Element.handle` is the backend's own
reference and must only be used by that backend. The value of a password field never enters a Snapshot. A page can show a
password as ordinary text, and then the name of the field says that its value is `secret`: no model is told it.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from . import safety_words as words
from .private import HIDDEN
from .screens import Screen, for_model, screen_at

CLICKABLE = frozenset({"click", "toggle", "select", "expand"})
EDITABLE = frozenset({"edit", "document", "combobox", "spinner"})
MAX_NAME = 120
MAX_VALUE = 200


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    @property
    def area(self) -> int:
        return max(self.w, 0) * max(self.h, 0)

    def shared(self, other: Rect) -> Rect | None:
        """The part that lies in both, or None."""
        x, y = max(self.x, other.x), max(self.y, other.y)
        w, h = min(self.x + self.w, other.x + other.w) - x, min(self.y + self.h, other.y + other.h) - y
        return Rect(x, y, w, h) if w > 0 and h > 0 else None

    def contains(self, other: Rect) -> bool:
        return (
            self.x <= other.x
            and self.y <= other.y
            and self.x + self.w >= other.x + other.w
            and self.y + self.h >= other.y + other.h
        )


@dataclass(frozen=True)
class Window:
    id: int
    title: str
    app: str = ""  # process name without extension, lower case
    pid: int = 0
    rect: Rect | None = None
    framed: bool = False  # a Store app of Windows. Its name may add a question, never save one


@dataclass(frozen=True)
class Element:
    id: int
    role: str
    name: str = ""
    value: str = ""
    enabled: bool = True
    focused: bool = False
    password: bool = False
    checked: bool | None = None
    selected: bool = False
    expanded: bool | None = None
    rect: Rect | None = None
    actions: frozenset[str] = frozenset()
    hint: str = ""  # help text or developer id, used when there is no name
    handle: Any = field(default=None, repr=False, compare=False)

    @property
    def clickable(self) -> bool:
        return bool(self.actions & CLICKABLE)

    @property
    def title(self) -> str:
        return self.name or self.hint

    @property
    def secret(self) -> bool:
        """A field for a password, a PIN or a recovery phrase, also while the page shows what is in it."""
        return self.password or (self.role in EDITABLE and bool(words.SECRET_FIELD.search(words.plain(self.title))))

    def same_target(self, other: Element) -> bool:
        """True if this still looks like the thing the decision was made about."""
        return self.role == other.role and self.name == other.name and self.password == other.password

    def describe(self) -> str:
        return f'{self.role} "{clip(self.title, 60)}"' if self.title else f"unnamed {self.role}"

    def line(self) -> str:
        parts = [str(self.id), self.role, quote(self.title, MAX_NAME)]
        if self.password:
            parts.append("password-field")
        elif self.value and self.value != self.name:
            parts.append("value=" + quote(HIDDEN if self.secret else self.value, MAX_VALUE))
        if self.role == "edit" and "set" not in self.actions and self.enabled and not self.password:
            parts.append("read-only")
        if self.checked is not None:
            parts.append("checked" if self.checked else "unchecked")
        if self.expanded is not None:
            parts.append("expanded" if self.expanded else "collapsed")
        if self.selected:
            parts.append("selected")
        if self.focused:
            parts.append("focused")
        if not self.enabled:
            parts.append("disabled")
        return " ".join(parts)


@dataclass
class Snapshot:
    window: Window | None
    elements: list[Element] = field(default_factory=list)
    windows: list[Window] = field(default_factory=list)
    truncated: bool = False
    screens: list[Screen] = field(default_factory=list)  # in the order of their numbers. Empty: not known
    taken_at: float = field(default_factory=time.monotonic)

    def by_id(self, element_id: int | None) -> Element | None:
        return next((e for e in self.elements if e.id == element_id), None)

    @property
    def focused(self) -> Element | None:
        return next((e for e in self.elements if e.focused), None)

    @property
    def sparse(self) -> bool:
        """Too little accessibility data to work from, so a picture is worth its cost."""
        return sum(1 for e in self.elements if e.clickable or "set" in e.actions) < 3

    @property
    def screen(self) -> Screen | None:
        """The one with the window in front."""
        return screen_at(self.window.rect, self.screens) if self.window else None

    def signature(self) -> int:
        """Changes when something a user could see changes. Positions are left out on purpose."""
        return hash(
            (
                self.window.id if self.window else 0,
                self.window.title if self.window else "",
                tuple((e.role, e.name, e.value, e.checked, e.selected, e.expanded, e.enabled) for e in self.elements),
            )
        )

    def render(self) -> str:
        lines = []
        if self.screens:
            lines.append(for_model(self.screens))
        if self.window:
            lines.append(f"window {quote(self.window.title, MAX_NAME)} app={self.window.app or 'unknown'}{self._on(self.window)}")
        others = [quote(w.title, 60) + self._on(w) for w in self.windows if not self.window or w.id != self.window.id]
        if others:
            lines.append("other windows: " + ", ".join(others[:12]))
        lines.extend(e.line() for e in self.elements)
        if self.truncated:
            lines.append("(more elements exist: scroll, or use a more specific window)")
        return "\n".join(lines)


    def _on(self, window: Window) -> str:
        """Which screen it is on, when there is more than one. A minimised window is on none."""
        screen = screen_at(window.rect, self.screens) if len(self.screens) > 1 else None
        return f" (screen {self.screens.index(screen) + 1})" if screen else ""


def twins(target: Element, elements: list[Element]) -> bool:
    """Another element looks just like it: rows that each have a "Delete" button."""
    return any(e.id != target.id and e.role == target.role and e.name == target.name for e in elements)


def anchors(target: Element, elements: list[Element], count: int = 1) -> list[Element]:
    """The nearest elements that only appear once: the row's own text, by default. A target with twins is
    told apart by these: a list that reuses its rows keeps the button and changes the text beside it."""
    if target.rect is None:
        return []
    seen: dict[tuple[str, str], int] = {}
    for e in elements:
        seen[e.role, e.name] = seen.get((e.role, e.name), 0) + 1
    box = target.rect
    unique = [
        e for e in elements
        if e.id != target.id and e.name and e.rect and e.rect.area and seen[e.role, e.name] == 1
        and not e.rect.contains(box)  # the list itself moves its contents when it scrolls
    ]  # fmt: skip
    return sorted(unique, key=lambda e: apart(e, target))[:count]


def apart(one: Element, other: Element) -> int:
    """How far apart two elements are. The same row is much nearer than the next one."""
    a, b = one.rect, other.rect
    if a is None or b is None:
        return 1 << 30
    across = max(a.x - (b.x + b.w), b.x - (a.x + a.w), 0)
    down = max(a.y - (b.y + b.h), b.y - (a.y + a.h), 0)
    return across + 10 * down


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def quote(text: str, limit: int) -> str:
    """JSON quoting, so screen text cannot add lines or fake the surrounding structure."""
    return json.dumps(clip(text, limit), ensure_ascii=False)
