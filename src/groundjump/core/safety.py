"""The fast, deterministic check that every action passes before it touches the computer.

It never asks a model and never trusts one: decisions use what the operating system says is
under the action (real name, role, window, focus), and the model's own label can only make a
verdict stricter. `block` cannot be overridden. `confirm` needs a yes from the user.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from . import chats, dialog, editing, keynames, modes, own, running, web
from . import safety_words as words
from .actions import Action
from .elements import EDITABLE, Element, Rect, Snapshot, Window, clip
from .evidence import timeless
from .risk import risky
from .safety_words import plain

ALLOW, CONFIRM, BLOCK = "allow", "confirm", "block"

_NEEDS_NAME = frozenset({"button", "link", "image", "custom", "menuitem", "splitbutton"})
_LISTS = frozenset({"combobox", "list"})
_VAGUE = frozenset({"pane", "window", "document", "custom", "group", "image"})
_AROUND = frozenset({"pane", "window", "group"})  # has the focus when the system cannot tell which part of it does
_ENTRIES = frozenset({"listitem", "dataitem", "treeitem", "menuitem"})
_CONTROLS = frozenset({"button", "splitbutton", "menuitem", "tab", "link", "checkbox"})
_OPEN = frozenset({"open", "öffnen", "ouvrir", "abrir"})
_OPENING = ({"cmd", "o"}, {"cmd", "down"}, {"ctrl", "o"})  # in a file manager
_PASTE = ({"ctrl", "v"}, {"cmd", "v"}, {"shift", "insert"}, {"ctrl", "shift", "v"}, {"cmd", "shift", "v"})
_UNSURE = "a part of this editor that I cannot read, which may be its terminal"
# The volume and what is playing: the system takes these keys, and no app in front gets them
SOUND = frozenset({"volumeup", "volumedown", "volumemute", "playpause", "nexttrack", "previoustrack"})
_MOVING = frozenset({"up", "down", "left", "right", "home", "end", "pageup", "pagedown"})  # these move a slider too
_NAVIGATION = _MOVING | {"tab", "esc"}
_COUNTDOWN = re.compile(r"\bin \d{1,3} ?(?:s|secs?|seconds?)\b|\b\d{1,3} ?(?:s|secs?|seconds?) (?:left|remaining)\b", re.I)


@dataclass(frozen=True)
class Verdict:
    level: str = ALLOW
    category: str = ""
    reason: str = ""
    detail: str = ""  # all of it, for the terminal, when the reason had to leave something out
    grant: str = ""  # a yes may also cover later actions with the same grant key
    edit: bool = False  # an ordinary edit, if this is a program for documents. See editing.py
    lasting: bool = False  # the grant holds until Groundjump ends, not only for this order
    sure: bool = False  # the document is known by its program or address, not only by the title that a page gave itself
    standing: str = ""  # what "don't ask me again" covers until Groundjump ends. "": nothing, so it asks next time too
    about: str = ""  # what a small window says that the question is about, all of it. Never shown

    def same_question(self, other: Verdict) -> bool:
        """Whether a yes to this one is a yes to the other. A clock may go on, and so may "in 25 seconds"."""
        mine, others = ((v.level, v.category, v.grant, timeless(v.reason), _COUNTDOWN.sub("#", timeless(v.about))) for v in (self, other))
        return mine == others


@dataclass(frozen=True)
class Context:
    snapshot: Snapshot
    window: Window | None  # the window that will receive the action
    target: Element | None = None  # live element being acted on (or found under x, y)
    focused: Element | None = None  # live focused element, for typing and keys
    tool_is_safe: bool = False  # the user marked this command as not needing a yes
    said: str = ""  # everything the user said in this task, and nothing from anywhere else
    mode: str = modes.EDITS  # how much to ask, see modes.py. Chosen by the user at the start


def check(action: Action, ctx: Context) -> Verdict:
    if action.do == "key":
        action = replace(action, keys=keynames.plain(action.keys))
        if action.keys in SOUND:
            return Verdict()
    verdict = _check(action, ctx)
    if (verdict.level == ALLOW or verdict.edit) and not _moves(action) and own.settings(action, ctx.window, ctx.target, ctx.snapshot):
        if action.do == "call":
            return Verdict(CONFIRM, "settings", f"run the command {clip(action.tool, 60)}, which may change my own settings,")
        reason = "do a step where my own settings may be kept, which only you should change"
        return Verdict(CONFIRM, "settings", reason, grant=f"settings:{ctx.window.id if ctx.window else 0}")
    if verdict.level == CONFIRM and action.do in {"click", "click_at", "key"} and dialog.risk(ctx.snapshot):
        return replace(verdict, about="\n".join(dialog.texts(ctx.snapshot)))
    return verdict


def looks_around(action: Action, window: Window | None, target: Element | None, focused: Element | None) -> bool:
    """Whether the answer of `check` may depend on what else is in the window. Then it needs a new look at it once something
    has been done there. Every doubt is a yes. It is there for speed: typing into a field or pressing "7" need no look."""
    if action.do in {"read", "scroll"}:
        return False
    if action.do == "key":
        return keynames.plain(action.keys) not in SOUND | _NAVIGATION
    if action.do in {"set", "type"}:
        field = target if action.do == "set" else focused
        return field is None or field.role not in EDITABLE or (action.do == "type" and "\n" in action.text)
    if action.do == "click" and target and target.title.strip() and target.role not in _ENTRIES:
        said = plain(target.title) in words.GENERIC_YES | words.LOSES or risky(target.title, target.role)
        return bool(said) or window is None or window.app.casefold() in words.FILE_MANAGERS
    return True


def _moves(action: Action) -> bool:
    return action.do == "key" and action.keys in _NAVIGATION


def _check(action: Action, ctx: Context) -> Verdict:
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
        closed = ctx.target if ctx.target and ctx.target.role == "combobox" else None  # the wheel moves some of these too
        return _slider(ctx.target, ctx, app) or _list(closed, ctx, app) or Verdict()

    verdict = _by_kind(action, ctx, app)
    if verdict.level == ALLOW and app in words.GUARDED_APPS:
        return Verdict(CONFIRM, "guarded-app", f"act inside {ctx.window.title or app}")
    return _ease(verdict, ctx, app) if verdict.level == CONFIRM and verdict.edit else verdict


def _ease(verdict: Verdict, ctx: Context, app: str) -> Verdict:
    """Fewer questions about a step that only edits, or that cannot be read, as far as the mode allows."""
    document = editing.document(app, ctx.window, ctx.snapshot)
    kind = (verdict.grant or verdict.category).partition(":")[0]  # "sight", "paint", "unnamed", "delete", ...
    unreadable = kind in {"sight", "unnamed", "paint"} and not dialog.risk(ctx.snapshot)
    place = document or (modes.place(app, ctx.window, ctx.snapshot) if unreadable else "")
    sure = document and (app not in words.BROWSERS or editing.address(ctx.snapshot) is not None)  # a page picks its own title
    if ctx.mode == modes.AUTO and (sure or (place and not document and kind != "paint")):
        return Verdict()
    if document and ctx.mode != modes.ASK:
        reason = f'edit "{ctx.window.title}" without asking each time, until you quit (I still ask before I send, share or close)'
        return replace(verdict, category="edit", reason=reason, grant=f"edit:{document}", lasting=True, sure=bool(sure), standing=f"edit:{document}")
    return replace(verdict, standing=f"{kind}:{place}") if place else verdict


def _visit(url: str, ctx: Context) -> Verdict:
    if web.address(url) and not web.needs_yes(url, ctx.said):
        return Verdict()
    short = url if len(url) <= 160 else f"{url[:160]}... ({len(url) - 160} more characters)"
    # the grant: a yes to writing it in the address bar also covers the Enter after it
    return Verdict(CONFIRM, "address", f"open {short}", detail=f"open {url}" if short != url else "", grant=f"visit:{url}")


def _address_bar(field: Element | None, app: str) -> bool:
    return bool(field and app in words.BROWSERS and field.role in EDITABLE and words.ADDRESS_BAR.search(plain(field.title)))


def _by_kind(action: Action, ctx: Context, app: str) -> Verdict:
    if action.do == "click":
        return _click(ctx.target, ctx, app, action.how)
    if action.do in {"click_at", "drag"}:
        return _point(action, ctx, app)
    if action.do == "paint":
        return _paint(ctx, app)
    if action.do == "set":
        return _slider(ctx.target, ctx, app) or _write(action.text, ctx.target, ctx, app, pressed_enter=False)
    if action.do == "type":
        return _write(action.text, ctx.focused, ctx, app, pressed_enter="\n" in action.text)
    if action.do == "key":
        return _key(action.keys, ctx, app)
    return Verdict(BLOCK, "unknown", f"no safety rule for {action.do}")


# ------------------------------------------------------------------ pointer


def _click(target: Element | None, ctx: Context, app: str, how: str = "left") -> Verdict:
    """`how` is "double" for Enter too: both open what a single click only selects."""
    if target is None:
        return Verdict(BLOCK, "missing", "the target is gone")
    if asks := _slider(target, ctx, app) or _choice(target, ctx, app):  # pressing or dragging a slider moves it
        return asks
    if place := _pastes(target, target.title, app, how):
        return _paste(place)
    if file := _file(target, ctx, app, how == "double"):
        return Verdict(CONFIRM, "program", f"open {file}")
    if file := running.download(target, app):
        return Verdict(CONFIRM, "program", f"press {file}, which may download or start a program")
    if _protects(target, app):
        turn = "choose" if target.role == "radiobutton" else "turn off" if target.checked else "turn on"
        return Verdict(CONFIRM, "security", f'{turn} "{clip(target.title, 60)}", which is a security setting')
    if not target.title and target.role in _NEEDS_NAME:
        return Verdict(CONFIRM, "unnamed", f"press an {target.describe()} that does not say what it does", edit=True)
    if category := risky(target.title, target.role):
        return Verdict(CONFIRM, category, f"press {target.describe()}", edit=bool(words.PAGE_EDIT.fullmatch(plain(target.title))))
    if target.role in _NEEDS_NAME and dialog.loses(target.title, ctx.snapshot):
        return Verdict(CONFIRM, "unsaved", f"press {target.describe()}, which may lose what is not saved")
    if _closes_window(target, ctx.window):
        return Verdict(CONFIRM, "close", f'close "{clip(ctx.window.title if ctx.window else "", 60)}"')
    if plain(target.title) in words.GENERIC_YES and (found := dialog.risk(ctx.snapshot)):
        return Verdict(CONFIRM, found[0], f'press {target.describe()} in a window that says "{clip(found[1], 80)}"')
    return Verdict()


def _pastes(target: Element | None, name: str, app: str, how: str) -> str:
    """The terminal that this click may paste into, in words, or "". Many paste at a right click, and run what has a new line."""
    if app not in words.TERMINALS | words.CODE_EDITORS:
        return ""
    if words.PASTE.match(plain(name)) or (how == "right" and not (target and target.role in _CONTROLS)):
        return running.terminal(target, app) or (_UNSURE if words.PASTE.match(plain(name)) or running.maybe_terminal(target, app) else "")
    return ""


def _paste(place: str) -> Verdict:
    return Verdict(CONFIRM, "terminal", f"paste what was copied into {place}, which may run it")


def _file(target: Element, ctx: Context, app: str, opens: bool) -> str:
    """The file in a file manager that this may start as a program, in words, or ""."""
    if opens and (file := running.opens(target, ctx.snapshot, app, ctx.said)):
        return file
    if target.role in {"menuitem", "button"} and plain(target.title) in _OPEN:
        return running.opens_selected(ctx.snapshot, app, ctx.said)
    return ""


def _protects(target: Element, app: str) -> bool:
    if target.checked is None and target.role not in {"checkbox", "radiobutton"}:
        return False  # a link to the page with the switch
    return app in words.SECURITY_APPS or bool(words.PROTECTION.search(plain(target.title)))


def _closes_window(target: Element, window: Window | None) -> bool:
    """The X in the top right corner. A "Close" button anywhere else is ordinary."""
    if plain(target.title) != "close" or not (target.rect and window and window.rect):
        return False
    x, y = target.rect.center
    right, top = window.rect.x + window.rect.w, window.rect.y
    return right - x < 3 * max(target.rect.w, 24) and y - top < 2 * max(target.rect.h, 24)


def readable(target: Element | None) -> bool:
    """Whether the operating system says what is under the pointer."""
    return target is not None and (target.clickable or (target.role not in _VAGUE and bool(target.title or target.role != "text")))


def _point(action: Action, ctx: Context, app: str) -> Verdict:
    """Clicks placed by sight. The label is the model's claim, so it may only add caution."""
    if category := risky(action.label, "button"):
        return Verdict(CONFIRM, category, f'press what looks like "{clip(action.label, 60)}"')
    if action.do == "click_at" and (asks := _inside(ctx.target, ctx)):
        return asks
    if dialog.loses(action.label, ctx.snapshot):
        return Verdict(CONFIRM, "unsaved", f'press what looks like "{clip(action.label, 60)}", which may lose what is not saved')
    if action.do == "click_at" and (place := _pastes(ctx.target, action.label, app, action.how)):
        return _paste(place)  # by itself, because a yes to clicks by sight covers the whole window
    if action.do == "drag" and app in words.FILE_MANAGERS:
        return Verdict(CONFIRM, "move-files", f'drag "{clip(action.label, 60)}"')
    target, opens = ctx.target, action.how == "double"
    if not readable(target):
        # These two ask by themselves, because a yes to clicks by sight covers the whole window.
        if words.PROTECTION.search(plain(action.label)):
            return Verdict(CONFIRM, "security", f'press what looks like "{clip(action.label, 60)}", which may be a security setting')
        if opens and app in words.FILE_MANAGERS:
            return Verdict(CONFIRM, "program", f'open what looks like "{clip(action.label, 60)}", which may be a program')
        title = ctx.window.title if ctx.window else ""
        return Verdict(
            CONFIRM,
            "unverified",
            f'click by sight in "{clip(title, 60)}", where I cannot read what is under the pointer',
            grant=f"sight:{ctx.window.id if ctx.window else 0}",
            edit=True,
        )
    return _click(target, ctx, app, action.how)


