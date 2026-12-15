"""Pointing benchmark: how often a model's click by sight lands on the right thing.

Needs no desktop and runs on any system: the windows are drawn by demo/sight_scenes.py from a
fixed seed. Each picture goes through core/picture.encode and the real system prompt, exactly
as the engine sends it, and the reply is parsed by ActionStream. The model's convention for
coordinates comes from core/calibrate, which runs first.

    uv run python -m groundjump.demo.sight --model ollama:gemma4:26b --second --out run.json
    uv run python -m groundjump.demo.sight --score run.json

Scores, per kind of target: hit (inside the target), wrong (inside another clickable thing),
miss (on nothing), none (no click_at in the reply), the median distance of the misses from the
target in desktop pixels, and the median time to the click_at line. Refinements are scored
from the same answers: "snap" with every element in the accessibility list (as when the icons
are there but have no names), "snap, target unlisted" (the risk case: the target is missing
from the list and a neighbour is not), and a second look at an enlarged crop.

Measured 15/12/2026, RTX 3090, 52 targets, --hint --second, picture edge 960 / 900 tokens:
qwen3.6 first look 58% (icons 52%), second look 73% (icons 90%), 1.25 s median in all.
gemma4:26b first look 10% (icons 5%), second look 48% (icons 81%), 1.0 s. gemma4 (small)
cannot point: calibration refuses it. Without --hint all three click made-up ids instead.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from PIL import Image

from ..core import pointing
from ..core.calibrate import ask_point, calibrate
from ..core.elements import Element, Rect
from ..core.picture import encode, zoom
from ..core.prompt import system_prompt
from ..models.base import ModelCaps
from ..models.registry import create_model
from .sight_scenes import Scene, scenes

AT = (100, 60)  # where the window sits on the pretend desktop, so offsets are tested too
OS_NAME = "Windows 11"
HINT = "Nothing in this window is in the list, so point at things in the picture with click_at."
SECOND_NOTE = (
    "This picture is only a small part of the window, enlarged, around the place you chose. "
    "Click the same thing again, in this picture."
)


def window_rect(scene: Scene) -> Rect:
    return Rect(AT[0], AT[1], scene.image.width, scene.image.height)


def shifted(rect: Rect) -> Rect:
    return Rect(rect.x + AT[0], rect.y + AT[1], rect.w, rect.h)


def crop_side(window: Rect) -> int:
    """A fifth of the window's long side, at least 256 desktop pixels."""
    return max(256, max(window.w, window.h) // 5)


def enlarged(scene: Scene, crop: Rect, caps: ModelCaps) -> Image.Image:
    return zoom(scene.image, window_rect(scene), crop, min(caps.max_image_edge, 768))


async def run(args: argparse.Namespace) -> dict[str, Any]:
    model = create_model(args.model)
    await model.prepare()
    caps = replace(model.caps, coordinates=args.told, max_image_edge=args.edge, max_image_tokens=args.tokens)
    model.caps = caps
    system = system_prompt(caps, [], OS_NAME)
    await ask_point(model, system, "click the red circle", encode(Image.new("RGB", (640, 400), "white"), caps))  # load
    found = await calibrate(model, OS_NAME, args.told)
    convention = found.convention or pointing.Convention(args.told)
    print(f"{model.name}: calibration says {found.convention} (median miss {found.error:.3f} of the diagonal) in {found.seconds:.1f} s")
    records, hint = [], [HINT] if args.hint else []
    for scene in scenes(args.seed):
        window = window_rect(scene)
        start = time.perf_counter()
        pic = encode(scene.image, caps, quality=args.quality)
        encode_ms = (time.perf_counter() - start) * 1000
        for item in scene.asked:
            action, secs, reply = await ask_point(model, system, item.order, pic, hint)
            record: dict[str, Any] = {
                "scene": scene.name, "order": item.order, "kind": item.kind, "target": _box(shifted(item.rect)),
                "window": _box(window), "pic": [pic.width, pic.height], "encode_ms": round(encode_ms, 1),
                "raw": [action.x, action.y] if action else None, "secs": round(secs, 3), "reply": reply[:160],
                "loose": loose_point(reply),
            }  # fmt: skip
            seen = record["raw"] or record["loose"]
            if seen and args.second:
                first = pointing.to_desktop(*seen, (pic.width, pic.height), window, convention)
                crop = pointing.crop_around(first, window, crop_side(window))
                zoom = encode(enlarged(scene, crop, caps), caps, quality=args.quality)
                again, secs2, reply2 = await ask_point(model, system, item.order, zoom, [*hint, SECOND_NOTE])
                record["second"] = {
                    "crop": _box(crop), "pic": [zoom.width, zoom.height], "secs": round(secs2, 3),
                    "raw": [again.x, again.y] if again else (loose_point(reply2) if record["raw"] is None else None),
                }  # fmt: skip
            records.append(record)
            print(f"  {_verdict(record, convention, scene_items(scene)):<6} {secs:5.2f} s  {item.kind:<6} {item.order}")
    await model.close()
    return {
        "model": model.name, "told": args.told, "edge": args.edge, "tokens": args.tokens, "quality": args.quality,
        "seed": args.seed, "hint": args.hint, "convention": [convention.unit, convention.swapped], "calibrated": found.convention is not None,
        "calibration_seconds": round(found.seconds, 2), "calibration_error": found.error,
        "records": records,
    }  # fmt: skip


def loose_point(reply: str) -> list[float] | None:
    """A point written the wrong way, such as {"do":"click","x":..,"y":..}. The engine rejects
    these. Counted apart, to show what a more lenient parser would gain."""
    for line in reply.splitlines():
        try:
            data = json.loads(line.strip())
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("click_at"), dict):
            data = {"do": "click_at", **data["click_at"]}  # {"click_at":{"x":..,"y":..}}
        if isinstance(data, dict) and data.get("do") in {"click", "click_at"}:
            x, y = data.get("x"), data.get("y")
            if isinstance(x, (int, float)) and isinstance(y, (int, float)):
                return [float(x), float(y)]
    return None


