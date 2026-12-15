"""Calibration with a scripted model, and the pointing benchmark's scenes and scoring. No real model."""

from __future__ import annotations

import json

from groundjump.core import calibrate as cal
from groundjump.core.picture import encode
from groundjump.core.pointing import Convention
from groundjump.demo import sight
from groundjump.demo.sight_scenes import scenes
from groundjump.models.base import ModelCaps
from groundjump.models.mock import ScriptedModel

CAPS = ModelCaps(vision=True)


def _replies(unit: str, swapped: bool = False) -> list[str]:
    out = []
    for size, (fx, fy) in cal.LAYOUT:
        pic = encode(cal.picture(size, (fx, fy)), CAPS)
        across, down = (pic.width, pic.height) if unit == "pixels" else (1000, 1000)
        x, y = round(fx * across), round(fy * down)
        if swapped:
            x, y = y, x
        out.append(json.dumps({"do": "click_at", "x": x, "y": y, "label": "red circle"}))
    return out


async def test_calibration_finds_pixels() -> None:
    found = await cal.calibrate(ScriptedModel(_replies("pixels"), caps=CAPS), "Windows 11")
    assert found.convention == Convention("pixels") and len(found.samples) == len(cal.LAYOUT)


async def test_calibration_finds_swapped_axes() -> None:
    found = await cal.calibrate(ScriptedModel(_replies("norm1000", swapped=True), caps=CAPS), "Windows 11")
    assert found.convention == Convention("norm1000", swapped=True)


async def test_calibration_gives_up_on_a_blind_model() -> None:
    blind = ['{"do":"click_at","x":300,"y":300,"label":"red circle"}'] * len(cal.LAYOUT)
    assert (await cal.calibrate(ScriptedModel(blind, caps=CAPS), "Windows 11")).convention is None
    silent = ['{"do":"look"}'] * len(cal.LAYOUT)
    assert (await cal.calibrate(ScriptedModel(silent, caps=CAPS), "Windows 11")).convention is None


async def test_calibration_asks_like_the_engine() -> None:
    model = ScriptedModel(_replies("norm1000"), caps=CAPS)
    await cal.calibrate(model, "Windows 11")
    request = model.requests[0]
    assert request.picture is not None and "click_at" in request.system and "0 to 1000" in request.system
    assert "click the red circle" in request.user


def test_scenes_are_fixed_and_targets_lie_inside() -> None:
    first, again = scenes(7), scenes(7)
    assert [s.name for s in first] == [s.name for s in again]
    assert first[0].image.tobytes() == again[0].image.tobytes()
    kinds = {item.kind for scene in first for item in scene.asked}
    assert kinds == {"icon", "row", "button"}
    for scene in first:
        orders = [item.order for item in scene.asked]
        assert len(orders) == len(set(orders))
        for item in scene.items:
            r = item.rect
            assert 0 <= r.x and 0 <= r.y and r.x + r.w <= scene.image.width and r.y + r.h <= scene.image.height


def _result(point_of) -> dict:
    records = []
    for scene in scenes(7)[:3]:
        window = sight.window_rect(scene)
        for item in scene.asked:
            target = sight.shifted(item.rect)
            records.append({
                "scene": scene.name, "order": item.order, "kind": item.kind, "target": sight._box(target),
                "window": sight._box(window), "pic": [window.w, window.h], "secs": 1.0,
                "raw": point_of(target, window), "loose": None,
            })  # fmt: skip
    return {"seed": 7, "convention": ["pixels", False], "records": records}


def test_score_counts_hits_and_misses() -> None:
    hits = sight.score(_result(lambda t, w: [t.x - w.x + t.w // 2, t.y - w.y + t.h // 2]))
    assert hits["first look"]["all"]["hit"] == hits["first look"]["all"]["n"]
    none = sight.score(_result(lambda t, w: None))
    assert none["first look"]["all"]["none"] == none["first look"]["all"]["n"]


def test_snap_fixes_a_small_near_miss_but_not_an_unlisted_target() -> None:
    near = _result(lambda t, w: [t.x - w.x + t.w + 2, t.y - w.y + t.h // 2])  # 2 px right of the target
    table = sight.score(near)
    icons = table["snap"]["icon"]
    assert icons["hit"] > table["first look"]["icon"]["hit"]
    assert table["snap, target unlisted"]["icon"]["hit"] == 0


def test_loose_point_reads_the_wrong_verb() -> None:
    assert sight.loose_point('{"do":"click","x":720,"y":300,"label":"red circle"}') == [720.0, 300.0]
    assert sight.loose_point('{"do":"click","id":2}') is None
    assert sight.loose_point("no json") is None
    assert sight.loose_point('{"click_at":{"x":75,"y":971,"label":"swatch"}}') == [75.0, 971.0]
