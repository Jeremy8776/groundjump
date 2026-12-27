"""The action vocabulary, and a parser that yields actions while a model is still writing.

The wire format is one JSON object per line. Plain text output is the only thing every
model and every server supports, and a line is complete (so it can run) long before the
reply is. Invariants: text inside <think> blocks is never parsed as an action, and a
malformed object becomes an `ActionError`, never a guess. Two other spellings with one clear meaning are
taken: `{"click_at":{...}}`, and a "click" with x and y instead of an id.

`{"do":"click","how":"left","ids":[3,4,5]}` is short for three click lines, and becomes three single
clicks, so safety, history and stop stay per click. When the object starts exactly like that, with the kind
of press before the ids, each id runs as soon as the comma or bracket after it is written, never while a
number may still grow. Without "how" in front, it could still follow ("how":"right"), so nothing runs before
the object is complete.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, fields, replace
from typing import Any

from .arrange import PLACES
from .drawing import SHAPES, SPOTS, DrawingError, strokes
from .matching import normalise

# do -> (required fields, optional fields)
SPECS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "click": (("id",), ("how",)),
    "repeat": (("name",), ("until", "times", "how")),  # see reflex.py
    "set": (("id", "text"), ()),
    "type": (("text",), ()),
    "key": (("keys",), ("times",)),
    "scroll": (("dir",), ("id", "amount")),
    "read": (("id",), ()),
    "focus_window": (("title",), ()),
    "window": ((), ("to", "title", "screen")),
    "open": (("app",), ()),
    "browse": (("url",), ()),
    "look": ((), ("x", "y", "to_x", "to_y")),  # with all four: that part of the picture, enlarged
    "click_at": (("x", "y"), ("label", "how")),  # without a label: see executor._look_up
    "drag": (("x", "y", "to_x", "to_y", "label"), ()),
    "label": (("text",), ("id", "x", "y")),
    "mark": ((), ("shape", "id", "x", "y", "to_x", "to_y")),
    "draw": (("path",), ("colour", "fill", "width", "at", "screen")),
    "paint": (("path",), ("id", "x", "y", "to_x", "to_y")),
    "text_size": (("to",), ()),
    "erase": ((), ()),
    "wait": ((), ("ms", "until", "gone")),  # with words: see watching.py
    "say": (("text",), ()),
    "ask": (("text",), ()),
    "call": (("tool",), ("args",)),
    "plan": (("steps",), ()),  # see making.py
    "tick": (("step",), ()),
    "done": ((), ("text",)),
}

# These never touch the computer, so they skip pacing and screen checks.
PASSIVE = frozenset({"label", "mark", "draw", "erase", "text_size", "wait", "say", "ask", "done", "look", "read", "plan", "tick"})
HOWS = ("left", "double", "right")
DIRS = ("up", "down", "left", "right", "top", "bottom")
SIZE_WAYS = ("bigger", "smaller")
MAX_TEXT = 20_000
MAX_IDS = 50
MAX_STEPS, MAX_STEP = 40, 800  # parts of a plan, and characters in one
# The start of a batch that can run before it is finished: what kind of press it is, then the ids.
_EARLY = re.compile(r'\{\s*"do"\s*:\s*"click"\s*,\s*"how"\s*:\s*"(left|right|double)"\s*,\s*"ids"\s*:\s*\[\s*((?:\d+\s*,\s*)*\d+)\s*[,\]]')


class ActionError(ValueError):
    """The model produced something that is not a valid action."""


@dataclass(frozen=True)
class Action:
    do: str
    id: int | None = None
    text: str = ""
    how: str = "left"
    keys: str = ""
    times: int = 1
    dir: str = ""
    amount: int = 3
    title: str = ""
    app: str = ""
    url: str = ""
    to: str = ""
    screen: str = ""  # a number or a name, see screens.find_screen
    at: str = ""  # where a drawing goes, see drawing.SPOTS
    label: str = ""
    name: str = ""  # what a reflex presses, found again by name on every new screen
    until: str = ""  # a reflex or a wait ends when this shows
    gone: str = ""  # a wait ends when this does not show any more
    x: float | None = None
    y: float | None = None
    to_x: float | None = None
    to_y: float | None = None
    shape: str = "circle"
    path: str = ""
    colour: str = ""
    fill: str = ""
    width: float = 6
    ms: int = 300
    steps: tuple[str, ...] = ()  # the parts of a plan
    step: int = 0  # one of them, from 1
    tool: str = ""
    args: dict[str, Any] | None = None

    def short(self) -> str:
        """Compact form for history lines shown back to the model."""
        out: dict[str, Any] = {"do": self.do}
        required, optional = SPECS[self.do]
        for name in (*required, *optional):
            value = getattr(self, name)
            if value is None or (name in optional and value == _DEFAULTS[name]) or (name == "times" and not value):
                continue
            if isinstance(value, str) and len(value) > 80:
                value = value[:77] + "..."
            out[name] = value
        return json.dumps(out, ensure_ascii=False)


_DEFAULTS = {f.name: f.default for f in fields(Action)}
_INTS = {"id", "times", "amount", "ms", "step"}
_FLOATS = {"x", "y", "to_x", "to_y", "width"}
_LIMITS = {"times": (1, 50), "amount": (1, 50), "ms": (0, 10_000)}


def parse_action(raw: Any) -> Action:
    """Validate one decoded object. Unknown fields are ignored, missing ones are errors."""
    if not isinstance(raw, dict):
        raise ActionError("an action must be a JSON object")
    raw = _plain(raw)
    do = raw.get("do")
    if not isinstance(do, str) or do not in SPECS:
        raise ActionError(f"unknown action {do!r}")
    required, optional = SPECS[do]
    values: dict[str, Any] = {"do": do}
    for name in (*required, *optional):
        value = raw.get(name)
        if value is None:
            if name in required:
                raise ActionError(f"{do} needs {name!r}")
            continue
        values[name] = _coerce(do, name, value)
    if do == "draw" and "color" in raw and "colour" not in values:  # the spelling most models know best
        values["colour"] = _coerce(do, "colour", raw["color"])
    action = Action(**values)
    if action.how not in HOWS:
        raise ActionError(f"how must be one of {HOWS}")
    if do == "scroll" and action.dir not in DIRS:
        raise ActionError(f"dir must be one of {DIRS}")
    if do == "window":
        place = _place(action.to)
        if action.screen and place == "next_screen":
            place = ""
        if place not in PLACES and (place or not action.screen):
            raise ActionError(f"to must be one of {PLACES}, or name a screen")
        return replace(action, to=place)
    if do == "repeat":
        if not action.name.strip():
            raise ActionError("repeat needs a name to press")
        # times: an exact count when there is no "until", else only a limit. 0: not given
        return replace(action, times=action.times if "times" in values else 0)
    if do == "wait" and not all(normalise(words) for words in (action.until, action.gone) if words):
        raise ActionError("wait needs words in until or gone")
    if do == "text_size" and action.to not in SIZE_WAYS:
        raise ActionError(f"to must be one of {SIZE_WAYS}")
    if do == "label" and action.id is None and (action.x is None or action.y is None):
        raise ActionError("label needs an id, or x and y")
    if do == "look" and 0 < [action.x, action.y, action.to_x, action.to_y].count(None) < 4:
        raise ActionError("look needs all of x, y, to_x and to_y, or none of them")
    if do in {"mark", "paint"}:
        if action.shape not in SHAPES:
            raise ActionError(f"shape must be one of {SHAPES}")
        if action.id is None and None in (action.x, action.y, action.to_x, action.to_y):
            raise ActionError(f"{do} needs an id, or x, y, to_x and to_y")
    if do in {"draw", "paint"}:
        try:
            strokes(action.path)
        except DrawingError as exc:
            raise ActionError(f"{do}.path: {exc}") from exc
        place = _place(action.at)
        if place and place not in SPOTS:
            raise ActionError(f"at must be one of {SPOTS}")
        return replace(action, at=place)
    return action


def parse_actions(raw: Any) -> list[Action]:
    """Like parse_action, and a click with "ids" becomes one click per id, in order. All or none."""
    if not (isinstance(raw, dict) and raw.get("do") == "click" and "ids" in raw):
        return [parse_action(raw)]
    ids = raw["ids"]
    if not isinstance(ids, list) or not ids:
        raise ActionError("click.ids must be a list of element ids")
    if len(ids) > MAX_IDS:
        raise ActionError(f"click.ids may have at most {MAX_IDS} ids")
    rest = {name: value for name, value in raw.items() if name != "ids"}
    first = [rest.pop("id")] if rest.get("id") is not None else []
    return [parse_action({**rest, "id": element}) for element in [*first, *ids]]


def _plain(raw: dict[str, Any]) -> dict[str, Any]:
    """The spelling of the prompt for two others that local models often use."""
    if "do" not in raw and len(raw) == 1:
        ((verb, body),) = raw.items()
        if verb in SPECS and isinstance(body, dict):
            raw = {**body, "do": verb}
    if raw.get("do") == "click" and raw.get("id") is None and None not in (raw.get("x"), raw.get("y")):
        raw = {**raw, "do": "click_at"}
        if raw.get("label") is None and raw.get("name") is not None:
            raw["label"] = raw["name"]
    return raw


def _place(words: str) -> str:
    return re.sub(r"[\s-]+", "_", words.strip().casefold()).replace("ize", "ise")


def _coerce(do: str, name: str, value: Any) -> Any:
    try:
        if name in _INTS:
            number = int(value)
            low, high = _LIMITS.get(name, (0, 1_000_000))
            return min(max(number, low), high)
        if name in _FLOATS:
            number = float(value)
            if not math.isfinite(number):
                raise ValueError(value)
            return number
    except (TypeError, ValueError, OverflowError) as exc:
        raise ActionError(f"{do}.{name} must be a number") from exc
    if name == "args":
        if not isinstance(value, dict):
            raise ActionError("call.args must be an object")
        return value
    if name == "steps":
        steps = tuple(" ".join(str(s).split())[:MAX_STEP] for s in value if isinstance(s, (str, int, float))) if isinstance(value, list) else ()
        if not any(steps) or len(steps) != len(value) or len(steps) > MAX_STEPS:
            raise ActionError(f"plan.steps must be a list of 1 to {MAX_STEPS} texts")
        return steps
    if isinstance(value, (dict, list)):
        raise ActionError(f"{do}.{name} must be text")
    text = str(value)
    if len(text) > MAX_TEXT:
        raise ActionError(f"{do}.{name} is too long")
    return text


class ActionStream:
    """Feed it text chunks, get back complete actions (or ActionError values) in order."""

    _OPEN, _CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self._object: list[str] = []
        self._depth = 0
        self._in_string = False
        self._escaped = False
        self._thinking = False
        self._tail = ""
        self._sent = 0  # ids of the batch being written that have already been handed out

    @property
    def drawing(self) -> bool:
        """The line being written has a path in it, the only thing that gets long."""
        return self._depth > 0 and '"path"' in "".join(self._object[:200])

    def feed(self, chunk: str) -> list[Action | ActionError]:
        out: list[Action | ActionError] = []
        for char in chunk:
            if self._depth == 0:
                self._outside(char)
                continue
            self._object.append(char)
            if self._in_string:
                if self._escaped:
                    self._escaped = False
                elif char == "\\":
                    self._escaped = True
                elif char == '"':
                    self._in_string = False
            elif char == '"':
                self._in_string = True
            elif char == "{":
                self._depth += 1
            elif char == "}":
                self._depth -= 1
                if self._depth == 0:
                    out.extend(self._finish())
            elif char in ",]" and self._depth == 1:
                out.extend(self._early())
        return out

    def _early(self) -> list[Action]:
        """Clicks of a batch whose ids are complete, before the rest of the object is written."""
        found = _EARLY.fullmatch("".join(self._object))
        if not found:
            return []
        ids = re.findall(r"\d+", found[2])[self._sent : MAX_IDS]
        self._sent += len(ids)
        return [parse_action({"do": "click", "how": found[1], "id": element}) for element in ids]

    def _outside(self, char: str) -> None:
        self._tail = (self._tail + char)[-len(self._CLOSE):]
        if self._thinking:
            if self._tail.endswith(self._CLOSE):
                self._thinking = False
        elif self._tail.endswith(self._OPEN):
            self._thinking = True
        elif char == "{":
            self._depth, self._object, self._sent = 1, ["{"], 0

    def _finish(self) -> list[Action | ActionError]:
        text, sent = "".join(self._object), self._sent
        self._object, self._tail, self._sent = [], "", 0
        try:
            raw = json.loads(text, strict=False)
        except (ValueError, RecursionError):
            return [ActionError(f"not valid JSON: {text[:120]}")]
        if sent:  # the rest of a batch that started early
            if set(raw) != {"do", "how", "ids"}:
                return [ActionError(f"the first {sent} of these ids were pressed already. Write nothing after ids")]
            if (found := _EARLY.match(text)) and raw["how"] != found[1]:  # written twice, and the last one counts in JSON
                return [ActionError(f"{sent} ids were pressed with how={found[1]} already, as it says before ids")]
            try:
                return list(parse_actions(raw)[sent:])
            except ActionError as exc:
                return [exc]
        # Some models wrap the batch: {"actions": [...]}.
        batch = raw.get("actions") if "do" not in raw else None
        out: list[Action | ActionError] = []
        for item in batch if isinstance(batch, list) else [raw]:
            try:
                out.extend(parse_actions(item))
            except ActionError as exc:
                out.append(exc)
        return out