def scene_items(scene: Scene) -> list[Rect]:
    return [shifted(item.rect) for item in scene.items]


def _box(rect: Rect) -> list[int]:
    return [rect.x, rect.y, rect.w, rect.h]


def _rect(box: list[int]) -> Rect:
    return Rect(*box)


def _verdict(record: dict[str, Any], convention: pointing.Convention, items: list[Rect], second: bool = False) -> str:
    point = _point(record, convention, second)
    if point is None:
        return "none"
    return _classify(point, _rect(record["target"]), items)


def _point(
    record: dict[str, Any], convention: pointing.Convention, second: bool = False, loose: bool = False
) -> tuple[int, int] | None:
    raw = record["raw"] or (record.get("loose") if loose else None)
    if raw is None:
        return None
    if second and record.get("second") and record["second"]["raw"] is not None:
        look = record["second"]
        return pointing.to_desktop(*look["raw"], tuple(look["pic"]), _rect(look["crop"]), convention)
    return pointing.to_desktop(*raw, tuple(record["pic"]), _rect(record["window"]), convention)


def _classify(point: tuple[int, int], target: Rect, items: list[Rect]) -> str:
    if pointing.distance(point, target) == 0:
        return "hit"
    if any(pointing.distance(point, rect) == 0 for rect in items if rect != target):
        return "wrong"
    return "miss"


def _snapped(record: dict[str, Any], point: tuple[int, int], items: list[Rect], listed: bool) -> tuple[int, int]:
    target = _rect(record["target"])
    elements = [
        Element(i, "button", f"item {i}", rect=rect, actions=frozenset({"click"}))
        for i, rect in enumerate(items)
        if listed or rect != target
    ]
    radius = pointing.snap_radius(tuple(record["pic"]), _rect(record["window"]))
    found = pointing.snap(point, elements, radius)
    return found.rect.center if found and found.rect else point