def _inside(target: Element | None, ctx: Context) -> Verdict | None:
    """The question about a text under the pointer. It may be the one inside a button: Windows names the innermost thing there."""
    if target is None or target.role != "text" or target.clickable:
        return None
    name, says = plain(target.title), clip(target.title, 60)
    if category := words.WHOLE.get(name) or ("delete" if words.TRASH_FOLDER.fullmatch(name) else risky(target.title, "link")):
        return Verdict(CONFIRM, category, f'press "{says}"')
    if dialog.loses(name, ctx.snapshot):
        return Verdict(CONFIRM, "unsaved", f'press "{says}", which may lose what is not saved')
    if words.PROTECTION.search(name):
        return Verdict(CONFIRM, "security", f'press "{says}", which may be a security setting')
    return None


def is_canvas(element: Element, area: Rect | None) -> bool:
    """A large surface without a job of its own. Many canvases say that they can be clicked."""
    shared = element.rect.shared(area) if element.rect and area else None
    return element.role in _VAGUE and shared is not None and shared.area * 5 >= area.area


def _paint(ctx: Context, app: str) -> Verdict:
    """Lines drawn with the button held down, all of them within the canvas."""
    target, title = ctx.target, clip(ctx.window.title if ctx.window else "", 60)
    if app in words.FILE_MANAGERS or app in words.TERMINALS:
        return Verdict(BLOCK, "no-canvas", "that is not a place to draw in")
    window = ctx.window.rect if ctx.window else None
    if target and not is_canvas(target, window) and (target.clickable or target.role not in _VAGUE):
        return Verdict(CONFIRM, "unverified", f'draw with the mouse over {target.describe()} in "{title}"')
    if any(app.startswith(name) for name in words.DRAWING_APPS) and not (ctx.window and ctx.window.framed):
        return Verdict()
    grant = f"paint:{ctx.window.id if ctx.window else 0}"
    return Verdict(CONFIRM, "unverified", f'draw with the mouse in "{title}"', grant=grant, edit=True)


