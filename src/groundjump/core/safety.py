"""The fast, deterministic check that every action passes before it touches the computer.

It never asks a model and never trusts one: decisions use what the operating system says is
under the action (real name, role, window, focus), and the model's own label can only make a
verdict stricter. `block` cannot be overridden. `confirm` needs a yes from the user.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from . import editing, web
from . import safety_words as words
from .actions import Action
from .elements import Element, Rect, Snapshot, Window, clip

ALLOW, CONFIRM, BLOCK = "allow", "confirm", "block"

_EDITABLE = frozenset({"edit", "document", "combobox", "spinner"})
_NEEDS_NAME = frozenset({"button", "link", "image", "custom", "menuitem", "splitbutton"})
_VAGUE = frozenset({"pane", "window", "document", "custom", "group", "image"})
_DIALOG_SIZE = 40
_NAVIGATION = frozenset({"up", "down", "left", "right", "home", "end", "pageup", "pagedown", "tab", "esc"})


@dataclass(frozen=True)
class Verdict:
    level: str = ALLOW
    category: str = ""
    reason: str = ""
    detail: str = ""  # all of it, for the terminal, when the reason had to leave something out
    grant: str = ""  # a yes may also cover later actions with the same grant key
    edit: bool = False  # an ordinary edit, if this is a program for documents. See editing.py
    lasting: bool = False  # the grant holds until Groundjump ends, not only for this order


@dataclass(frozen=True)
class Context:
    snapshot: Snapshot
    window: Window | None  # the window that will receive the action
    target: Element | None = None  # live element being acted on (or found under x, y)
    focused: Element | None = None  # live focused element, for typing and keys
    tool_is_safe: bool = False  # the user marked this command as not needing a yes
    said: str = ""  # everything the user said in this task, and nothing from anywhere else


def check(action: Action, ctx: Context) -> Verdict:
    do = action.do
    if do in {"say", "ask", "done", "wait", "look", "label", "mark", "draw", "erase"}:
        return Verdict()
    if do == "call":
        if ctx.tool_is_safe:
            return Verdict()
        return Verdict(CONFIRM, "command", f"run the command {clip(action.tool, 60)}")
    if do == "browse":
        if not web.address(action.url):
            return Verdict(BLOCK, "address", "that is not a web address I may open")
        return _visit(web.address(action.url), ctx)
    if do in {"open", "focus_window"}:
        return Verdict()

    app = ctx.window.app.casefold() if ctx.window else ""
    if ctx.window is None:
        return Verdict(BLOCK, "no-window", "there is no target window")
    if app in words.FORBIDDEN_APPS:
        return Verdict(BLOCK, "system-prompt", "only you may answer a Windows security prompt")
    if do == "read":
        return _secret(ctx.target, "read") or Verdict()
    if do == "scroll":
        return Verdict()

    verdict = _by_kind(action, ctx, app)
    if verdict.level == ALLOW and app in words.GUARDED_APPS:
        return Verdict(CONFIRM, "guarded-app", f"act inside {ctx.window.title or app}")
    if verdict.level == CONFIRM and verdict.edit and (document := editing.document(app, ctx.window, ctx.snapshot)):
        reason = f'edit "{ctx.window.title}" without asking each time, until you quit (I still ask before I send, share or close)'
        return replace(verdict, category="edit", reason=reason, grant=f"edit:{document}", lasting=True)
    return verdict


def _visit(url: str, ctx: Context) -> Verdict:
    if web.address(url) and not web.needs_yes(url, ctx.said):
        return Verdict()
    short = url if len(url) <= 160 else f"{url[:160]}... ({len(url) - 160} more characters)"
    # the grant: a yes to writing it in the address bar also covers the Enter after it
    return Verdict(CONFIRM, "address", f"open {short}", detail=f"open {url}" if short != url else "", grant=f"visit:{url}")


def _address_bar(field: Element | None, app: str) -> bool:
    return bool(field and app in words.BROWSERS and field.role in _EDITABLE and words.ADDRESS_BAR.search(plain(field.title)))


def _by_kind(action: Action, ctx: Context, app: str) -> Verdict:
    if action.do == "click":
        return _click(ctx.target, ctx)
    if action.do in {"click_at", "drag"}:
        return _point(action, ctx)
    if action.do == "paint":
        return _paint(ctx, app)
    if action.do == "set":
        return _write(action.text, ctx.target, ctx, app, pressed_enter=False)
    if action.do == "type":
        return _write(action.text, ctx.focused, ctx, app, pressed_enter="\n" in action.text)
    if action.do == "key":
        return _key(action.keys, ctx, app)
    return Verdict(BLOCK, "unknown", f"no safety rule for {action.do}")


# ------------------------------------------------------------------ pointer


def _click(target: Element | None, ctx: Context) -> Verdict:
    if target is None:
        return Verdict(BLOCK, "missing", "the target is gone")
    if not target.title and target.role in _NEEDS_NAME:
        return Verdict(CONFIRM, "unnamed", f"press an {target.describe()} that does not say what it does", edit=True)
    if category := risky(target.title, target.role):
        return Verdict(CONFIRM, category, f"press {target.describe()}", edit=bool(words.PAGE_EDIT.fullmatch(plain(target.title))))
    if _closes_window(target, ctx.window):
        return Verdict(CONFIRM, "close", f'close "{clip(ctx.window.title if ctx.window else "", 60)}"')
    if plain(target.title) in words.GENERIC_YES and (found := _dialog_risk(ctx.snapshot)):
        return Verdict(CONFIRM, found[0], f'press {target.describe()} in a window that says "{clip(found[1], 80)}"')
    return Verdict()


def _closes_window(target: Element, window: Window | None) -> bool:
    """The X in the top right corner. A "Close" button anywhere else is ordinary."""
    if plain(target.title) != "close" or not (target.rect and window and window.rect):
        return False
    x, y = target.rect.center
    right, top = window.rect.x + window.rect.w, window.rect.y
    return right - x < 3 * max(target.rect.w, 24) and y - top < 2 * max(target.rect.h, 24)


def readable(target: Element | None) -> bool:
    """Whether the operating system says what is under the pointer."""
    return target is not None and (target.role not in _VAGUE or target.clickable)


def _point(action: Action, ctx: Context) -> Verdict:
    """Clicks placed by sight. The label is the model's claim, so it may only add caution."""
    if category := risky(action.label, "button"):
        return Verdict(CONFIRM, category, f'press what looks like "{clip(action.label, 60)}"')
    if action.do == "drag" and ctx.window and ctx.window.app.casefold() in {"explorer", "finder", "nautilus"}:
        return Verdict(CONFIRM, "move-files", f'drag "{clip(action.label, 60)}"')
    target = ctx.target
    if not readable(target):
        title = ctx.window.title if ctx.window else ""
        return Verdict(
            CONFIRM,
            "unverified",
            f'click by sight in "{clip(title, 60)}", where I cannot read what is under the pointer',
            grant=f"sight:{ctx.window.id if ctx.window else 0}",
            edit=True,
        )
    return _click(target, ctx)