def score(
    result: dict[str, Any], convention: pointing.Convention | None = None, loose: bool = False
) -> dict[str, dict[str, dict[str, Any]]]:
    """Ways of pointing -> kind of target -> counts, median miss in pixels, median seconds."""
    convention = convention or pointing.Convention(result["convention"][0], result["convention"][1])
    by_scene = {scene.name: scene_items(scene) for scene in scenes(result["seed"])}
    ways = {"first look": (False, None), "snap": (False, True), "snap, target unlisted": (False, False)}
    if any("second" in r for r in result["records"]):
        ways |= {"second look": (True, None), "second look + snap": (True, True)}
    table: dict[str, dict[str, dict[str, Any]]] = {}
    for way, (second, listed) in ways.items():
        for record in result["records"]:
            items = by_scene[record["scene"]]
            point = _point(record, convention, second, loose)
            if point is not None and listed is not None:
                point = _snapped(record, point, items, listed)
            target = _rect(record["target"])
            verdict = "none" if point is None else _classify(point, target, items)
            secs = record["secs"] + (record.get("second", {}).get("secs", 0) if second else 0)
            for kind in (record["kind"], "all"):
                row = table.setdefault(way, {}).setdefault(kind, {"n": 0, "hit": 0, "wrong": 0, "miss": 0, "none": 0, "gaps": [], "secs": []})
                row["n"] += 1
                row[verdict] += 1
                row["secs"].append(secs)
                if verdict in {"wrong", "miss"} and point is not None:
                    row["gaps"].append(pointing.distance(point, target))
    for kinds in table.values():
        for row in kinds.values():
            row["near_px"] = round(statistics.median(row.pop("gaps")), 1) if row["gaps"] else None
            row["secs"] = round(statistics.median(row.pop("secs")), 2)
    return table


def show(result: dict[str, Any]) -> None:
    print(f"\n{result['model']}  told {result['told']}  hint {result.get('hint', False)}  picture edge {result['edge']}, {result['tokens']} tokens, quality {result['quality']}")
    print(f"convention {result['convention']} (calibrated: {result['calibrated']}, {result['calibration_seconds']} s)")
    for unit in pointing.CANDIDATES:
        hits, lenient = score(result, unit)["first look"]["all"], score(result, unit, True)["first look"]["all"]
        print(f"  first look as {str(unit):<17} hit {hits['hit']:>3}/{hits['n']}   lenient parse {lenient['hit']:>3}")
    loose = any(r["raw"] is None and r.get("loose") for r in result["records"])
    if loose:
        print("  (lenient parse below: points written with the wrong verb are counted too)")
    for way, kinds in score(result, loose=loose).items():
        print(f"  {way}")
        for kind in ("icon", "row", "button", "all"):
            if row := kinds.get(kind):
                pct = 100 * row["hit"] / row["n"]
                print(f"    {kind:<7} hit {row['hit']:>3}/{row['n']:<3} {pct:5.1f}%  wrong {row['wrong']:>2}  miss {row['miss']:>2}"
                      f"  none {row['none']:>2}  near miss {row['near_px']} px  {row['secs']} s")  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--model", default="")
    parser.add_argument("--told", default="norm1000", choices=("norm1000", "pixels"))
    parser.add_argument("--second", action="store_true", help="also take a second look at an enlarged crop")
    parser.add_argument("--edge", type=int, default=ModelCaps.max_image_edge)
    parser.add_argument("--tokens", type=int, default=ModelCaps.max_image_tokens)
    parser.add_argument("--quality", type=int, default=80)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--hint", action="store_true", help="tell the model that nothing is in the list")
    parser.add_argument("--out", default="")
    parser.add_argument("--score", default="", help="score a saved run instead of running one")
    args = parser.parse_args()
    if args.score:
        show(json.loads(Path(args.score).read_text(encoding="utf-8")))
        return
    if not args.model:
        parser.error("--model is needed, for example ollama:gemma4:26b")
    random.seed(args.seed)
    result = asyncio.run(run(args))
    if args.out:
        Path(args.out).write_text(json.dumps(result), encoding="utf-8")
    show(result)


if __name__ == "__main__":
    main()