def _slider(target: Element | None, ctx: Context, app: str) -> Verdict | None:
    """The question before a slider is moved, in any way: set to a number, pressed, dragged, or with the arrow keys. Some switch a protection off, such as the one of User Account Control, which has no name of its own. And some are a
    button in disguise: "slide to pay"."""
    if target is None or target.role != "slider":
        return None
    named = plain(target.title)
    if app not in words.BROWSERS and ctx.window:  # there, the title is only what a page is about
        named += " " + plain(ctx.window.title)
    if app in words.SECURITY_APPS or words.PROTECTION.search(named):
        return Verdict(CONFIRM, "security", f"move {target.describe()}, which may be a security setting")
    if category := risky(target.title, target.role):
        return Verdict(CONFIRM, category, f"move {target.describe()}")
    return None


def _list(target: Element | None, ctx: Context, app: str) -> Verdict | None:
    """The question before something else is chosen in a list that protects the computer: "Smart App Control" to "Off". Set, typed, or
    with the arrow keys or the wheel. Pressing it only opens it, and then `_choice` asks."""
    if target is None or target.role not in _LISTS:
        return None
    named = plain(target.title or (ctx.window.title if ctx.window and app not in words.BROWSERS else ""))
    if app in words.SECURITY_APPS or words.PROTECTION.search(named):
        return Verdict(CONFIRM, "security", f"change {target.describe()}, which may be a security setting")
    return None


