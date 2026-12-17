"""Check in the emulator which object-list entries really appear when a star-powered Mario flies through a level.

The rebuild has no Mario, so enemies it spawns are never killed and the game's five enemy slots can fill up. Here MesenCE
loads the level (capture_level.lua swaps in its layout and object list), and Mario is dragged through the position of every
entry with the star timer held, so the game's own star contact kills what he touches and frees the slots. The object slots are
logged every frame and each decoded entry is looked for near its decoded place.

    python tools/m5_objects/star_bot.py <rom zip> <levels dir> <mesen exe> <report dir> --rgb-profile <bin> --fetch-reference --level W606_UnderL ...

What it does not show: Mario is moved by position writes (not played), autoscroll is switched off, and Podoboos, Roto-Discs
and other hazards a star cannot kill keep their slots. A miss here is therefore evidence, not proof, that the game never
spawns the entry. Everything it writes is private.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ("m4_levels", "m4_sprites")]

import native_check  # noqa: E402
import sprite_run  # noqa: E402

from spritemine import inventory  # noqa: E402

SPEED = 2                  # pixels a frame: columns are 16 px, so the game looks at every column
HOLD = "32,200"            # where Mario waits at load in further runs when the camera stopped short (see run)
HIGH = 200                 # the one height of the last of those runs, above the lava


def waypoints(objects: list, width: int, height: int, vertical: bool) -> list[tuple[int, int]]:
    """Through every entry, in scroll order; y is kept inside the screen the game can draw."""
    order = sorted(objects, key=lambda o: (o["y"], o["x"]) if vertical else (o["x"], o["y"]))
    points = [(min(max(o["x"] * 16, 24), width - 24), min(max(o["y"] * 16, 48), height - 48)) for o in order]
    if vertical:
        return [(128, 48), *points, (128, height - 48)]
    return [(24, min(368, height - 48)), *points, (width - 24, min(368, height - 48))]


def appeared(rows: list, entry: dict, reach: tuple[int, int]) -> int | None:
    """The first frame a slot holds this entry's object near its decoded place."""
    ex, ey = entry["x"] * 16, entry["y"] * 16
    for frame, slots in rows:
        for state, ident, x, y in slots:
            if state and ident == entry["id"] and abs(x - ex) <= reach[0] and abs(y - ey) <= reach[1]:
                return frame
    return None


def camera_reach(rows: list, cameras: list, vertical: bool) -> int:
    """How far the camera got (level pixels, the far edge of the screen). Some rooms lock the scroll, so entries further on
    were never looked at; the first rows of a log, before the level is loaded, hold junk (Mario at 8192) and are skipped."""
    seen = [cy if vertical else cx for cx, cy, mario_x in cameras if mario_x < 8000]
    return (max(seen) if seen else 0) + (240 if vertical else 256)


def vertical_or_done(cameras: list, width: int, vertical: bool) -> bool:
    """Whether a sideways level's camera got to the last screen (vertical levels are not retried)."""
    return vertical or camera_reach([], cameras, False) >= width - 16


def reach_for(name: str) -> tuple[int, int]:
    if "ROTODISC" in name:
        return 96, 96
    if "BOOMBOOM" in name:
        return 24, 4000
    return 32, 48


def read_log(path: Path) -> list:
    rows = []
    with path.open(newline="") as handle:
        reader = csv.reader(handle)
        next(reader)
        for row in reader:
            rows.append((int(row[0]), [tuple(int(v) for v in cell.split(":")) for cell in row[5:13]]))
    return rows


def read_cameras(path: Path) -> list:
    with path.open(newline="") as handle:
        reader = csv.reader(handle)
        next(reader)
        return [(int(r[1]), int(r[2]), int(r[3])) for r in reader]