def is_canvas(element: Element, area: Rect | None) -> bool:
    """A large surface without a job of its own. Many canvases say that they can be clicked."""
    shared = element.rect.shared(area) if element.rect and area else None
    return element.role in _VAGUE and shared is not None and shared.area * 5 >= area.area


def _paint(ctx: Context, app: str) -> Verdict:
    """Lines drawn with the button held down, all of them within the canvas."""
    target, title = ctx.target, clip(ctx.window.title if ctx.window else "", 60)
    if app in {"explorer", "finder", "nautilus"} or app in words.TERMINALS:
        return Verdict(BLOCK, "no-canvas", "that is not a place to draw in")
    window = ctx.window.rect if ctx.window else None
    if target and not is_canvas(target, window) and (target.clickable or target.role not in _VAGUE):
        return Verdict(CONFIRM, "unverified", f'draw with the mouse over {target.describe()} in "{title}"')
    if any(app.startswith(name) for name in words.DRAWING_APPS):
        return Verdict()
    grant = f"paint:{ctx.window.id if ctx.window else 0}"
    return Verdict(CONFIRM, "unverified", f'draw with the mouse in "{title}"', grant=grant, edit=True)


# ----------------------------------------------------------------- keyboard


def _write(text: str, field: Element | None, ctx: Context, app: str, *, pressed_enter: bool) -> Verdict:
    if secret := _secret(field, "type into"):
        return secret
    if app in words.TERMINALS or _is_run_box(ctx.window):
        for pattern, effect in words.CATASTROPHIC:
            if pattern.search(text):
                return Verdict(BLOCK, "catastrophic", f"that command would {effect}")
        return Verdict(CONFIRM, "terminal", f'type "{clip(text.strip(), 200)}" into a terminal')
    if field and words.PERSONAL_FIELD.search(plain(field.title)):
        return Verdict(CONFIRM, "personal", f"fill in {field.describe()}")
    if _address_bar(field, app) and (url := web.typed(text)):  # the other way to open a page
        return _visit(url, ctx)
    # New lines are typed as Shift+Enter, which is safe in a document but can submit a form.
    if pressed_enter and not (field and field.role == "document"):
        return _enter(field, ctx, app)
    return Verdict()


