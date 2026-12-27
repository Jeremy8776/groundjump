"""A fake of the few PyObjC functions the macOS backend uses, so its logic is tested on every system.

It enforces the documented shapes, not just any shape that happens to work: out parameters must be passed as
None and come back as (error, value) tuples (PyObjC), CopyMultipleAttributeValues puts an AXError value or
CFNull where an attribute is missing (AXUIElement.h), AXValueGetValue returns (ok, struct), positions are
floats from the top left, and NSScreen frames count from the bottom left. It also counts every AX message,
since that count is what makes a snapshot slow.
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from types import SimpleNamespace as NS
from typing import Any

UNSUPPORTED, NO_VALUE, CANNOT, INVALID, ACTION_UNSUPPORTED = -25205, -25212, -25204, -25202, -25206
POINT, SIZE, AX_ERROR = 1, 2, 5


class CFNull:
    """kCFNull. PyObjC does not turn it into None."""


NULL = CFNull()


@dataclass(eq=False)
class AXValue:
    kind: int
    value: Any


@dataclass(eq=False)
class Node:
    """One AX element. Attributes as an app would answer them."""

    pid: int
    attrs: dict[str, Any] = field(default_factory=dict)
    children: list[Node] = field(default_factory=list)
    actions: tuple[str, ...] = ()
    settable: frozenset[str] = frozenset()
    parent: Node | None = None
    pressed: int = 0
    opens_dialog: bool = False  # the press arrives, but the app does not answer it in time
    asked: int = 0  # how often somebody asked an Electron app to show its elements
    on_asked: Any = None  # what that app does then

    def add(self, *kids: Node) -> Node:
        for kid in kids:
            kid.parent = self
            self.children.append(kid)
        return self


def node(pid: int, role: str, rect: tuple[int, int, int, int] | None = None, **attrs: Any) -> Node:
    found = Node(pid, {"AXRole": role, **attrs})
    if rect:
        found.attrs["AXPosition"] = AXValue(POINT, NS(x=float(rect[0]), y=float(rect[1])))
        found.attrs["AXSize"] = AXValue(SIZE, NS(width=float(rect[2]), height=float(rect[3])))
    return found


def callback_for(function: Any) -> Any:
    """objc.callbackFor: marks a plain function. Setting the attribute on a bound method fails, as it does there."""

    def wrap(callback: Any) -> Any:
        callback.pyobjc_closure = object()
        return callback

    return wrap


def _out(argument: Any) -> None:
    assert argument is None, "PyObjC out parameters are passed as None"


class Desktop:
    """The pretend Mac: apps, windows front to back, screens, the pointer and every posted event."""

    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.apps: dict[int, Node] = {}
        self.windows: list[dict[str, Any]] = []  # CGWindowListCopyWindowInfo, front to back
        self.front = 0  # pid of the active app, as AX reports it
        self.stale_front = 0  # what NSWorkspace would say without a run loop
        self.on_top: dict[tuple[int, int], Node] = {}  # what a hit test finds, by place
        self.posted: list[NS] = []
        self.mouse = (0.0, 0.0)
        self.displays: list[NS] = []
        self.observers: list[NS] = []
        self.activate_refused = False
        self.bundles: dict[int, str] = {}  # pid -> where its .app is
        self.held = 0  # the modifiers the user holds down. A new event takes them on
        self.may_see = True  # the Screen Recording permission, and how often macOS was told to ask for it
        self.asked_to_see = 0
        self.ax = self._ax()
        self.quartz = self._quartz()
        self.appkit = self._appkit()
        self.cf = self._cf()

    # ------------------------------------------------------------- setting up

    def app(self, pid: int, name: str, *windows: Node) -> Node:
        root = Node(pid, {"AXRole": "AXApplication", "AXTitle": name}).add(*windows)
        root.attrs["AXWindows"] = list(windows)
        if windows:
            root.attrs["AXFocusedWindow"] = windows[0]
        self.apps[pid] = root
        return root

    def window_entry(self, number: int, pid: int, owner: str, rect: tuple[int, int, int, int], name: str = "") -> None:
        bounds = {"X": float(rect[0]), "Y": float(rect[1]), "Width": float(rect[2]), "Height": float(rect[3])}
        entry = {"kCGWindowNumber": number, "kCGWindowOwnerPID": pid, "kCGWindowOwnerName": owner,
                 "kCGWindowLayer": 0, "kCGWindowAlpha": 1.0, "kCGWindowBounds": bounds}  # fmt: skip
        if name:
            entry["kCGWindowName"] = name
        self.windows.append(entry)

    def display(self, number: int, rect: tuple[int, int, int, int], visible: tuple[int, int, int, int], pixels: int) -> None:
        """`visible` is NSScreen.visibleFrame, from the bottom left of the main screen, as AppKit gives it."""
        self.displays.append(NS(id=number, rect=rect, visible=visible, pixels=pixels))

    def notify(self, name: str = "AXValueChanged") -> None:
        for observer in self.observers:
            if name in observer.names:
                observer.pending.append(name)

    # -------------------------------------------------------------------- AX

    def _ax(self) -> NS:
        d = self
        system = Node(0, {"AXRole": "AXSystemWide"})

        def counted(fn):
            def wrapper(*args):
                d.calls[fn.__name__] += 1
                return fn(*args)

            wrapper.__name__ = fn.__name__
            return wrapper

        def read(element: Node, name: str) -> tuple[int, Any]:
            if element is system and name == "AXFocusedApplication":
                return (0, d.apps[d.front]) if d.front in d.apps else (NO_VALUE, None)
            if name == "AXChildren" and element.children:
                return 0, list(element.children)
            if name == "AXParent":
                return (0, element.parent) if element.parent else (NO_VALUE, None)
            if name in element.attrs:
                return 0, element.attrs[name]
            return UNSUPPORTED, None

        @counted
        def AXUIElementCopyAttributeValue(element, name, out):
            _out(out)
            return read(element, name)

        @counted
        def AXUIElementCopyMultipleAttributeValues(element, names, options, out):
            _out(out)
            assert options in (0, 1)
            values = []
            for name in names:
                error, value = read(element, name)
                values.append(value if error == 0 else AXValue(AX_ERROR, error) if error == UNSUPPORTED else NULL)
            return 0, values

        @counted
        def AXUIElementCopyActionNames(element, out):
            _out(out)
            return 0, element.actions

        @counted
        def AXUIElementIsAttributeSettable(element, name, out):
            _out(out)
            return 0, name in element.settable

        @counted
        def AXUIElementPerformAction(element, name):
            if name not in element.actions:
                return ACTION_UNSUPPORTED
            element.pressed += 1
            if element.opens_dialog:
                return CANNOT  # it arrived, but the app answers only once the dialog is closed
            if name == "AXRaise":
                d.front = element.pid
            return 0

        @counted
        def AXUIElementSetAttributeValue(element, name, value):
            if name == "AXManualAccessibility":
                element.asked += 1
                if element.on_asked:
                    element.on_asked()
                return 0 if element.on_asked else UNSUPPORTED
            if name not in element.settable and name not in {"AXFocused", "AXMain", "AXFrontmost"}:
                return CANNOT
            if name == "AXFrontmost" and value:
                d.front = element.pid
            if isinstance(value, AXValue):
                assert value.kind in (POINT, SIZE)
            element.attrs[name] = value
            return 0

        @counted
        def AXUIElementCopyElementAtPosition(element, x, y, out):
            _out(out)
            assert isinstance(x, float) and isinstance(y, float), "positions are CGFloat"
            assert element is system, "only the system-wide element sees what is really on top"
            found = d.on_top.get((round(x), round(y)))
            return (0, found) if found else (NO_VALUE, None)

        def AXUIElementGetPid(element, out):
            _out(out)
            return 0, element.pid

        def AXValueGetValue(value, kind, out):
            _out(out)
            return (True, value.value) if value.kind == kind else (False, None)

        def AXValueCreate(kind, value):
            assert isinstance(value, tuple) and len(value) == 2
            struct = NS(x=value[0], y=value[1]) if kind == POINT else NS(width=value[0], height=value[1])
            return AXValue(kind, struct)

        def AXObserverCreate(pid, callback, out):
            _out(out)
            if not hasattr(callback, "pyobjc_closure"):
                raise TypeError("Callable argument is not a PyObjC closure")
            observer = NS(pid=pid, callback=callback, names=set(), pending=[])
            d.observers.append(observer)
            return 0, observer

        def AXObserverAddNotification(observer, element, name, refcon):
            assert element.attrs.get("AXRole") == "AXApplication"
            observer.names.add(name)
            return 0

        return NS(
            AXUIElementCopyAttributeValue=AXUIElementCopyAttributeValue,
            AXUIElementCopyMultipleAttributeValues=AXUIElementCopyMultipleAttributeValues,
            AXUIElementCopyActionNames=AXUIElementCopyActionNames,
            AXUIElementIsAttributeSettable=AXUIElementIsAttributeSettable,
            AXUIElementPerformAction=AXUIElementPerformAction,
            AXUIElementSetAttributeValue=AXUIElementSetAttributeValue,
            AXUIElementCopyElementAtPosition=AXUIElementCopyElementAtPosition,
            AXUIElementGetPid=AXUIElementGetPid,
            AXUIElementCreateApplication=lambda pid: d.apps.get(pid) or Node(pid, {"AXRole": "AXApplication"}),
            AXUIElementCreateSystemWide=lambda: system,
            AXUIElementSetMessagingTimeout=lambda element, seconds: d.calls.update({f"timeout {element.attrs['AXRole']}": 1}),
            AXIsProcessTrustedWithOptions=lambda options: True,
            AXIsProcessTrusted=lambda: True,
            kAXTrustedCheckOptionPrompt="AXTrustedCheckOptionPrompt",
            AXValueGetValue=AXValueGetValue,
            AXValueCreate=AXValueCreate,
            AXValueGetType=lambda value: value.kind,
            AXValueGetTypeID=lambda: 1001,
            kAXValueTypeCGPoint=POINT, kAXValueTypeCGSize=SIZE, kAXValueTypeAXError=AX_ERROR,
            AXObserverCreate=AXObserverCreate,
            AXObserverAddNotification=AXObserverAddNotification,
            AXObserverGetRunLoopSource=lambda observer: NS(observer=observer),
        )  # fmt: skip

    # ---------------------------------------------------------- CoreFoundation

    def _cf(self) -> NS:
        loops: dict[int, NS] = {}

        def type_id(value: Any) -> int:
            return 1000 if isinstance(value, CFNull) else 1001 if isinstance(value, AXValue) else 7

        def current() -> NS:
            return loops.setdefault(threading.get_ident(), NS(sources=[], stopped=threading.Event()))

        def run(mode: str, seconds: float, once: bool) -> int:
            loop = current()
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline and not loop.stopped.is_set():
                for source in loop.sources:
                    while source.observer.pending:
                        name = source.observer.pending.pop(0)
                        source.observer.callback(source.observer, None, name, None)
                time.sleep(0.002)
            loop.stopped.clear()
            return 2

        return NS(
            CFGetTypeID=type_id, CFNullGetTypeID=lambda: 1000, CFEqual=lambda a, b: a is b, CFHash=id,
            kCFRunLoopDefaultMode="kCFRunLoopDefaultMode", CFRunLoopGetCurrent=current,
            CFRunLoopAddSource=lambda loop, source, mode: loop.sources.append(source),
            CFRunLoopRemoveSource=lambda loop, source, mode: loop.sources.remove(source),
            CFRunLoopRunInMode=run, CFRunLoopStop=lambda loop: loop.stopped.set(),
        )  # fmt: skip

    # ------------------------------------------------------------------ Quartz

    def _quartz(self) -> NS:
        d = self

        def window_list(options, relative):
            assert relative == 0
            return [dict(w) for w in d.windows]

        def mouse_event(source, kind, point, button):
            assert isinstance(point, tuple) and len(point) == 2
            return NS(kind=kind, at=point, button=button, flags=d.held, clicks=0)

        def post(tap, event):
            assert tap == 0
            if hasattr(event, "at"):
                d.mouse = event.at
            d.posted.append(event)

        def scroll_event(source, units, count, *wheels):
            assert len(wheels) == count, "CGEventCreateScrollWheelEvent takes wheelCount wheels"
            return NS(kind="scroll", units=units, wheels=wheels, flags=d.held)

        def ask_to_see():
            d.asked_to_see += 1
            return False

        def unicode(event, length, text):
            assert length == len(text.encode("utf-16-le")) // 2 <= 20
            event.text = text

        def displays(most, ids, count):
            _out(ids)
            _out(count)
            found = [s.id for s in d.displays][:most]
            return 0, tuple(found), len(found)

        def bounds(number):
            x, y, w, h = next(s.rect for s in d.displays if s.id == number)
            return NS(origin=NS(x=float(x), y=float(y)), size=NS(width=float(w), height=float(h)))

        def mode(number):
            return next(s for s in d.displays if s.id == number)

        def set_field(event, field_id, value):
            event.clicks = value

        def set_flags(event, flags):
            event.flags = flags

        return NS(
            kCGWindowListOptionOnScreenOnly=1, kCGWindowListExcludeDesktopElements=16, kCGNullWindowID=0,
            CGWindowListCopyWindowInfo=window_list, kCGHIDEventTap=0,
            CGEventCreateMouseEvent=mouse_event, CGEventPost=post, CGEventSetIntegerValueField=set_field,
            kCGMouseEventClickState=1, kCGMouseButtonLeft=0, kCGMouseButtonRight=1,
            kCGEventLeftMouseDown=1, kCGEventLeftMouseUp=2, kCGEventRightMouseDown=3, kCGEventRightMouseUp=4,
            kCGEventMouseMoved=5, kCGEventLeftMouseDragged=6, kCGScrollEventUnitLine=1,
            CGEventCreateScrollWheelEvent=scroll_event,
            CGEventCreateKeyboardEvent=lambda source, code, down: NS(kind="key", code=code, down=down, flags=d.held),
            CGPreflightScreenCaptureAccess=lambda: d.may_see, CGRequestScreenCaptureAccess=ask_to_see,
            CGEventSetFlags=set_flags, CGEventKeyboardSetUnicodeString=unicode,
            kCGEventFlagMaskCommand=1 << 20, kCGEventFlagMaskControl=1 << 18, kCGEventFlagMaskAlternate=1 << 19,
            kCGEventFlagMaskShift=1 << 17,
            CGEventCreate=lambda source: NS(at=d.mouse),
            CGEventGetLocation=lambda event: NS(x=event.at[0], y=event.at[1]),
            CGGetActiveDisplayList=displays, CGMainDisplayID=lambda: d.displays[0].id, CGDisplayBounds=bounds,
            CGDisplayCopyDisplayMode=mode, CGDisplayModeGetWidth=lambda m: m.rect[2],
            CGDisplayModeGetPixelWidth=lambda m: m.pixels,
        )  # fmt: skip

    # ------------------------------------------------------------------ AppKit

    def _appkit(self) -> NS:
        d = self

        def screen(s: NS) -> NS:
            x, y, w, h = s.visible
            frame = NS(origin=NS(x=float(x), y=float(y)), size=NS(width=float(w), height=float(h)))
            return NS(visibleFrame=lambda: frame, deviceDescription=lambda: {"NSScreenNumber": s.id})

        def running(pid):
            def activate(options):
                if not d.activate_refused:
                    d.front = pid
                return not d.activate_refused

            bundle = NS(path=lambda: d.bundles[pid]) if pid in d.bundles else None  # a program without one has no URL
            return NS(processIdentifier=lambda: pid, activateWithOptions_=activate, bundleURL=lambda: bundle) if pid in d.apps else None

        stale = NS(processIdentifier=lambda: d.stale_front)
        return NS(
            NSScreen=NS(screens=lambda: [screen(s) for s in d.displays]),
            NSRunningApplication=NS(runningApplicationWithProcessIdentifier_=running),
            NSWorkspace=NS(sharedWorkspace=lambda: NS(frontmostApplication=lambda: stale)),
            NSApplicationActivateAllWindows=1,
        )