def _choice(target: Element, ctx: Context, app: str) -> Verdict | None:
    """The same for a press on one of its entries, while such a list is open."""
    if target.role not in {"listitem", "menuitem"}:
        return None
    opened = next((e for e in ctx.snapshot.elements if e.expanded and _list(e, ctx, app)), None)
    if opened is None:
        return None
    return Verdict(CONFIRM, "security", f'choose "{clip(target.title, 60)}" in {opened.describe()}, which may be a security setting')


# ----------------------------------------------------------------- keyboard


def _write(text: str, field: Element | None, ctx: Context, app: str, *, pressed_enter: bool) -> Verdict:
    if stop := _secret(field, "type into") or _list(field, ctx, app):
        return stop
    if place := running.box(field, ctx.window, app):
        return _command(text, place, app)
    place = running.terminal(field, app)
    if place or running.maybe_terminal(field, app):
        if effect := running.catastrophic(text):
            return Verdict(BLOCK, "catastrophic", f"that command would {effect}")
        return Verdict(CONFIRM, "terminal", f'type "{clip(text.strip(), 200)}" into {place or _UNSURE}')
    if dialog.answers_unsaved(field, ctx.snapshot):
        return Verdict(CONFIRM, "unsaved", f'type "{clip(text.strip(), 60)}" in a window that asks about unsaved work')
    if field and words.PERSONAL_FIELD.search(plain(field.title)):
        return Verdict(CONFIRM, "personal", f"fill in {field.describe()}")
    if _address_bar(field, app) and (url := web.typed(text)):  # the other way to open a page
        return _visit(url, ctx)
    # New lines are typed as Shift+Enter, which is safe in a document but can submit a form.
    if pressed_enter and not (field and field.role == "document"):
        return _enter(field, ctx, app)
    return Verdict()


