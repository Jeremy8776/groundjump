"""Reading and working elements through AT-SPI: the window's elements, one element again, the focus, the
element under a point, and actions that need no keyboard.

A snapshot is three round trips however many elements there are: find them all with Collection.GetMatches,
read every attribute of every one at once, then read the text of the fields. Password fields are never
asked for their text, here or anywhere else.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from ..core.elements import Element, Rect
from .base import PlatformError
from .linux_bus import (
    ACCESSIBLE,
    ACTION,
    CHECKABLE,
    CHECKED,
    COMPONENT,
    DEFUNCT,
    EDITABLE,
    EDITABLE_STATE,
    EXPANDABLE,
    EXPANDED,
    FOCUSED,
    PASSWORD_ROLE,
    ROLES,
    SCREEN,
    SELECTED,
    SENSITIVE,
    SHOWING,
    TEXT,
    Bus,
    Ref,
    has,
)

MAX_ELEMENTS = 250
MAX_VALUE = 500
WANTED = sorted(set(ROLES) - {49})  # scroll panes are read, but only kept when they have a name
TEXT_ROLES = frozenset({"edit", "document", "combobox", "spinner"})


def _rect(extents: Any) -> Rect | None:
    if not isinstance(extents, tuple):
        return None
    x, y, w, h = extents[0]
    return Rect(x, y, w, h) if w > 0 and h > 0 else None


def _named_by_label(elements: list[Element]) -> list[Element]:
    """A list row without a name of its own takes the text inside it, as in GTK list boxes. In tree order."""
    out: list[Element] = []
    for element in elements:
        row = out[-1] if out else None
        if (row and not row.name and row.actions and element.role == "text" and element.name and row.rect
                and element.rect and row.rect.contains(element.rect)):  # fmt: skip
            out[-1] = replace(row, name=element.name)
            continue
        out.append(element)
    return out


class Tree:
    def __init__(self, bus: Bus) -> None:
        self.bus = bus

    def _ask(self, ref: Ref) -> list[tuple[Ref, str, str, Any]]:
        props = self.bus.variant("(s)", (ACCESSIBLE,))
        return [
            (ref, ACCESSIBLE, "GetRole", None),
            (ref, "org.freedesktop.DBus.Properties", "GetAll", props),
            (ref, ACCESSIBLE, "GetState", None),
            (ref, ACCESSIBLE, "GetInterfaces", None),
            (ref, COMPONENT, "GetExtents", self.bus.variant("(u)", (SCREEN,))),
        ]

    def read(self, refs: Sequence[Ref], first_id: int = 1, within: Rect | None = None, keep_all: bool = False) -> list[Element]:
        """Elements in the order of `refs`. Gone, hidden or (unless `keep_all`) uninteresting ones are left out."""
        replies = self.bus.many([request for ref in refs for request in self._ask(ref)])
        found: list[tuple[Ref, dict[str, Any]]] = []
        for n, ref in enumerate(refs):
            role, props, states, interfaces, extents = replies[n * 5 : n * 5 + 5]
            if not all(isinstance(r, tuple) for r in (role, props, states)):
                continue  # it went away while it was being read
            states, rect = states[0], _rect(extents)
            if has(states, DEFUNCT) or not has(states, SHOWING):
                continue
            if within and (rect is None or not within.shared(rect)):
                continue  # scrolled out of sight
            interfaces = set(interfaces[0]) if isinstance(interfaces, tuple) else set()
            raw = {"role": role[0], "props": props[0], "states": states, "interfaces": interfaces, "rect": rect}
            found.append((ref, raw))
        texts = self.bus.many(
            [(ref, TEXT, "GetText", self.bus.variant("(ii)", (0, MAX_VALUE))) for ref, raw in found if self._has_value(raw)]
        )
        elements, texts_left = [], iter(texts)
        for ref, raw in found:
            value = next(texts_left) if self._has_value(raw) else None
            element = self._element(ref, raw, value[0] if isinstance(value, tuple) else "", first_id + len(elements))
            if keep_all or element.actions or (element.role in {"text", "scrollarea"} and element.name):
                elements.append(element)
        return elements

    @staticmethod
    def _has_value(raw: dict[str, Any]) -> bool:
        return raw["role"] != PASSWORD_ROLE and TEXT in raw["interfaces"] and ROLES.get(raw["role"]) in TEXT_ROLES

    def _element(self, ref: Ref, raw: dict[str, Any], value: str, element_id: int) -> Element:
        states, interfaces = raw["states"], raw["interfaces"]
        role = ROLES.get(raw["role"], "custom")
        actions = {"click"} if ACTION in interfaces and role not in {"text", "scrollarea", "image"} else set()
        if EDITABLE in interfaces and has(states, EDITABLE_STATE):
            actions.add("set")
        checkable = has(states, CHECKABLE) or role in {"checkbox", "radiobutton"}
        if checkable and actions:
            actions.add("toggle")
        if role in {"listitem", "treeitem", "tab"}:
            actions.add("select")
        if has(states, EXPANDABLE):
            actions.add("expand")
        return Element(
            id=element_id,
            role=role,
            name=" ".join(str(raw["props"].get("Name", "")).split()),
            value=value if "set" in actions else "",
            enabled=has(states, SENSITIVE),
            focused=has(states, FOCUSED),
            password=raw["role"] == PASSWORD_ROLE,
            checked=has(states, CHECKED) if checkable else None,
            selected=has(states, SELECTED),
            expanded=has(states, EXPANDED) if has(states, EXPANDABLE) else None,
            rect=raw["rect"],
            actions=frozenset(actions),
            hint=str(raw["props"].get("Description", "")),
            handle=ref,
        )

    # -------------------------------------------------------------- looking

    def elements(self, frame: Ref, within: Rect | None) -> tuple[list[Element], bool]:
        """The window's elements in reading order, top to bottom and left to right, and whether some were left out."""
        refs = self.bus.matches(frame, [*WANTED, 49])
        elements = _named_by_label(self.read(refs[: MAX_ELEMENTS * 2], within=within))
        elements.sort(key=lambda e: (e.rect.y if e.rect else 0, e.rect.x if e.rect else 0))
        cut = len(elements) > MAX_ELEMENTS or len(refs) > MAX_ELEMENTS * 2
        return [replace(e, id=n) for n, e in enumerate(elements[:MAX_ELEMENTS], 1)], cut

    def refresh(self, element: Element) -> Element | None:
        found = self.read([element.handle], element.id, keep_all=True)
        return found[0] if found else None

    def focused(self, frame: Ref) -> Element | None:
        refs = self.bus.matches(frame, [], (SHOWING, FOCUSED), count=1)
        found = self.read(refs[:1], keep_all=True)
        return found[0] if found else None

    def at(self, frame: Ref, x: int, y: int) -> Element | None:
        """The deepest element under the point that Groundjump could use, else the deepest of all."""
        here, path, args = frame, [], self.bus.variant("(iiu)", (x, y, SCREEN))
        for _ in range(40):
            try:
                child = Ref(*self.bus.call(here, COMPONENT, "GetAccessibleAtPoint", args)[0])
            except self.bus.GLib.Error:
                break
            if child.path in {"/org/a11y/atspi/null", here.path} or not child.bus:
                break
            path.append(here := child)
        found = self.read(path, keep_all=True)
        useful = [e for e in found if e.actions or e.name]
        return (useful or found or [None])[-1]

    def text(self, element: Element, limit: int = 20_000) -> str:
        if element.password:
            return element.name
        try:
            return self.bus.call(element.handle, TEXT, "GetText", self.bus.variant("(ii)", (0, limit)))[0]
        except self.bus.GLib.Error:
            return element.name

    # --------------------------------------------------------------- acting

    def press(self, element: Element) -> bool:
        """Its first action, as a screen reader would do it. False when it has none."""
        if "click" not in element.actions:
            return False
        try:
            return bool(self.bus.call(element.handle, ACTION, "DoAction", self.bus.variant("(i)", (0,)))[0])
        except self.bus.GLib.Error:
            return False

    def focus(self, element: Element) -> bool:
        try:
            return bool(self.bus.call(element.handle, COMPONENT, "GrabFocus")[0])
        except self.bus.GLib.Error:
            return False

    def set_text(self, element: Element, text: str) -> bool:
        if "set" not in element.actions:
            raise PlatformError("that is not a field I can type into")
        try:
            return bool(self.bus.call(element.handle, EDITABLE, "SetTextContents", self.bus.variant("(s)", (text,)))[0])
        except self.bus.GLib.Error:
            return False
