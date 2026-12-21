"""Drawing on the screen: reading paths, the order of things, and the pen."""

import ctypes
import math
import random
import sys
import time

import pytest
from helpers import Rig, say

from groundjump.core import drawing
from groundjump.core.actions import ActionError, parse_action
from groundjump.core.elements import Element, Rect
from groundjump.core.events import Events
from groundjump.core.shown import DRAWING_SECONDS, MAX_REMEMBERED, Shown
from groundjump.overlay.ink import LIFT_SECONDS, MAX_LAG, Pen, Shape, mark, middle_of, placed
from groundjump.overlay.motion import REST_SECONDS, Glide

LINE = "M100 100 L500 100"


# ------------------------------------------------------------------- paths


def close(stroke, *points):
    return all(math.dist(a, b) < 0.01 for a, b in zip(stroke, points, strict=True))


def test_lines_in_every_notation():
    square = [(10, 10), (30, 10), (30, 30), (10, 30), (10, 10)]
    for path in ("M10 10 L30 10 L30 30 L10 30 Z", "M10,10 30,10 30,30 10,30z", "m10 10h20v20h-20z", "M10 10H30V30H10Z"):
        (stroke,) = drawing.strokes(path)
        assert close(stroke, *square), path
    assert close(drawing.strokes("M1.5.5-1-1")[0], (1.5, 0.5), (-1, -1))  # numbers without a space between
    first, second = drawing.strokes("M0 0 L9 0 M0 5 l9 0")
    assert close(first, (0, 0), (9, 0)) and close(second, (0, 5), (9, 5))
    closed, after = drawing.strokes("M0 0 L9 0 L9 9 Z L-5 -5")
    assert closed[-1] == (0, 0) and close(after, (0, 0), (-5, -5))


def test_curves_and_arcs_end_where_they_should_and_are_round():
    for path in ("M0 0 C0 50 100 50 100 0", "M0 0 c0 50 100 50 100 0", "M0 0 Q50 75 100 0", "M0 0 Q25 37.5 50 37.5 T100 0"):
        (curve,) = drawing.strokes(path)
        assert math.dist(curve[-1], (100, 0)) < 1e-6 and 35 < max(y for _, y in curve) < 40, path
    top, low = drawing.strokes("M0 0 A50 50 0 0 1 100 0"), drawing.strokes("M0 0 A50 50 0 0 0 100 0")
    assert min(y for _, y in top[0]) == pytest.approx(-50, abs=0.5)
    assert max(y for _, y in low[0]) == pytest.approx(50, abs=0.5)
    (circle,) = drawing.strokes("M60 50 a10 10 0 1 0 -20 0 a10 10 0 1 0 20 0")
    assert all(math.dist(p, (50, 50)) == pytest.approx(10, abs=0.01) for p in circle)


@pytest.mark.parametrize("path", [
    "", "a tree", "L5 5", "M5 5", "M1 2 L3", "M0 0 L1 1 Z 5 5", "M0 0 L1e9 0", "M0 0 L1e999 0", "5 5 L1 1",
    "M0 0 A50 50 0 0 1 1", "M0 0" + " C9000 0 0 9000 9000 9000" * 100, "M0 0 L9 9 <script>",
])  # fmt: skip
def test_what_is_not_a_path_is_refused(path):
    with pytest.raises(drawing.DrawingError):
        drawing.strokes(path)
    with pytest.raises(ActionError):
        parse_action({"do": "draw", "path": path})


def test_the_fields_of_the_new_actions():
    assert parse_action({"do": "draw", "path": LINE, "color": "green"}).colour == "green"
    assert parse_action({"do": "mark", "id": 3}).shape == "circle"
    for bad in ({"do": "mark"}, {"do": "mark", "id": 3, "shape": "star"}, {"do": "mark", "x": 1, "y": 2},
                {"do": "draw", "path": LINE, "width": "NaN"}):  # fmt: skip
        with pytest.raises(ActionError):
            parse_action(bad)


# ------------------------------------------------------------------- engine