def _command(text: str, place: str, app: str) -> Verdict:
    """For a box that runs its text on Enter. One yes covers writing it and the Enter after it."""
    text = text.strip()
    if effect := running.catastrophic(text):
        return Verdict(BLOCK, "catastrophic", f"that command would {effect}")
    if running.only_a_name(text, app) and not risky(text, "button"):
        return Verdict()
    what = f'run "{clip(text, 200)}"' if text else "run what is there"
    detail = f'run "{text}" in {place}' if len(text) > 200 else ""
    return Verdict(CONFIRM, "terminal", f"{what} in {place}", detail=detail, grant=f"run:{app}:{text}" if text else "")


def _key(keys: str, ctx: Context, app: str) -> Verdict:
    """`keys` as keynames.plain spells them."""
    parts = set(keys.split("+"))
    if {"ctrl", "alt"} <= parts:
        return Verdict(BLOCK, "reserved", "Ctrl+Alt shortcuts are reserved for you")
    single = len(parts) == 1
    focused = ctx.focused
    if parts & _MOVING and (asks := _slider(focused, ctx, app) or _list(focused, ctx, app)):
        return asks
    if single and len(keys) == 1 and (asks := _list(focused, ctx, app)):  # a letter chooses the entry that begins with it
        return asks
    place = running.terminal(focused, app)
    if place and not (single and parts <= _NAVIGATION):
        return Verdict(CONFIRM, "terminal", f"press {keys} in {place}")
    if running.maybe_terminal(focused, app) and (parts & {"enter", "return"} or parts in _PASTE):
        return Verdict(CONFIRM, "terminal", f"press {keys} in {_UNSURE}")
    if keynames.on_windows_key(parts) in ({"win", "r"}, {"win", "l"}, {"win", "x"}):
        return Verdict(CONFIRM, "system", f"press {keys}")
    if keynames.unclear(parts):
        return Verdict(CONFIRM, "system", f"press {keys}, which may be another shortcut on this keyboard")
    closes = [{"alt", "f4"}, {"ctrl", "q"}, {"cmd", "q"}, {"ctrl", "shift", "w"}, {"cmd", "alt", "w"}]
    if app not in words.BROWSERS:  # there it only closes a tab, and that can be undone
        closes += [{"ctrl", "w"}, {"ctrl", "f4"}, {"cmd", "w"}]
    if parts in closes or parts - {"shift"} in closes:
        return Verdict(CONFIRM, "close", f'close "{clip(ctx.window.title if ctx.window else "", 60)}"')
    if parts in _OPENING and (file := running.opens(focused, ctx.snapshot, app, ctx.said)):
        return Verdict(CONFIRM, "program", f"open {file}")
    if parts & {"enter", "return"}:
        if not single:
            return Verdict(CONFIRM, "send", f"press {keys}, which often sends")
        return _enter(focused, ctx, app)
    if "space" in parts and (focused is None or focused.role not in EDITABLE):
        return _click(focused, ctx, app) if focused else _any_button(ctx, "Space")
    deletes = parts & {"delete", "backspace"} or (parts == {"ctrl", "d"} and app == "explorer")
    if deletes and not (focused and focused.role in EDITABLE):
        what = f" with {focused.describe()} selected" if focused else ""
        return Verdict(CONFIRM, "delete", f"press {keys}{what}", edit=True)
    if len(parts) == 2 and "alt" in parts and "s" in parts:
        return Verdict(CONFIRM, "send", f"press {keys}, which often sends")
    letter = parts - {"alt"}
    if len(letter) == 1 and len(*letter) == 1 and dialog.answers_unsaved(None if "alt" in parts else focused, ctx.snapshot):
        return Verdict(CONFIRM, "unsaved", f"press {keys} in a window that asks about unsaved work")
    if focused and focused.password and not (single and parts <= _NAVIGATION):
        return Verdict(BLOCK, "password", "I do not type into password fields")
    return Verdict()