def _key(keys: str, ctx: Context, app: str) -> Verdict:
    parts = set(keys.casefold().replace(" ", "").split("+"))
    if {"ctrl", "alt"} <= parts:
        return Verdict(BLOCK, "reserved", "Ctrl+Alt shortcuts are reserved for you")
    single = len(parts) == 1
    if app in words.TERMINALS and not (single and parts <= _NAVIGATION):
        return Verdict(CONFIRM, "terminal", f"press {keys} in a terminal")
    if parts in ({"win", "r"}, {"win", "l"}, {"win", "x"}):
        return Verdict(CONFIRM, "system", f"press {keys}")
    closes = [{"alt", "f4"}, {"ctrl", "q"}, {"cmd", "q"}, {"ctrl", "shift", "w"}]
    if app not in words.BROWSERS:  # there it only closes a tab, and that can be undone
        closes += [{"ctrl", "w"}, {"ctrl", "f4"}, {"cmd", "w"}]
    if parts in closes:
        return Verdict(CONFIRM, "close", f'close "{clip(ctx.window.title if ctx.window else "", 60)}"')
    focused = ctx.focused
    if parts & {"enter", "return"}:
        if not single:
            return Verdict(CONFIRM, "send", f"press {keys}, which often sends")
        return _enter(focused, ctx, app)
    if "space" in parts and focused and focused.role not in _EDITABLE:
        return _click(focused, ctx)
    if parts & {"delete", "backspace"} and not (focused and focused.role in _EDITABLE):
        what = f" with {focused.describe()} selected" if focused else ""
        return Verdict(CONFIRM, "delete", f"press {keys}{what}", edit=True)
    if len(parts) == 2 and "alt" in parts and "s" in parts:
        return Verdict(CONFIRM, "send", f"press {keys}, which often sends")
    if focused and focused.password and not (single and parts <= _NAVIGATION):
        return Verdict(BLOCK, "password", "I do not type into password fields")
    return Verdict()


def _enter(focused: Element | None, ctx: Context, app: str) -> Verdict:
    """Enter presses something without naming it, so look at what it could press."""
    if focused and focused.role not in _EDITABLE:
        return _click(focused, ctx)
    if focused and _address_bar(focused, app) and (url := web.typed(focused.value)):  # it may be typed in pieces
        return _visit(url, ctx)
    if focused and words.SEARCH_FIELD.search(plain(focused.title)):
        return Verdict()
    if app in words.MESSENGERS:
        return Verdict(CONFIRM, "send", "press Enter, which sends a message in this app")
    if _is_run_box(ctx.window):
        return Verdict(CONFIRM, "system", "run this command")
    found = [
        (category, element) for element in ctx.snapshot.elements
        if element.enabled and element.role in {"button", "splitbutton"} and (category := risky(element.title, "button")) not in {"", "close"}
    ]  # fmt: skip
    if not found:
        return Verdict()
    # A toolbar always shows Share and Delete, and Enter does not press them. A dialog with Send is another matter.
    edit = all(category == "delete" or words.TOOLBAR.match(plain(element.title)) for category, element in found)
    category, element = next((pair for pair in found if pair[0] != "delete" and not words.TOOLBAR.match(plain(pair[1].title))), found[0])
    return Verdict(CONFIRM, category, f"press Enter, which may press {element.describe()}", edit=edit)


# ------------------------------------------------------------------ helpers


def plain(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.casefold().replace("'", "").replace("’", "")).split())


def risky(name: str, role: str) -> str:
    """Category of danger in a control's name, or "". """
    text = words.HARMLESS.sub(" ", plain(name))
    if role == "link" and len(text.split()) > 6:
        return ""  # a headline, not a command
    if role in {"edit", "document", "combobox", "text", "tab"}:
        return ""
    for category, pattern in words.RISKY.items():
        if pattern.search(text):
            return category
    return ""


def _secret(field: Element | None, verb: str) -> Verdict | None:
    if field is None:
        return None
    if field.password or (field.role in _EDITABLE and words.SECRET_FIELD.search(plain(field.title))):
        return Verdict(BLOCK, "password", f"I do not {verb} password fields")
    return None


def _dialog_risk(snapshot: Snapshot) -> tuple[str, str] | None:
    if len(snapshot.elements) > _DIALOG_SIZE:
        return None
    texts = [snapshot.window.title] if snapshot.window else []
    texts += [e.name for e in snapshot.elements if e.role in {"text", "pane", "group", "window", "document"}]
    for text in texts:
        if category := risky(text, "button"):
            return category, text
    return None


def _is_run_box(window: Window | None) -> bool:
    return bool(window and window.app.casefold() == "explorer" and plain(window.title) == "run")