def run(worker, level_json: Path, scratch: Path) -> dict:
    level = json.loads(level_json.read_text("utf-8"))
    objects = level["object_lists"][0]["objects"]
    width, height = len(level["tiles"][0]) * 16, len(level["tiles"]) * 16
    job = {"id": level["name"], "level": level_json, "objects": level["object_lists"][0]["prg_offset"]}
    settings = worker.settings(job)
    labels = {**worker.assembly.constants, **worker.assembly.labels}
    settings.pop("SM_SPRITES", None)
    settings.update(SM_OBJLOG=1, SM_OBJ_X=labels["Objects_X"], SM_OBJ_XHI=labels["Objects_XHi"],
                    SM_OBJ_Y=labels["Objects_Y"], SM_OBJ_YHI=labels["Objects_YHi"], SM_STAR=1, SM_SPEED=SPEED,
                    SM_PATH=";".join(f"{x},{y}" for x, y in waypoints(objects, width, height, level["vertical"])))
    folder = scratch / level["name"]
    native_check.capture(worker.exe, scratch / "replay.nes", folder, settings)
    # A room loaded this way can drop Mario into lava before the drag starts or during it; a dead Mario moves no camera
    # (this, not a scroll lock, is what stopped 5-2's alternate room). If the camera fell short, run again holding him
    # still first, then also dragging him above the lava, and keep the run that got furthest.
    held = ""
    if not vertical_or_done(read_cameras(folder / "objects.csv"), width, level["vertical"]):
        high = ";".join(f"{x},{min(y, HIGH)}" for x, y in waypoints(objects, width, height, False))
        for label, extra in (("held", {"SM_HOLD": HOLD}), ("held_high", {"SM_HOLD": HOLD, "SM_PATH": high})):
            again = scratch / f"{level['name']}-{label}"
            native_check.capture(worker.exe, scratch / "replay.nes", again, dict(settings, **extra))
            if camera_reach([], read_cameras(again / "objects.csv"), False) > camera_reach([], read_cameras(folder / "objects.csv"), False):
                shutil.copy(again / "objects.csv", folder / "objects.csv")
                held = label
            if vertical_or_done(read_cameras(folder / "objects.csv"), width, False):
                break
    rows = read_log(folder / "objects.csv")
    found = {n: appeared(rows, e, reach_for(e["name"])) for n, e in enumerate(objects)}
    far = camera_reach(rows, read_cameras(folder / "objects.csv"), level["vertical"])
    axis = "y" if level["vertical"] else "x"
    unreached = [n for n, v in found.items() if v is None and objects[n][axis] * 16 > far]
    return {"level": level["name"], "camera_reached": far,
            "not_reached": [f"{n} {objects[n]['name']}" for n in unreached], "entries": len(objects), "frames_logged": len(rows), "retry_used": held,
            "appeared": sum(v is not None for v in found.values()),
            "not_seen": [f"{n} {objects[n]['name']}" for n, v in found.items() if v is None and n not in unreached]}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("rom", "levels", "exe", "report"):
        p.add_argument(name, type=Path)
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--level", action="append", required=True)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    if a.report.exists():
        raise FileExistsError(f"Refusing to overwrite: {a.report}")
    scratch = Path(tempfile.mkdtemp(prefix="starbot-"))
    try:
        worker = sprite_run.Worker(a.rom, scratch, inventory.fetch_reference(), a.exe, a.rgb_profile)
        (scratch / "replay.nes").write_bytes(worker.rom.image)
        a.report.mkdir(parents=True)
        results = []
        for name in a.level:
            path = next(f for f in sorted(a.levels.glob("world*/*.json"))
                        if json.loads(f.read_text("utf-8"))["name"] == name)
            try:
                results.append(run(worker, path, scratch))
                log = scratch / name / "objects.csv"
                shutil.copy(log, a.report / f"{name}_objects.csv")
            except (OSError, RuntimeError, KeyError) as exc:
                results.append({"level": name, "error": str(exc)[:200]})
            print(json.dumps(results[-1]), flush=True)
        (a.report / "star_bot.json").write_text(json.dumps(results, indent=1) + "\n", "utf-8")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
