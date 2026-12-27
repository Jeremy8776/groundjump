"""A pretend computer in memory, for automated tests. It follows the same contract as a real
backend, including cancel checks while it types, and it records every input it receives."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from ..core.cancel import CancelToken
from ..core.elements import Element, Rect, Snapshot, Window
from ..core.screens import Screen
from .base import Platform, PlatformCaps, PlatformError, Shot, Sight

BUTTON = frozenset({"click"})
FIELD = frozenset({"set"})


def button(name: str, **more: object) -> Element:
    return Element(0, "button", name, actions=BUTTON, **more)  # type: ignore[arg-type]


def field(name: str, **more: object) -> Element:
    return Element(0, "edit", name, actions=FIELD, **more)  # type: ignore[arg-type]


class MockPlatform(Platform):
    def __init__(self, elements: list[Element], *, title: str = "Mail", app: str = "mail") -> None:
        super().__init__(PlatformCaps("Mock", tested=True, drawing=True, painting=True), {"copy": "ctrl+c", "undo": "ctrl+z"})
        self.window = Window(1, title, app, rect=Rect(0, 0, 1000, 800))
        self.others: list[Window] = []
        self.elements: list[Element] = []
        for element in elements:
            self.add(element)
        self.done: list[str] = []  # every input, in order
        self.typed = ""
        self.behind: dict[int, Snapshot] = {}  # what windows that are not in front show, by id
        self.monitors: list[Screen] = []
        self.sights: dict[Screen, Sight] = {}
        self.key_delay = 0.0  # seconds per typed character
        self.on_click: dict[str, Callable[[], None]] = {}
        self.under_pointer: Element | None = None
        self.user_input: float | None = None  # when the pretend user last pressed something

    def add(self, element: Element) -> None:
        number = len(self.elements) + 1
        rect = element.rect or Rect(10, 30 * number, 100, 24)
        self.elements.append(replace(element, id=number, rect=rect, handle=object()))

    def change(self, which: str, /, **values: object) -> None:
        """Something on screen changed by itself."""
        self.elements = [replace(e, **values) if e.name == which else e for e in self.elements]  # type: ignore[arg-type]

    def named(self, name: str) -> Element:
        return next(e for e in self.elements if e.name == name)

    # -- looking
    def snapshot(self) -> Snapshot:
        return Snapshot(self.window, list(self.elements), [self.window, *self.others], screens=self.screens())

    def snapshot_of(self, window: Window) -> Snapshot | None:
        return self.behind.get(window.id)

    def screens(self) -> list[Screen]:
        return list(self.monitors)

    def sight(self, screen: Screen) -> Sight | None:
        return self.sights.get(screen)

    def current_window(self) -> Window | None:
        return self.window

    def refresh(self, element: Element) -> Element | None:
        return next((e for e in self.elements if e.handle is element.handle), None)

    def focused(self) -> Element | None:
        return next((e for e in self.elements if e.focused), None)

    def last_input(self) -> float | None:
        return self.user_input

    def element_at(self, x: int, y: int) -> Element | None:
        return self.under_pointer

    def read_text(self, element: Element) -> str:
        return element.value

    def capture(self) -> Shot:
        from PIL import Image

        return Shot(Image.new("RGB", (1000, 800)), self.window.rect or Rect(0, 0, 1, 1))

    # -- acting
    def click(self, element: Element, how: str, cancel: CancelToken) -> None:
        cancel.check()
        self.done.append(f"click {element.name}")
        if element.checked is not None:
            self.change(element.name, checked=not element.checked)
        if then := self.on_click.get(element.name):
            then()

    def set_text(self, element: Element, text: str, cancel: CancelToken) -> None:
        cancel.check()
        self.done.append(f"set {element.name}={text}")
        self.change(element.name, value=text)

    def type_text(self, text: str, cancel: CancelToken) -> None:
        for char in text:
            cancel.check()
            if self.key_delay:
                cancel.sleep(self.key_delay)
            self.typed += char
        self.done.append(f"type {text}")

    def press(self, keys: str, times: int, cancel: CancelToken) -> None:
        cancel.check()
        self.done.append(f"key {keys} x{times}")

    def scroll(self, direction: str, amount: int, element: Element | None, cancel: CancelToken) -> None:
        cancel.check()
        self.done.append(f"scroll {direction} {amount}")

    def click_at(self, x: int, y: int, how: str, cancel: CancelToken) -> None:
        cancel.check()
        self.done.append(f"click_at {x},{y}")

    def drag(self, x: int, y: int, to_x: int, to_y: int, cancel: CancelToken) -> None:
        cancel.check()
        self.done.append(f"drag {x},{y} {to_x},{to_y}")

    def paint(self, strokes: list[list[tuple[int, int]]], cancel: CancelToken) -> None:
        cancel.check()
        self.done.append(f"paint {strokes}")

    # -- windows and apps
    def focus_window(self, window: Window) -> None:
        self.done.append(f"focus {window.title}")
        self.window = window

    def open_app(self, name: str) -> None:
        if not self.has_app(name):
            raise PlatformError(f"there is no app called {name}")
        self.done.append(f"open {name}")

    def arrange_window(self, window: Window, place: str, screen: Screen | None = None) -> None:
        where = f" on {self.monitors.index(screen) + 1}" if screen else ""
        self.done.append(f"{place} {window.title}{where}".strip())

    def open_url(self, url: str) -> None:
        self.done.append(f"browse {url}")

    def has_app(self, name: str) -> bool:
        return name.casefold() == "notepad"
