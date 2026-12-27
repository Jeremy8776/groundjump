"""What the bubble says and how it behaves. Pure: it is given the time and describes the next picture.

Its moods are shown by movement first and colour second: it breathes while it waits, sits up to
listen, looks up while it thinks, watches the pointer while that works, hops when it needs an answer
or is done, shakes its head at a problem and dozes off when there is nothing to do.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from .follow import Point, Spring

STATES = {
    "idle": ("#5aa9a0", "Ready"), "listening": ("#5eead4", "Listening"), "thinking": ("#fbbf24", "Thinking"),
    "acting": ("#2dd4bf", "Working"), "confirm": ("#fb923c", "Waiting for your yes"), "asking": ("#fb923c", "Question"),
    "stopped": ("#9aa0aa", "Stopped"), "error": ("#f87171", "Problem"), "muted": ("#7c8593", "Microphone off"),
    "telling": ("#2dd4bf", "Answer"), "waiting": ("#5aa9a0", "Waiting"),
}  # fmt: skip
BUSY = {"thinking", "acting"}
HAPPY_SECONDS, SULK_SECONDS, SLEEPY_AFTER = 1.8, 2.5, 25.0
_SIZE = {"idle": 0.88, "muted": 0.8, "listening": 1.12, "stopped": 0.82}
_WOBBLE = {"thinking": (0.055, 6.0), "listening": (0.03, 7.0), "acting": (0.025, 5.0)}  # how much, how fast


@dataclass(frozen=True)
class Speech:
    """Words to show. `step` is the size of an answer card, or None for a small caption."""

    title: str
    detail: str = ""
    step: int | None = None
    calm: bool = False  # it has to be read, so it should stand still
    size: int = 2  # how large the user wants captions, 0 to 6
    yours: bool = False  # the user's own words, shown so that they can see what was heard


def words(
    state: str, text: str, message: str, listening: str = "", name: str = "", keys: dict[str, str] | None = None, *, yours: bool = False
) -> tuple[str, str, str]:
    """The mood, the title and the second line for what is going on now. `yours`: `message` is what the user said."""
    keys = keys or {}
    title, detail = STATES.get(state, STATES["idle"])[1], message or text
    if state == "confirm":
        return state, text, _yes_or_no(listening, name, keys)
    if state == "asking" and not yours:
        return state, title, text  # it waits for an answer, so an older message must not cover the question
    if state == "idle" and listening in {"open", "muted"}:
        on, key = listening == "open", keys.get("talk", "").upper()
        hints = [f'Say "{name}" and then your order'] if on else []
        hints += [f"{key}: microphone {'off' if on else 'on'}"] if key else []
        return "idle" if on else "muted", STATES["listening" if on else "muted"][1], detail or "   ".join(hints)
    if state == "idle" and not detail and keys.get("talk"):
        detail = f"hold {keys['talk'].upper()} to talk"
    return state, title, detail


def _yes_or_no(listening: str, name: str, keys: dict[str, str]) -> str:
    """How to answer. Only ways that work now: a key is empty when another app has it, and without voice or with
    the microphone off nobody hears a yes."""
    yes, no, box = keys.get("approve", ""), keys.get("deny", ""), keys.get("command_bar", "")
    talk = keys.get("talk", "").upper()
    if listening == "open" or (listening == "push" and talk):
        spoken = f'Say "{name}, yes"' if listening == "open" else f"Hold {talk} and say yes"
        return f"{spoken}{f', or {yes}' if yes else ''}.{f'  No: {no}' if no else ''}"
    parts = [f"{word}: {key}." for word, key in (("Yes", yes), ("No", no)) if key]
    place = f"after {box}" if box else "in the terminal"
    return "  ".join([*parts, f"{'Or type' if parts else 'Type'} yes or no {place}."])


def speech(
    mood: str, title: str, detail: str, *, message: bool, hint: bool, card: tuple[str, int] | None,
    new: bool = False, read: bool = False, yours: bool = False,
) -> Speech | None:  # fmt: skip
    """What the bubble itself shows. The droplet already tells the mood, so one line is enough for
    most things, and nothing at all when there is nothing new. `hint`: the keys are still worth showing.
    `new`: the card came while the question was open, so the question goes under it.
    `read`: there was time to read what it is doing. `yours`: `detail` is what the user said."""
    if mood == "confirm" and card and new:
        return Speech(card[0], f"{title}\n{detail}", step=card[1], calm=True)
    if mood == "confirm":
        return Speech(title, detail, calm=True)
    if yours and message and detail:  # they are speaking now, so this goes before an older answer
        return _quoted(detail)
    if mood == "asking" and card and new:
        return Speech(card[0], detail or title, step=card[1], calm=True)
    if mood == "asking":
        return Speech(detail or title, calm=True)
    if card:
        return Speech(card[0], step=card[1], calm=True)
    if mood in {"idle", "muted"} and not message:
        return Speech(title, detail, calm=True) if hint and detail else None
    if mood == "waiting" and read and not message:
        return None  # it may wait for half an hour, while the user works beside it
    if mood in {"stopped", "error"} and not detail:
        return None
    if yours and detail:
        return _quoted(detail)
    return Speech(detail or title, calm=message and mood not in BUSY)


def _quoted(text: str) -> Speech:
    return Speech(f"\u201c{text}\u201d", yours=True)


@dataclass(frozen=True)
class Look:
    """One picture of the droplet. Rounded, so that a droplet at rest is not drawn again and again."""

    size: float = 1.0
    stretch: float = 0.0  # along `angle`, 0 to 1
    angle: float = 0.0
    tip: float = 0.0  # angle of the small point towards the cursor
    wobble: float = 0.0
    phase: float = 0.0
    colour: tuple[int, int, int] = (45, 212, 191)
    eyes: float = 1.0  # how far they are open
    look: Point = (0.0, 0.0)
    smile: bool = False
    shift: Point = (0.0, 0.0)  # a hop or a shake, in droplet radii


class Character:
    def __init__(self, lively: bool = True, rng: random.Random | None = None) -> None:
        self.lively = lively  # False when the user has turned animations off in Windows
        self.state = "idle"
        self._since = self._happy_until = 0.0
        self._rng = rng or random.Random()
        self._blink = 2.0
        self._size, self._hop = Spring(0.0, 16, 0.42), Spring(0.0, 17, 0.33)
        self._stretch, self._lean = Spring(0.0, 20, 0.6), 0.0
        self._look = Spring(0.0, 18, 0.8), Spring(0.0, 18, 0.8)
        self._phase = 0.0
        self._colour = [float(part) for part in rgb(STATES["idle"][0])]

    def feel(self, state: str, now: float) -> None:
        if state == self.state:
            return
        before, self.state, self._since = self.state, state, now
        self._happy_until = 0.0
        if state in {"idle", "muted", "telling"} and before in {*BUSY, "confirm", "asking"}:
            self._happy_until = now + HAPPY_SECONDS
            self._kick(-11)
        elif state in {"confirm", "asking"}:
            self._kick(-15)
        elif state == "listening":
            self._size.speed += 5

    def gulp(self) -> None:
        """The pointer has come home."""
        self._size.speed += 4

    def poke(self, now: float) -> None:
        """Something to say: wake up."""
        self._since = max(self._since, now)

    def asleep(self, now: float) -> bool:
        return self.state in {"idle", "muted"} and now - self._since > SLEEPY_AFTER

    def step(self, now: float, seconds: float, speed: Point, tip: Point, watch: Point) -> Look:
        """`tip` points from the droplet to the cursor, `watch` to what it should look at."""
        seconds = min(max(seconds, 0.001), 0.1)
        asleep, age = self.asleep(now), now - self._since
        sulking = self.state == "stopped" and age < SULK_SECONDS
        size = 0.62 if asleep else _SIZE.get(self.state, 1.0)
        amount, pace = _WOBBLE.get(self.state, (0.0, 0.0)) if self.lively else (0.0, 0.0)
        if self.lively:
            size += 0.025 * math.sin(now * (1.3 if asleep else 2.2))
            self._phase = (self._phase + pace * seconds) % (2 * math.pi * 10)
        self._size.step(size, seconds)

        fast = math.hypot(*speed)
        if fast > 30:
            self._lean = math.atan2(speed[1], speed[0])
        self._stretch.step(min(fast / 1900, 1.0) if self.lively else 0.0, seconds)
        hop = self._hop.step(0.0, seconds)
        shake = 0.0
        if self.lively and self.state == "error" and age < 0.6:
            shake = math.sin(age * 34) * 0.28 * (1 - age / 0.6)

        goal = rgb(STATES.get(self.state, STATES["idle"])[0])
        self._colour = [c + (g - c) * min(seconds * 9, 1) for c, g in zip(self._colour, goal, strict=True)]
        # a question or an answer is for the user, so it looks at them
        look = self._gaze(now, watch if self.state in BUSY else tip, sulking, seconds)
        happy = now < self._happy_until
        angle, point = math.atan2(tip[1], tip[0]), max(self._stretch.value, 0.0)
        return Look(
            size=round(max(self._size.value, 0.05), 2),
            stretch=round(min(point, 1.2) * 25) / 25,
            angle=round(self._lean, 1) if point > 0.02 else 0.0,
            tip=round(angle, 1),
            wobble=amount,
            phase=round(self._phase, 1) if amount else 0.0,
            colour=tuple(round(part / 4) * 4 for part in self._colour),  # type: ignore[arg-type]
            eyes=self._eyes(now, asleep, sulking),
            look=look,
            smile=happy,
            shift=(round(shake, 2), round(hop, 2)),
        )

    def _kick(self, speed: float) -> None:
        if self.lively:
            self._hop.speed += speed

    def _gaze(self, now: float, watch: Point, sulking: bool, seconds: float) -> Point:
        if self.state == "thinking":
            goal = (0.8 * math.sin(now * 2.1), -0.75)
        elif sulking:
            goal = (0.0, 0.8)
        else:
            off = math.hypot(*watch)
            goal = (watch[0] / off, watch[1] / off) if off > 1 else (0.0, 0.0)
        x, y = (spring.step(part, seconds) for spring, part in zip(self._look, goal, strict=True))
        return round(x, 1), round(y, 1)

    def _eyes(self, now: float, asleep: bool, sulking: bool) -> float:
        if asleep:
            return 0.0
        if now > self._blink + 0.13:
            self._blink = now + self._rng.uniform(2.2, 6.0)
        if self.lively and now > self._blink:
            return 0.1
        if sulking:
            return 0.5
        return {"confirm": 1.25, "asking": 1.25, "listening": 1.2, "error": 0.7, "muted": 0.6}.get(self.state, 1.0)


def rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)