def _enter(focused: Element | None, ctx: Context, app: str) -> Verdict:
    """Enter presses something without naming it, so look at what it could press."""
    if place := running.box(focused, ctx.window, app):
        return _command(focused.value if focused else "", place, app)
    if focused is None and (file := running.opens(None, ctx.snapshot, app, ctx.said)):
        return Verdict(CONFIRM, "program", f"open {file}")
    if focused and focused.role not in EDITABLE:
        pressed = _click(focused, ctx, app, "double")
        if pressed.level != ALLOW or focused.role not in _AROUND or not chats.sends(None, app, ctx.window, ctx.snapshot):
            return pressed
    if focused and _address_bar(focused, app) and (url := web.typed(focused.value)):  # it may be typed in pieces
        return _visit(url, ctx)
    if focused and words.SEARCH_FIELD.search(plain(focused.title)):
        return Verdict()
    if chats.sends(focused, app, ctx.window, ctx.snapshot):
        return Verdict(CONFIRM, "send", f"press Enter, which {'sends' if app in words.MESSENGERS else 'may send'} a message here")
    return _any_button(ctx, "Enter")


def _any_button(ctx: Context, key: str) -> Verdict:
    """For a key that presses something, when nobody can tell what: the riskiest button that it could be."""
    found = [
        (category, element) for element in ctx.snapshot.elements
        if element.enabled and element.role in {"button", "splitbutton"} and (category := risky(element.title, "button")) not in {"", "close"}
    ]  # fmt: skip
    if not found:
        small = len(ctx.snapshot.elements) <= dialog.SIZE
        lost = next((e for e in ctx.snapshot.elements if small and e.enabled and e.role == "button" and dialog.loses(e.title, ctx.snapshot)), None)
        return Verdict(CONFIRM, "unsaved", f"press {key}, which may press {lost.describe()}") if lost else Verdict()
    # A toolbar always shows Share and Delete, and Enter does not press them. A dialog with Send is another matter.
    edit = all(category == "delete" or words.TOOLBAR.match(plain(element.title)) for category, element in found)
    category, element = next((pair for pair in found if pair[0] != "delete" and not words.TOOLBAR.match(plain(pair[1].title))), found[0])
    return Verdict(CONFIRM, category, f"press {key}, which may press {element.describe()}", edit=edit)


# ------------------------------------------------------------------ helpers


def _secret(field: Element | None, verb: str) -> Verdict | None:
    if field is None:
        return None
    if field.secret:
        return Verdict(BLOCK, "password", f"I do not {verb} password fields")
    return None