async def test_the_model_draws_and_is_told_the_size_and_what_it_drew():
    draw = {"do": "draw", "path": LINE, "colour": "none", "fill": "green", "width": 900}
    async with Rig([say(draw, {"do": "done"}), say({"do": "erase"}, {"do": "done"})]) as rig:
        await rig.order("draw a tree")
        (event,) = rig.of("draw")
        assert Rect(0, 0, 1000, 800).contains(Rect(*event["area"])) and event["area"][2] < 500 and event["strokes"][0][-1] == (500.0, 100.0)
        assert event["colour"] == event["fill"] == (0, 128, 0) and event["width"] == 60
        await rig.order("what about a different one")
        assert len(rig.of("erase")) == 1
        first, second = (request.user for request in rig.model.requests)
        assert "1000 wide and 700 high" in first and "1000 wide and 800 high" in first and LINE not in first and LINE in second
        assert rig.done == []  # no app was touched


async def test_a_spoken_circle_needs_no_model_when_it_is_clear_what_is_meant():
    async with Rig([say({"do": "mark", "id": 9, "shape": "circle"}, {"do": "done"})]) as rig:
        rig.platform.add(Element(0, "text", "Total due", rect=Rect(50, 60, 100, 20)))
        for order, shape in (("circle the total due", "circle"), ("underline Total due", "underline"),
                             ("draw a box around the send button", "box"), ("cross out urgent", "cross")):  # fmt: skip
            await rig.order(order)
            assert rig.of("mark")[-1]["shape"] == shape
        assert rig.of("mark")[0]["rect"] == [50, 60, 100, 20] and not rig.model.requests
        await rig.order("circle what I have to pay")
        assert len(rig.model.requests) == 1 and len(rig.of("mark")) == 5


async def test_without_an_overlay_the_model_is_not_offered_drawing():
    async with Rig([say({"do": "draw", "path": LINE}), say({"do": "done", "text": "I cannot draw here."})]) as rig:
        rig.engine.shown.visible = False
        await rig.order("draw a tree")
        assert not rig.of("draw") and '"do":"draw"' not in rig.model.requests[0].system
        assert "cannot draw" in rig.model.requests[1].user


def test_a_drawing_is_cleared_by_voice_only_while_there_is_one():
    events, now = [], [0.0]
    it = Shown(Events(events.append), lambda: now[0])
    assert not it.order("clear the drawing") and not it.order("erase that")
    for words in ("clear the drawing", "Erase that.", "remove the circles", "clear the screen", "wipe", "hide everything"):
        it.mark(Rect(1, 1, 5, 5), "circle")
        assert not it.order("clear") and not it.order("remove the tree from the list")
        assert it.order(words) and events[-1] == {"type": "erase"}, words
        assert not it.order(words)
    it.draw("M0 0" + " L9 9" * 900, "red", "", 5, None)
    assert events[-1]["area"] is None and len(it.drawn) == MAX_REMEMBERED + 3
    now[0] = DRAWING_SECONDS + 1
    assert it.drawn == "" and not it.order("clear the drawing")
    it.draw(LINE, "red", "", 5, None)
    assert it.drawn.startswith(LINE)  # the old one is forgotten
    it.card("Here you are", None)
    assert it.order("hide that") and [e["type"] for e in events[-2:]] == ["hide", "erase"]


# ---------------------------------------------------------------------- pen


def test_the_pen_comes_from_home_and_draws_one_stroke_after_the_other():
    pen = Pen()
    pen.add(Shape([[(0, 0), (300, 0)], [(0, 50), (300, 50)]], (0, 0, 0), 4), 10.0, (0, 90))
    assert pen.drawn(10.0) == (0, []) and pen.at == (0, 90)
    count, strokes = pen.drawn(10.0 + LIFT_SECONDS + 0.1)
    assert count == 0 and len(strokes) == 1 and 0 < strokes[0][-1][0] < 300 and pen.at == strokes[0][-1]
    assert len(pen.drawn(10.0 + 2 * LIFT_SECONDS + 0.3)[1]) == 2
    assert pen.drawn(11.0) == (1, []) and pen.at is None


def test_a_long_drawing_is_done_soon_and_without_animations_at_once():
    for lively, seconds in ((True, MAX_LAG + 0.01), (False, 0.0)):
        pen = Pen(lively=lively)
        for _ in range(80):
            pen.add(Shape([[(0, 0), (2000, 0)]], (0, 0, 0), 4), 5.0, (0, 0))
        assert pen.drawn(5.0 + seconds) == (80, [])


