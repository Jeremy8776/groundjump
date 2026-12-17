"""Where the bubble is. Pure: it is given the time, the cursor and the screen, and says where to draw.

The bubble hangs on a spring beside the user's cursor. It has two ways of being there:
- trailing: it goes along with every move of the mouse, a little late;
- calm, when there is something to read: it stands still while the mouse moves about near it, steps
  aside when the cursor wants the place it is in, and comes along once the cursor rests far away.

It is never drawn under the tip of the cursor, however fast that moves.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from .layout import Box, inside, overlap

Point = tuple[float, float]
Side = tuple[int, int]  # (1, 1) is right of and below the cursor, (-1, -1) left of and above it
RADIUS = 17.0  # of the droplet. All sizes here are for a screen at 100%
OFFSET = (38.0, 34.0)  # from the cursor to the middle of the droplet
REACH = 27.0  # from there to the words
LEVEL = 19.0  # the first line of words is level with the droplet
KEEP_OUT = 33.0  # the droplet's middle never comes closer to the cursor than this
NEAR = 24.0  # this far round the tip of the cursor is kept free where there is room
AWAY = 600.0  # the cost of a place that is not beside the cursor: as much as that of the last side
FAR, SLOW, DWELL = 320.0, 160.0, 0.1
JUMP = 250.0  # further than a hand moves the mouse in one frame
_SIDES: tuple[Side, ...] = ((1, 1), (-1, 1), (1, -1), (-1, -1))


@dataclass
class Spring:
    value: float
    pull: float = 13.0  # higher is quicker
    damping: float = 0.72  # below 1 it swings past a little
    speed: float = 0.0

    def step(self, goal: float, seconds: float) -> float:
        steps = max(math.ceil(seconds / 0.004), 1)  # small steps, so the frame rate does not matter
        part = seconds / steps
        for _ in range(steps):
            force = self.pull * self.pull * (goal - self.value) - 2 * self.damping * self.pull * self.speed
            self.speed += force * part
            self.value += self.speed * part
        return self.value


def speech_box(middle: Point, side: Side, size: Point, scale: float) -> Box:
    """The words start beside the droplet, on the side away from the cursor."""
    wide, high = size
    level = min(high / 2, LEVEL * scale)
    x = middle[0] + REACH * scale if side[0] > 0 else middle[0] - REACH * scale - wide
    y = middle[1] - level if side[1] > 0 else middle[1] + level - high
    return x, y, wide, high


def whole(middle: Point, side: Side, size: Point, scale: float) -> Box:
    """The droplet together with its words."""
    r = (RADIUS + 5) * scale
    x, y, right, low = middle[0] - r, middle[1] - r, middle[0] + r, middle[1] + r
    if size[0] and size[1]:
        box = speech_box(middle, side, size, scale)
        x, y, right, low = min(x, box[0]), min(y, box[1]), max(right, box[0] + box[2]), max(low, box[1] + box[3])
    return x, y, right - x, low - y


def settle(
    cursor: Point, size: Point, screen: Box, scale: float, now: Side = (1, 1), avoid: Iterable[Box] = ()
) -> tuple[Point, Side]:
    """The best place beside the cursor: on the screen, off the cursor, and not on top of `avoid`.
    It stays on the side it is on (`now`) unless another one is better.

    Costs are counted as on a screen at 100%, so the choice is the same at any scaling. A place
    that fits beside the cursor costs nothing for being near it."""
    others, best = list(avoid), None
    near = NEAR * scale
    tip = (cursor[0] - near, cursor[1] - near, 2 * near, 2 * near)
    for n, side in enumerate(_SIDES):
        wish = (cursor[0] + side[0] * OFFSET[0] * scale, cursor[1] + side[1] * OFFSET[1] * scale)
        box = whole(wish, side, size, scale)
        slid = inside(box, screen)
        places = [(slid, 0.0)]
        if slid != box:  # no room here: slide along, clear of the cursor, or else take a corner of the screen
            x = cursor[0] + near if side[0] > 0 else cursor[0] - near - box[2]
            y = cursor[1] + near if side[1] > 0 else cursor[1] - near - box[3]
            right, low = screen[0] + screen[2] - box[2], screen[1] + screen[3] - box[3]
            spots = [(slid[0], y), (x, slid[1])]
            spots += [(a, b) for a in (screen[0], right) for b in (screen[1], low)]
            places += [(inside((*spot, *box[2:]), screen), AWAY) for spot in spots]
        for place, cost in places:
            covers = max(overlap(place, tip) - overlap(box, tip), 0)  # more than it does when it fits
            cost += (9 * covers + 3 * sum(overlap(place, other) for other in others)) / scale**2
            cost += math.dist(place[:2], box[:2]) / scale * 4 + (0 if side == now else 300 + 100 * n)
            if best is None or cost < best[0]:
                best = cost, (wish[0] + place[0] - box[0], wish[1] + place[1] - box[1]), side
    assert best
    return best[1], best[2]


@dataclass(frozen=True)
class Spot:
    middle: Point
    side: Side
    speed: Point
    covered: bool  # the cursor is on the words


class Follow:
    def __init__(self, cursor: Point, scale: float) -> None:
        self.scale, self.side = scale, (1, 1)
        start = (cursor[0] + OFFSET[0] * scale, cursor[1] + OFFSET[1] * scale)
        self._x, self._y = Spring(start[0]), Spring(start[1])
        self._goal = start
        self._cursor, self._hand = cursor, 0.0  # where the mouse is, and how fast it moves
        self._jumped: float | None = None
        self._parked: tuple[Point, Side, Point] | None = None  # middle, side and size of the words
        self._over_since: float | None = None

    @property
    def parked(self) -> bool:
        return self._parked is not None

    def step(
        self, now: float, seconds: float, cursor: Point, screen_at: Callable[[Point], Box], size: Point = (0, 0),
        *, calm: bool = False, avoid: Iterable[Box] = (), patience: float = 0.12,
    ) -> Spot:  # fmt: skip
        """`size` is that of the words, which may still be growing to it. `patience` is how long a
        jump of the cursor is left alone, because Groundjump borrows the mouse now and then."""
        seconds = min(max(seconds, 0.001), 0.1)
        cursor = self._believed(now, seconds, cursor, patience)
        screen = screen_at(cursor)
        if calm and size[0]:
            self._stay(now, cursor, screen, size, list(avoid))
        else:
            self._parked = None
            self._goal, self.side = settle(cursor, size, screen, self.scale, self.side, avoid)
        x, y = self._x.step(self._goal[0], seconds), self._y.step(self._goal[1], seconds)
        x, y = self._keep_out(x, y, cursor)
        self._x.value, self._y.value = x, y
        box = speech_box((x, y), self.side, size, self.scale)
        covered = size[0] > 0 and _distance(cursor, box) < 8 * self.scale
        return Spot((x, y), self.side, (self._x.speed, self._y.speed), covered)

    def _believed(self, now: float, seconds: float, cursor: Point, patience: float) -> Point:
        moved = math.dist(cursor, self._cursor)
        if moved > JUMP * self.scale:
            self._jumped = self._jumped if self._jumped is not None else now
            if now - self._jumped < patience:
                return self._cursor
            moved = 0.0
        self._jumped = None
        self._hand += (moved / seconds - self._hand) * min(seconds * 18, 1)
        self._cursor = cursor
        return cursor

    def _stay(self, now: float, cursor: Point, screen: Box, size: Point, avoid: list[Box]) -> None:
        if self._parked:
            middle, side, before = self._parked
            box = whole(middle, side, size, self.scale)
            off = _distance(cursor, box)
            self._over_since = None if off > 8 * self.scale else self._over_since or now
            outside = math.dist(inside(box, screen)[:2], box[:2]) > 1
            fits = size == before or (not outside and off > 0)
            wanted = self._over_since is not None and now - self._over_since > DWELL
            left = (off > FAR * self.scale or outside) and self._hand < SLOW * self.scale
            if fits and not wanted and not left:
                self._parked = middle, side, size
                return
        middle, side = settle(cursor, size, screen, self.scale, self.side, avoid)
        self._goal, self.side, self._over_since = middle, side, None
        self._parked = middle, side, size

    def _keep_out(self, x: float, y: float, cursor: Point) -> Point:
        """Slide round the cursor, as water does round a stone."""
        dx, dy, least = x - cursor[0], y - cursor[1], KEEP_OUT * self.scale
        off = math.hypot(dx, dy)
        if off >= least:
            return x, y
        if off < 1:
            dx, dy, off = self.side[0] * 0.7, self.side[1] * 0.7, 1.0
        return cursor[0] + dx / off * least, cursor[1] + dy / off * least


def _distance(point: Point, box: Box) -> float:
    dx = max(box[0] - point[0], point[0] - box[0] - box[2], 0)
    dy = max(box[1] - point[1], point[1] - box[1] - box[3], 0)
    return math.hypot(dx, dy)
