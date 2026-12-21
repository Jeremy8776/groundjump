"""How the drawn pointer moves. Pure: it is given the time and says where the pointer is.

Actions never wait for the pointer, so it may have several places to visit when it is asked for the
next picture. It then goes faster, so that it is about MAX_LAG behind the real work at most.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

MAX_LAG = 0.6
RING_SECONDS = 0.38
HOLD_SECONDS = 0.07  # stays this long after a click, so that the eye can connect the two
REST_SECONDS, RETURN_SECONDS = 0.8, 0.42


@dataclass
class _Leg:
    x: float
    y: float
    act: str  # "", "left", "right" or "double"
    asked: float
    seconds: float | None = None  # how long it takes, fixed when it sets off


@dataclass(frozen=True)
class Frame:
    x: int
    y: int
    ring: float | None = None  # 0 to 1 while a click is shown
    alpha: float = 1.0


class Glide:
    def __init__(self, home: tuple[float, float]) -> None:
        self.home = home  # the bubble: it comes out of it and goes back in. May change at any time
        self._at = self._drawn = home
        self._legs: deque[_Leg] = deque()
        self._shown = False
        self._started = 0.0  # when the current leg began
        self._rings: list[float] = []  # when each click was shown
        self._idle_from: float | None = None  # the task has ended

    def go(self, x: float, y: float, act: str, now: float) -> None:
        """Visit a place, and show a click there when `act` says so."""
        if not self._shown:
            self._shown, self._at, self._rings = True, self.home, []
        elif self._idle_from is not None and not self._legs:
            self._at = self._drawn  # it may have been on its way home
        self._idle_from = None
        last = self._legs[-1] if self._legs else None
        if last and (last.x, last.y) == (x, y) and not last.act:
            last.act = act  # it was already on its way there
            return
        if not last:
            if self._at == (x, y) and not act:
                return
            self._started = max(now, self._started)
        self._legs.append(_Leg(x, y, act, now))

    def carry(self, x: float, y: float, now: float) -> None:
        """Something else moves it: it is the pen of a drawing. It stays there afterwards, or goes home
        from there when the task has ended meanwhile."""
        self._shown, self._at, self._started = True, (x, y), now
        self._legs.clear()
        if self._idle_from is not None:
            self._idle_from = now

    def rest(self, now: float) -> None:
        """The task has ended: finish the journey, then go home."""
        self._idle_from = now

    def at(self, now: float) -> Frame | None:
        """Where it is now, or None when there is nothing to draw."""
        if not self._shown:
            return None
        x, y = self._travel(now)
        self._rings = [start for start in self._rings if now - start < RING_SECONDS]
        ring = next(((now - start) / RING_SECONDS for start in reversed(self._rings) if start <= now), None)
        alpha = 1.0
        if self._idle_from is not None and not self._legs:
            part = (now - max(self._idle_from, self._started) - REST_SECONDS) / RETURN_SECONDS
            if part >= 1:
                self._shown = False
                return None
            if part > 0:
                far = part * part * (3 - 2 * part)
                x, y = x + (self.home[0] - x) * far, y + (self.home[1] - y) * far
                alpha = min((1 - part) / 0.3, 1.0)
        self._drawn = x, y
        return Frame(round(x), round(y), ring, alpha)

    def _travel(self, now: float) -> tuple[float, float]:
        while self._legs:
            leg = self._legs[0]
            far = math.dist(self._at, (leg.x, leg.y))
            share = max(self._legs[-1].asked + MAX_LAG - self._started, 0.0) / len(self._legs)
            if leg.seconds is None:
                leg.seconds = min(0.16 + far / 6000, 0.38, share * 0.8) if far >= 1 else 0.0
            seconds = leg.seconds
            if now < self._started:  # still resting on the click before
                return self._at
            if now < self._started + seconds:  # so `seconds` is not 0, as it is for a leg to the same place
                return self._along(leg, far, (now - self._started) / seconds)
            self._at = (leg.x, leg.y)
            self._started += seconds
            if leg.act:
                self._rings.append(self._started)
                if leg.act == "double":
                    self._rings.append(self._started + 0.16)
                self._started += min(HOLD_SECONDS, share * 0.2)
            self._legs.popleft()
        return self._at

    def _along(self, leg: _Leg, far: float, part: float) -> tuple[float, float]:
        """Slow at both ends, and slightly curved, the way a hand moves."""
        eased = part * part * (3 - 2 * part)
        bend = math.sin(math.pi * eased) * min(far * 0.06, 40) / far
        dx, dy = leg.x - self._at[0], leg.y - self._at[1]
        return self._at[0] + dx * eased + dy * bend, self._at[1] + dy * eased - dx * bend