def test_marks_go_around_and_drawings_keep_their_shape():
    for shape in ("circle", "box"):
        for rect in ((100, 100, 80, 20), (-900, 50, 600, 24), (10, 10, 40, 200)):
            (line,) = mark(rect, shape, 1)
            xs, ys = zip(*line, strict=True)
            assert min(xs) < rect[0] and max(xs) > rect[0] + rect[2] and min(ys) < rect[1] and max(ys) > rect[1] + rect[3]
    assert min(y for _, y in mark((0, 0, 100, 20), "underline", 1)[0]) > 20
    assert len(mark((0, 0, 100, 20), "cross", 1)) == 2
    assert placed([[(0, 0), (500, 500)]], (-200, 100, 2000, 900)) == ([[(-200, 100), (800, 1100)]], 2)
    assert middle_of((0, 0, 1120, 2000)) == (0, pytest.approx(686.4), 1120, pytest.approx(627.2))


def test_the_pointer_goes_home_after_the_pen_has_finished():
    glide = Glide((0, 0))
    glide.rest(1.0)  # the task ended while the pen was still at work
    glide.carry(500, 500, 4.0)
    assert (glide.at(4.0 + REST_SECONDS / 2).x, glide.at(4.0 + REST_SECONDS / 2).y) == (500, 500)
    assert glide.at(9.0) is None


def test_pressing_the_same_place_twice_while_the_pointer_still_rests_there():
    glide = Glide((0, 0))
    glide.go(500, 400, "left", 0.016)
    glide.go(500, 400, "double", 0.332)
    frames = [glide.at(0.332 + step / 200) for step in range(200)]
    assert all(frame for frame in frames) and (frames[-1].x, frames[-1].y) == (500, 400)


def test_the_pointer_can_always_be_drawn_whatever_the_clicks():
    for seed in range(300):
        chance, glide, now = random.Random(seed), Glide((0, 0)), 0.0
        for _ in range(60):
            now += chance.choice((0.001, 0.016, 0.05, 0.3, 0.7))
            if chance.random() < 0.5:
                glide.go(chance.choice((10, 500, 900)), chance.choice((10, 400)), chance.choice(("left", "double", "")), now)
            glide.at(now)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
@pytest.mark.desktop
def test_ink_is_really_on_the_screen_and_lets_clicks_through(monkeypatch):
    """Over a window of this test, with a pretend cursor far from it."""
    import tkinter as tk
    from ctypes import wintypes

    import mss

    from groundjump.overlay import native
    from groundjump.overlay.__main__ import Overlay, place
    from groundjump.platform.windows.win32 import make_dpi_aware

    make_dpi_aware()
    monkeypatch.setattr(native, "cursor", lambda: native.Cursor(1100, 700, True, False))
    monkeypatch.setattr(Overlay, "_read", lambda self: None)
    before = native.front()
    overlay = Overlay()
    try:
        back = tk.Toplevel(overlay.root, bg="#dfe3ea")
        back.overrideredirect(True)
        back.attributes("-topmost", True)
        back.geometry(place(500, 400, 200, 200))
        overlay.root.update()
        native.give_back(before)

        def run(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                overlay.root.update()
                time.sleep(0.005)

        def pixel(x, y):
            with mss.MSS() as screen:
                return screen.grab({"left": x, "top": y, "width": 1, "height": 1}).pixel(0, 0)

        square = [[(200, 200), (600, 200), (600, 600), (200, 600), (200, 200)]]
        event = {"type": "draw", "strokes": square, "colour": (0, 0, 255), "fill": (255, 200, 0), "width": 12,
                 "area": [200, 200, 500, 400], "seconds": 60}  # fmt: skip
        overlay.handle(event)
        overlay.handle({"type": "mark", "rect": [600, 250, 60, 20], "shape": "underline", "seconds": 60})
        run(3.5)
        assert pixel(400, 300) == (0, 0, 255) and pixel(400, 400) == (255, 200, 0)
        assert pixel(250, 250) == (0xDF, 0xE3, 0xEA)
        ours = overlay.sheet._sprite.hwnd.value
        ctypes.windll.user32.WindowFromPoint.restype = wintypes.HWND
        assert ctypes.windll.user32.WindowFromPoint(wintypes.POINT(400, 400)) != ours
        overlay.handle({"type": "erase"})
        run(0.6)
        assert pixel(400, 300) == pixel(400, 400) == (0xDF, 0xE3, 0xEA)
    finally:
        overlay.root.destroy()
