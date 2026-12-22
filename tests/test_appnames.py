"""Short names of installed apps, which is how people say them."""

import pytest

from groundjump.core.appnames import closest, named

INSTALLED = [
    "google chrome", "chrome remote desktop", "microsoft edge", "microsoft to do", "adobe photoshop beta", "adobe photoshop 2027",
    "adobe illustrator beta", "adobe acrobat", "paint", "microsoft paint", "blender 2026", "blender 2027", "notepad",
]  # fmt: skip


@pytest.mark.parametrize(("said", "app"), [
    ("chrome", "google chrome"), ("google chrome", "google chrome"), ("edge", "microsoft edge"), ("to do", "microsoft to do"),
    ("photoshop", "adobe photoshop 2027"), ("photoshop beta", "adobe photoshop beta"), ("illustrator", "adobe illustrator beta"),
    ("paint", "paint"),  # the exact name wins
    ("blender", ""), ("google", ""), ("adobe", ""), ("chrome and go to youtube", ""), ("", ""), ("notepad plus", ""),
])  # fmt: skip
def test_a_short_name_fits_one_app(said, app):
    assert named(said, INSTALLED) == app


def test_a_short_name_wins_over_a_longer_app_that_begins_with_it():
    assert closest("chrome", INSTALLED) == "google chrome"
    assert closest("notepadd", INSTALLED) == "notepad" and closest("spotify", INSTALLED) == "" == closest("chrome", [])
