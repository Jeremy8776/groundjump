"""The contract every operating system backend implements.

All methods are synchronous and are called from ONE worker thread owned by the engine, so a
backend may keep thread-bound state (COM, for example). Anything slow must take the cancel
token and check it between small steps, because the stop key relies on that.

Backends must never return Groundjump's own windows, and must never put the content of a
password field in an Element.
"""

from __future__ import annotations

import webbrowser
from abc import ABC, abstractmethod
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from ..core.cancel import CancelToken
from ..core.elements import Element, Rect, Snapshot, Window
from ..core.screens import Screen

if TYPE_CHECKING:
    from PIL.Image import Image


class PlatformError(RuntimeError):
    """An action could not be carried out. The message is shown to the user and the model."""


@dataclass(frozen=True)
class PlatformCaps:
    name: str
    tested: bool
    accessibility: bool = True
    capture: bool = True
    hotkeys: bool = True
    drawing: bool = False  # the overlay can draw freely on this system
    painting: bool = False  # `paint` works: drawing inside an app, with the mouse
    notes: str = ""


@dataclass
class Shot:
    """A picture of the target window, and where that picture sits on the desktop."""

    image: Image
    rect: Rect


@dataclass
class Sight:
    """What is on show in a part of the desktop, for finding a free place to draw. It never leaves this
    computer: no model sees it."""

    image: Image
    rect: Rect  # the part of the desktop in the picture
    windows: list[Rect]  # every window on it, also the ones Groundjump does not work in


@dataclass
class KeyBindings:
    talk: str = "f9"
    stop: str = "ctrl+alt+backspace"
    command_bar: str = "ctrl+alt+enter"
    approve: str = "ctrl+alt+y"
    deny: str = "ctrl+alt+n"


@dataclass
class KeyHandlers:
    """Called on the hotkey thread. Handlers must return quickly and must not raise."""

    stop: Callable[[], None]
    talk: Callable[[bool], None] = lambda down: None
    command_bar: Callable[[], None] = lambda: None
    approve: Callable[[], None] = lambda: None
    deny: Callable[[], None] = lambda: None
    busy: Callable[[], bool] = lambda: False  # while true, a plain Esc also stops


class Hotkeys(ABC):
    """Physical keys only: a backend must ignore keys that Groundjump itself sends."""

    @abstractmethod
    def start(self, bindings: KeyBindings, handlers: KeyHandlers) -> list[str]:
        """Register and return problems. Raise PlatformError if the stop key cannot work."""

    @abstractmethod
    def close(self) -> None: ...


@dataclass
class Platform(ABC):
    caps: PlatformCaps
    shortcuts: dict[str, str] = field(default_factory=dict)
    without_overlay: Callable[[], AbstractContextManager[None]] = nullcontext  # wrap this around taking a picture

    def start(self) -> None:
        """Runs once on the worker thread before anything else."""

    def close(self) -> None:
        """Runs once on the worker thread at the end."""

    # -- looking
    @abstractmethod
    def snapshot(self) -> Snapshot: ...

    def snapshot_of(self, window: Window) -> Snapshot | None:
        """What this window shows, also when another one is in front. It must not move, focus or change anything. A Snapshot
        without a window when it has been closed. None when it cannot be read now, or never by this backend."""
        return None

    @abstractmethod
    def current_window(self) -> Window | None:
        """The window that would receive input now, or None."""

    @abstractmethod
    def refresh(self, element: Element) -> Element | None:
        """Read the element again. None if it has gone."""

    @abstractmethod
    def focused(self) -> Element | None: ...

    @abstractmethod
    def element_at(self, x: int, y: int) -> Element | None: ...

    @abstractmethod
    def read_text(self, element: Element) -> str: ...

    @abstractmethod
    def capture(self) -> Shot: ...

    def screens(self) -> list[Screen]:
        """Asked again for every snapshot, because screens come and go. In the order of
        core.screens.ordered, and also put in Snapshot.screens. Empty when this backend cannot tell."""
        return []

    def sight(self, screen: Screen) -> Sight | None:
        """None when this backend cannot look, or may not look at that screen."""
        return None

    # -- waiting for the screen. Only a way to look sooner: the caller always looks for itself afterwards,
    # because many apps change without telling anyone.
    def watch(self) -> None:
        """Called right before an action: forget earlier changes, and notice new ones from here on. Must be
        cheap and must not raise."""

    def changed(self, seconds: float, cancel: CancelToken) -> bool | None:
        """Wait for a sign of change in the target window since `watch()`. True as soon as there is one, False
        when `seconds` went by without, and None at once when this backend cannot tell. Once `cancel` is
        cancelled it ends at once: with False, or by raising Cancelled."""
        return None

    # -- acting
    @abstractmethod
    def click(self, element: Element, how: str, cancel: CancelToken) -> None: ...

    @abstractmethod
    def set_text(self, element: Element, text: str, cancel: CancelToken) -> None: ...

    @abstractmethod
    def type_text(self, text: str, cancel: CancelToken) -> None: ...

    @abstractmethod
    def press(self, keys: str, times: int, cancel: CancelToken) -> None: ...

    @abstractmethod
    def scroll(self, direction: str, amount: int, element: Element | None, cancel: CancelToken) -> None: ...

    @abstractmethod
    def click_at(self, x: int, y: int, how: str, cancel: CancelToken) -> None: ...

    @abstractmethod
    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken) -> None: ...

    def paint(self, strokes: list[list[tuple[int, int]]], cancel: CancelToken) -> None:
        """Follow each stroke with the mouse button held down, in the window in front."""
        raise PlatformError(f"I cannot draw inside apps on {self.caps.name} yet")

    # -- windows and apps
    @abstractmethod
    def focus_window(self, window: Window) -> None: ...

    @abstractmethod
    def open_app(self, name: str) -> None: ...

    def arrange_window(self, window: Window, place: str, screen: Screen | None = None) -> None:
        """`place` is one of core.arrange.PLACES, on `screen`, or else on the one it is on now. With ""
        it keeps its relative place and size on `screen`."""
        raise PlatformError(f"I cannot move windows on {self.caps.name} yet")

    def open_url(self, url: str) -> None:
        """`url` has passed web.address()."""
        if not webbrowser.open(url):
            raise PlatformError("I could not start a web browser")

    def has_app(self, name: str) -> bool:
        return False

    def pointer(self) -> tuple[int, int, int] | None:
        """x, y, and a counter that changes whenever this backend moves the mouse itself. None when
        that is not known. The one method that any thread may call."""
        return None

    def last_input(self) -> float | None:
        """When the user last pressed a key or a mouse button, as time.monotonic(). Moving the mouse and what
        this backend sends itself do not count. None when that is not known."""
        return None

    def hotkeys(self) -> Hotkeys | None:
        return None
