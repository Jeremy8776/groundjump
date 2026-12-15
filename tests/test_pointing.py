"""Pointing by sight: conventions, calibration guesses, snapping and crops. No model, no desktop."""

from __future__ import annotations

import pytest

from groundjump.core import pointing
from groundjump.core.elements import Element, Rect
from groundjump.core.pointing import Convention, Sample

WINDOW = Rect(100, 50, 1920, 1080)
PIC = (1280, 720)


def test_norm1000_matches_the_old_mapping() -> None:
    assert pointing.to_desktop(500, 500, PIC, WINDOW, Convention("norm1000")) == (100 + round(0.5 * 1919), 50 + round(0.5 * 1079))
    assert pointing.to_desktop(0, 0, PIC, WINDOW, Convention()) == (100, 50)
    assert pointing.to_desktop(1000, 1000, PIC, WINDOW, Convention()) == (100 + 1919, 50 + 1079)


def test_pixels_fractions_and_swapped_axes() -> None:
    middle = (100 + round(0.5 * 1919), 50 + round(0.5 * 1079))
    assert pointing.to_desktop(640, 360, PIC, WINDOW, Convention("pixels")) == middle
    assert pointing.to_desktop(0.5, 0.5, PIC, WINDOW, Convention("norm1")) == middle
    assert pointing.to_desktop(250, 750, PIC, WINDOW, Convention("norm1000", swapped=True)) == pointing.to_desktop(
        750, 250, PIC, WINDOW, Convention("norm1000")
    )


@pytest.mark.parametrize("x, y", [(-50, 20), (5000, 20), (20, -1), (20, 99999)])
def test_wild_numbers_stay_inside_the_window(x: float, y: float) -> None:
    for convention in pointing.CANDIDATES:
        px, py = pointing.to_desktop(x, y, PIC, WINDOW, convention)
        assert WINDOW.x <= px < WINDOW.x + WINDOW.w and WINDOW.y <= py < WINDOW.y + WINDOW.h


def _answers(convention: Convention, noise: float = 0.0) -> list[Sample]:
    layout = (((1280, 720), (0.72, 0.30)), ((720, 1100), (0.25, 0.80)), ((1280, 546), (0.15, 0.62)), ((900, 900), (0.84, 0.58)))
    out = []
    for (w, h), (fx, fy) in layout:
        fx, fy = fx + noise, fy - noise
        across, down = {"norm1000": (1000, 1000), "pixels": (w, h), "norm1": (1, 1)}[convention.unit]
        x, y = fx * across, fy * down
        if convention.swapped:
            x, y = y, x
        out.append(Sample(x, y, w, h, *layout[len(out)][1]))
    return out


@pytest.mark.parametrize("convention", pointing.CANDIDATES)
def test_guess_finds_each_convention(convention: Convention) -> None:
    assert pointing.guess(_answers(convention, noise=0.01)) == convention


def test_guess_refuses_answers_that_fit_nothing() -> None:
    blind = [Sample(300, 300, w, h, fx, fy) for w, h, fx, fy in ((1280, 720, 0.72, 0.3), (720, 1100, 0.25, 0.8), (900, 900, 0.84, 0.58))]
    assert pointing.guess(blind) is None
    assert pointing.guess([]) is None


def _button(i: int, rect: Rect, clickable: bool = True) -> Element:
    return Element(i, "button", f"b{i}", rect=rect, actions=frozenset({"click"}) if clickable else frozenset())


def test_snap_takes_the_one_close_element() -> None:
    icon = _button(1, Rect(200, 100, 16, 16))
    far = _button(2, Rect(400, 100, 16, 16))
    assert pointing.snap((220, 108), [icon, far], radius=8) is icon


def test_snap_leaves_a_hit_alone_and_ignores_far_or_unclickable() -> None:
    icon = _button(1, Rect(200, 100, 16, 16))
    assert pointing.snap((205, 105), [icon], radius=8) is None
    assert pointing.snap((260, 108), [icon], radius=8) is None
    assert pointing.snap((220, 108), [_button(3, Rect(200, 100, 16, 16), clickable=False)], radius=8) is None


def test_snap_never_chooses_between_two_similar_neighbours() -> None:
    left, right = _button(1, Rect(200, 100, 16, 16)), _button(2, Rect(224, 100, 16, 16))
    assert pointing.snap((219, 108), [left, right], radius=8) is None


def test_snap_radius_follows_the_shrink_of_the_picture() -> None:
    assert pointing.snap_radius((1280, 720), Rect(0, 0, 2560, 1440)) == pytest.approx(12)
    assert pointing.snap_radius((800, 600), Rect(0, 0, 800, 600)) == pytest.approx(6)


def test_crop_stays_inside_the_window() -> None:
    crop = pointing.crop_around((105, 55), WINDOW, 256)
    assert crop == Rect(100, 50, 256, 256)
    crop = pointing.crop_around((2019, 1129), WINDOW, 256)
    assert WINDOW.contains(crop) and crop.w == 256
    assert pointing.crop_around((500, 500), Rect(0, 0, 100, 80), 256) == Rect(0, 0, 100, 80)


def test_zoom_cuts_the_right_piece_and_enlarges_it() -> None:
    from PIL import Image

    from groundjump.core.picture import zoom

    image = Image.new("RGB", (200, 100), "white")
    image.putpixel((150, 50), (255, 0, 0))  # desktop (250, 100) when the picture shows Rect(100, 50, 200, 100)
    piece = zoom(image, Rect(100, 50, 200, 100), Rect(240, 90, 20, 20), edge=200)
    assert piece.size == (200, 200)
    assert piece.getpixel((105, 105))[1] < 128  # the red dot, now in the middle and ten times larger


def _patch(shift: int = 0, colour: str = "red", shape: str = "circle"):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (32, 32), (245, 245, 245))
    draw = ImageDraw.Draw(image)
    box = (8 + shift, 8, 24 + shift, 24)
    (draw.ellipse if shape == "circle" else draw.rectangle)(box, fill=colour)
    return image


def test_unchanged_accepts_the_same_patch_and_small_noise() -> None:
    import random

    assert pointing.unchanged(_patch(), _patch())
    blink = _patch()
    for y in range(6, 26):
        blink.putpixel((2, y), (0, 0, 0))  # a text cursor, one pixel wide
    assert pointing.unchanged(_patch(), blink)
    rng, noisy = random.Random(1), _patch()
    for x in range(32):
        for y in range(32):
            r, g, b = noisy.getpixel((x, y))
            d = rng.randint(-12, 12)  # antialiasing and JPEG noise
            noisy.putpixel((x, y), (max(0, min(255, r + d)), max(0, min(255, g + d)), max(0, min(255, b + d))))
    assert pointing.unchanged(_patch(), noisy)


def test_unchanged_refuses_a_moved_or_different_target() -> None:
    assert not pointing.unchanged(_patch(), _patch(shift=4))
    assert not pointing.unchanged(_patch(), _patch(colour="blue"))
    assert not pointing.unchanged(_patch(colour=(200, 60, 60)), _patch(colour=(60, 110, 110)))  # same brightness
    assert not pointing.unchanged(_patch(), _patch(shape="square"))
    assert not pointing.unchanged(_patch(), _patch().resize((30, 30)))
