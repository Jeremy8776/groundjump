"""Reading the macOS accessibility (AX) tree, one element at a time, with as few round trips as possible.

Every AX call is a message to another process, so its count is what makes a snapshot slow. One
AXUIElementCopyMultipleAttributeValues reads everything an element needs. Action names and whether a value
can be set cost one more call each, so they are only asked where the role leaves it open.

PyObjC calling conventions, from its documentation and its own tests: an out parameter is passed as None and
comes back as an extra return value, so `AXUIElementCopyAttributeValue(e, name, None)` returns
`(error, value)`. AXValueGetValue returns `(ok, struct)`. The array from CopyMultipleAttributeValues can hold
an AXValue of the error type or CFNull where an attribute is missing (AXUIElement.h).

All positions are AX positions: points, from the top left of the main screen, as CGEvent uses them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..core.elements import Element, Rect

ROLES = {
    "AXButton": "button", "AXCheckBox": "checkbox", "AXRadioButton": "radiobutton", "AXTextField": "edit",
    "AXTextArea": "document", "AXComboBox": "combobox", "AXPopUpButton": "combobox", "AXLink": "link",
    "AXMenuItem": "menuitem", "AXMenuBarItem": "menuitem", "AXMenuButton": "button", "AXRow": "listitem",
    "AXCell": "dataitem", "AXStaticText": "text", "AXImage": "image", "AXSlider": "slider", "AXTabGroup": "tablist",
    "AXDisclosureTriangle": "button", "AXHeading": "text", "AXIncrementor": "spinner", "AXSearchField": "edit",
}  # fmt: skip
ATTRIBUTES = [
    "AXRole", "AXSubrole", "AXTitle", "AXDescription", "AXValue", "AXEnabled", "AXFocused", "AXPosition", "AXSize",
    "AXHelp", "AXPlaceholderValue", "AXSelected", "AXExpanded", "AXHeader", "AXVisibleRows", "AXVisibleChildren", "AXChildren",
]  # fmt: skip
WINDOW_ATTRIBUTES = ["AXTitle", "AXPosition", "AXSize"]
# Apple's role documentation gives these the AXPress action, so there is no need to ask. If one lacks it after all,
# the press fails and the click goes by position, hit tested.
PRESSED = frozenset({
    "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuItem", "AXMenuBarItem", "AXMenuButton",
    "AXLink", "AXDisclosureTriangle",
})  # fmt: skip
# Never pressed, so asking would only cost a round trip.
NEVER_PRESSED = frozenset({
    "AXStaticText", "AXTextField", "AXTextArea", "AXSearchField", "AXWindow", "AXScrollArea", "AXScrollBar",
    "AXSplitGroup", "AXSplitter", "AXToolbar", "AXMenuBar", "AXMenu", "AXList", "AXTable", "AXOutline", "AXColumn",
    "AXBrowser", "AXWebArea", "AXLayoutArea", "AXHeading", "AXValueIndicator", "AXApplication", "AXSlider",
    "AXIncrementor", "AXTabGroup", "AXSheet", "AXDrawer", "AXGrowArea", "AXRuler", "AXProgressIndicator",
})  # fmt: skip
SETTABLE = frozenset({"AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"})
TABLES = frozenset({"AXTable", "AXOutline"})  # read by their visible rows, plus the header
CLIPS = frozenset({"AXScrollArea"})  # what lies outside one of these is scrolled away
UNCLIPPED = frozenset({"AXMenu"})  # an open menu may stand outside its window
MAX_PARENTS = 12  # how far up a hit test may be from the element meant
SUCCESS = 0
CANNOT_COMPLETE = -25204  # kAXErrorCannotComplete: the app did not answer in time
INVALID_ELEMENT = -25202  # kAXErrorInvalidUIElement: it has gone


@dataclass(frozen=True)
class Frameworks:
    """The PyObjC modules, or fakes of them in tests."""

    ax: Any  # ApplicationServices
    quartz: Any
    appkit: Any
    cf: Any  # CoreFoundation
    callback_for: Any  # objc.callbackFor: a function that macOS keeps has to be wrapped with it


def load() -> Frameworks:
    import AppKit
    import ApplicationServices
    import CoreFoundation
    import objc
    import Quartz

    return Frameworks(ApplicationServices, Quartz, AppKit, CoreFoundation, objc.callbackFor)


@dataclass(frozen=True)
class Handle:
    """What Element.handle holds on macOS: the AX element, and the part of the screen it can be seen in."""

    ref: Any
    clip: Rect | None = None
    web: bool = False  # inside web content, where plain groups can be pressed


def constant(module: Any, *names: str) -> Any:
    """Apple renamed some constants (kAXValueCGPointType became kAXValueTypeCGPoint). Either will do."""
    for name in names:
        if hasattr(module, name):
            return getattr(module, name)
    raise AttributeError(names[0])


class Reader:
    """Reads elements of the AX tree. Holds no state between snapshots except the framework."""

    def __init__(self, fw: Frameworks) -> None:
        self.fw = fw
        ax = fw.ax
        self.point_type = constant(ax, "kAXValueTypeCGPoint", "kAXValueCGPointType")
        self.size_type = constant(ax, "kAXValueTypeCGSize", "kAXValueCGSizeType")
        self.error_type = constant(ax, "kAXValueTypeAXError", "kAXValueAXErrorType")
        self.system = ax.AXUIElementCreateSystemWide()

    # ------------------------------------------------------------ values

    def plain(self, value: Any) -> Any:
        """None for CFNull and for an AX error put in place of a value."""
        if value is None or isinstance(value, (str, int, float)):
            return value
        cf, ax = self.fw.cf, self.fw.ax
        kind = cf.CFGetTypeID(value)
        if kind == cf.CFNullGetTypeID():
            return None
        if kind == ax.AXValueGetTypeID() and ax.AXValueGetType(value) == self.error_type:
            return None
        return value

    def get(self, ref: Any, name: str) -> Any:
        error, value = self.fw.ax.AXUIElementCopyAttributeValue(ref, name, None)
        return self.plain(value) if error == SUCCESS else None

    def many(self, ref: Any, names: list[str]) -> dict[str, Any] | None:
        """One round trip. None when the element has gone."""
        error, values = self.fw.ax.AXUIElementCopyMultipleAttributeValues(ref, names, 0, None)
        if error != SUCCESS or values is None:
            return None
        return {name: self.plain(value) for name, value in zip(names, values, strict=True)}

    def rect(self, position: Any, size: Any) -> Rect | None:
        if position is None or size is None:
            return None
        ax = self.fw.ax
        ok_p, point = ax.AXValueGetValue(position, self.point_type, None)
        ok_s, extent = ax.AXValueGetValue(size, self.size_type, None)
        if not (ok_p and ok_s):
            return None
        return Rect(round(point.x), round(point.y), round(extent.width), round(extent.height))

    def pid(self, ref: Any) -> int:
        error, pid = self.fw.ax.AXUIElementGetPid(ref, None)
        return int(pid) if error == SUCCESS else 0

    def same(self, a: Any, b: Any) -> bool:
        return a is b or bool(self.fw.cf.CFEqual(a, b))

    # ---------------------------------------------------------- elements

    def read(self, handle: Handle, element_id: int) -> tuple[Element | None, list[Handle], bool]:
        """The element, its children worth visiting, and whether it can be seen at all."""
        got = self.many(handle.ref, ATTRIBUTES)
        if got is None:
            return None, [], False
        ax_role = str(got["AXRole"] or "")
        role = ROLES.get(ax_role, "custom")
        whole = self.rect(got["AXPosition"], got["AXSize"])
        clip = None if ax_role in UNCLIPPED else handle.clip
        seen = whole.shared(clip) if whole and clip else whole
        hidden = bool(whole and whole.area and clip and seen is None)
        web = handle.web or ax_role == "AXWebArea"
        if ax_role in CLIPS and seen is not None:
            clip = seen
        rows = got["AXVisibleRows"] if ax_role in TABLES else None
        children = [] if hidden else list(rows if rows is not None else got["AXVisibleChildren"] or got["AXChildren"] or [])
        if rows is not None and not hidden and got["AXHeader"] is not None:
            children.insert(0, got["AXHeader"])  # the column titles are not among the rows
        kids = [Handle(child, clip, web) for child in children]
        password = got["AXSubrole"] == "AXSecureTextField"
        actions = self._actions(handle.ref, ax_role, web)
        value = got["AXValue"]
        checked = bool(value) if role in {"checkbox", "radiobutton"} else None
        text_value = value if isinstance(value, (str, int, float)) else None
        name = str(got["AXTitle"] or got["AXDescription"] or (text_value if role == "text" else "") or "")
        expanded = got["AXExpanded"]
        element = Element(
            id=element_id,
            role=role,
            name=" ".join(name.split()),
            value="" if password or checked is not None or text_value is None else str(text_value),
            enabled=got["AXEnabled"] is not False,
            focused=bool(got["AXFocused"]),
            password=password,
            checked=checked,
            selected=bool(got["AXSelected"]),
            expanded=None if expanded is None else bool(expanded),
            rect=seen,
            actions=frozenset(actions),
            hint=str(got["AXHelp"] or got["AXPlaceholderValue"] or ""),
            handle=Handle(handle.ref, handle.clip, handle.web),
        )
        return element, kids, not hidden

    def _actions(self, ref: Any, ax_role: str, web: bool) -> set[str]:
        ax, actions = self.fw.ax, set()
        if ax_role in PRESSED:
            actions.add("click")
        elif ax_role not in NEVER_PRESSED and (ax_role != "AXGroup" or web):
            error, names = ax.AXUIElementCopyActionNames(ref, None)
            if error == SUCCESS and "AXPress" in (names or ()):
                actions.add("click")
        if ax_role in SETTABLE:
            error, settable = ax.AXUIElementIsAttributeSettable(ref, "AXValue", None)
            if error == SUCCESS and settable:
                actions.add("set")
        return actions

    # ------------------------------------------------------------ pointing

    def at(self, x: float, y: float) -> Any:
        """What is really on top at that place, in any app. None when nothing answers."""
        error, ref = self.fw.ax.AXUIElementCopyElementAtPosition(self.system, float(x), float(y), None)
        return ref if error == SUCCESS else None

    def lands_on(self, wanted: Any, x: float, y: float, pid: int) -> bool:
        """True when a click at x, y would reach `wanted` or something inside it, in the app `pid`."""
        node = self.at(x, y)
        if node is None or self.pid(node) != pid:
            return False
        for _ in range(MAX_PARENTS):
            if self.same(node, wanted):
                return True
            node = self.get(node, "AXParent")
            if node is None:
                return False
        return False
