"""Draw World 1-1's decoded objects on its decoded terrain and check them against normal play.

One headless MesenCE run plays World 1-1 from power-on with ordinary keys. Nothing is forced: the
level, its object list and its tileset are the ones the game itself loads, and the keys only run
right and jump (see ``capture_level.lua``, reactive key ``auto``). Every frame the run logs each
object slot (state, id, position) and the hardware sprites with the object slot that wrote each.

From that log this tool

* finds where the game first placed each object and pairs those places with the entries of the
  decoded object list (``spritemine.object_check``);
* measures, for stationary objects in their normal state, where the object's sprites sit relative
  to its position;
* draws every decoded entry onto the decoded terrain with the pose and colours from a sprite
  library built by ``tools/m4_sprites/sprite_run.py``.

Everything written is game data and stays private.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import sys
import tarfile
import zipfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "m4_levels"))
sys.path.insert(0, str(HERE.parent / "m4_sprites"))

import native_check  # noqa: E402
import sprite_run  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from spritemine import inventory, object_check as oc, refasm, sprite_capture as sprites  # noqa: E402

LEVEL = "W101L"
# Wait out the level start, then run right and jump on a fixed rhythm. The star key only keeps the star timer
# full so that Mario survives; it changes no object, and objects spawn by scroll position alone.
SCRIPT = "60:;2400:hop+star"
SCRIPT_NO_STAR = "60:;2400:hop"
TILE = oc.TILE
PLANTS = (160, 164, 166)      # piranha plants (green, fire, venus fire trap): they grow out of a pipe
WALKERS = (108, 109, 114)     # green and red Koopa, Goomba: spawn in the air or on the floor and settle
CARD = 65                     # end-of-level card: a roulette of power-up faces


def library_poses(catalogue: list, chr_rom: bytes) -> dict:
    """(object id, shape) -> (pose as sprite tuples, library name, pose number)."""
    found = {}
    for entry in catalogue:
        if entry["owner"] != "object":
            continue
        for number, pose in enumerate(entry["poses"]):
            picture = tuple((s["dx"], s["dy"], s["chr_offset_top"], s["chr_offset_bottom"],
                             (0x40 if s["flip_h"] else 0) | (0x80 if s["flip_v"] else 0) | (0x20 if s["behind"] else 0),
                             tuple(s["colours"])) for s in pose["sprites"])
            found.setdefault((entry["id"], sprites.shape(picture, chr_rom)), (picture, entry["name"], number))
    return found


def roulette(output: Path, terrain: Image.Image, faces: list, x: int, y: int, anchor: tuple, chr_rom: bytes,
             rgb: bytes) -> dict:
    """An animation of the end card cycling through its library poses on the terrain around it.

    The library holds one pose per face; ``faces`` is in the order the game showed them, each held
    8 game frames (the step lengths in the library's ``animations`` for the card).
    """
    area = (x - 32, y - 40, x + 48, y + 40)
    frames = []
    for pose in faces:
        picture = tuple((s["dx"], s["dy"], s["chr_offset_top"], s["chr_offset_bottom"],
                         (0x40 if s["flip_h"] else 0) | (0x80 if s["flip_v"] else 0) | (0x20 if s["behind"] else 0),
                         tuple(s["colours"])) for s in pose["sprites"])
        base = terrain.crop(area)
        base.alpha_composite(sprites.draw(picture, chr_rom, rgb), (x + anchor[0] - area[0], y + anchor[1] - area[1]))
        frames.append(base)
    gif, apng = output / "roulette.gif", output / "roulette.png"
    sprites.save_animation(frames, [round(8 * 1000 / sprites.FRAME_RATE)] * len(frames), gif, apng)
    strip = Image.new("RGBA", (frames[0].width * len(frames), frames[0].height))
    for n, frame in enumerate(frames):
        strip.paste(frame, (n * frame.width, 0))
    strip.save(output / "roulette_strip.png")
    return {"faces": len(frames), "game_frames_per_face": 8, "files": ["roulette.gif", "roulette.png", "roulette_strip.png"]}


def capture_run(worker: sprite_run.Worker, level_json: Path, level: dict, work: Path, ram_log: bool = False, script: str = SCRIPT) -> Path:
    job = {"id": "w101_natural", "level": level_json, "objects": level["object_lists"][0]["prg_offset"],
           "script": script, "suit": 0, "object_log": True,
           "hop_empty": level["tiles"][0][0], "ram_log": ram_log}      # open sky, to find pits in the bottom row
    native_check.capture(worker.exe, work / "replay.nes", work / job["id"], worker.settings(job))
    return work / job["id"]


def movie_capture(worker: sprite_run.Worker, level_json: Path, level: dict, work: Path, movie: Path) -> Path:
    """Replay a human run (unpacked MesenCE movie) with the same logs as ``capture_run``; Mario is not scripted."""
    job = {"id": "w101_movie", "level": level_json, "objects": level["object_lists"][0]["prg_offset"],
           "script": "1:", "suit": 0, "object_log": True, "ram_log": True, "tile_log": True, "movie": str(movie)}
    native_check.capture(worker.exe, work / "replay.nes", work / job["id"], worker.settings(job))
    return work / job["id"]


def measure(worker: sprite_run.Worker, folder: Path, rows: list) -> dict:
    """Poses and sprite-to-position offsets of objects seen standing still in their normal state."""
    by_frame = {r.frame: r for r in rows}
    still = [oc.stationary(rows, slot) for slot in range(oc.SLOTS)]
    chr_rom = worker.rom.chr
    samples: dict = {}
    drawn: dict = {}
    checked = recorded = 0
    for record in sprites.parse((folder / "sprites.bin").read_bytes()):
        recorded += 1
        row = by_frame.get(record.frame)
        if row is None:
            continue
        for owner, pose, entries in sprites.poses(record, chr_rom, worker.routines, worker.needed):
            if owner[0] != "object":
                continue
            slot = record.owners[entries[0]][0]
            state, ident, x, y = row.slots[slot]
            if ident != owner[1] or state != 2:
                continue
            left = min(record.oam[4 * i + 3] for i in entries)
            top = min(record.oam[4 * i] + 1 for i in entries)
            key = (ident, sprites.shape(pose, chr_rom))
            point = (left - (x - row.camera_x), top - (y - row.camera_y))
            samples.setdefault(key, []).append((point, record.frame in still[slot]))
            drawn.setdefault(key, pose)
            checked += 1
    return {"samples": samples, "drawn": drawn, "records": recorded, "pose_frames": checked}


def run(rom_path: Path, levels: Path, library: Path, work: Path, output: Path, report: Path, files: dict,
        exe: Path, rgb_profile: Path) -> dict:
    for target in (work, output, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    work.mkdir(parents=True)
    worker = sprite_run.Worker(rom_path, work, files, exe, rgb_profile)
    (work / "replay.nes").write_bytes(worker.rom.image)
    level_json = next(p for p in sorted(levels.glob("world*/*.json")) if json.loads(p.read_text("utf-8"))["name"] == LEVEL)
    level = json.loads(level_json.read_text("utf-8"))
    decoded = level["object_lists"][0]["objects"]
    folder = capture_run(worker, level_json, level, work)
    rows = oc.parse_rows((folder / "objects.csv").read_text())
    seen = oc.instances(rows)
    result = oc.match(decoded, seen)
    offsets = oc.spawn_offsets(decoded, result["pairs"])
    measured = measure(worker, folder, rows)
    names = {value: name[4:] for name, value in sorted(worker.assembly.constants.items(), reverse=True)
             if name.startswith("OBJ_") and 0 <= value <= 0xD6}

    catalogue = json.loads((library / "catalogue.json").read_text("utf-8"))
    known = library_poses(catalogue, worker.rom.chr)
    # Per object id, the pose seen most often standing still, and the offset most of those frames agree on.
    chosen: dict = {}
    for (ident, shape), points in measured["samples"].items():
        # Prefer frames in which the object stood still; an object that is always moving only has its
        # frames in general, and then the offset can be wrong by the distance it moves in a frame.
        still_points = [p for p, standing in points if standing]
        used = still_points if len(still_points) >= 5 else [p for p, _ in points]
        best = oc.mode_anchor(used)
        if ident not in chosen or len(used) > chosen[ident]["frames"]:
            chosen[ident] = {"shape": shape, "frames": len(used), "anchor": best[0], "anchor_frames": best[1],
                             "offset_from": "frames standing still" if used is still_points else "frames in motion",
                             "in_library": (ident, shape) in known}
    rgb = rgb_profile.read_bytes()

    terrain = Image.open(level_json.with_suffix(".png")).convert("RGBA")
    scene, boxes = terrain.copy(), terrain.copy()
    marks = ImageDraw.Draw(boxes)
    cards, entries = [], []
    crops = output / "poses"
    crops.mkdir(parents=True)
    for number, entry in enumerate(decoded, 1):
        ident = entry["id"]
        dx, dy = offsets.get(ident, (0, 0))
        x, y = entry["x"] * TILE + dx, entry["y"] * TILE + dy
        found = result["pairs"][number - 1]
        placed = "spawn position"
        behind_pipe = False
        points = oc.track(rows, found[0]) if found else []
        if ident in WALKERS and points:
            settled = oc.resting_position(points)
            if settled:
                y, placed = settled[1], "where the game left it after it settled (most common y)"
        elif ident in PLANTS and points:
            top = oc.raised_y(points)
            if top is not None:
                y, placed, behind_pipe = top, "fully out of its pipe (smallest y), drawn behind the pipe", True
        info = chosen.get(ident)
        status = "observed" if found else "not observed"
        entry_out = {"number": number, "id": ident, "name": names.get(ident, entry["name"]),
                     "tile_x": entry["x"], "tile_y": entry["y"], "status": status,
                     "spawn_instances": len(found),
                     "first_spawn": ({"frame": found[0].first_frame, "x": found[0].x, "y": found[0].y,
                                      "dx_from_tile_corner": found[0].x - entry["x"] * TILE,
                                      "dy_from_tile_corner": found[0].y - entry["y"] * TILE} if found else None)}
        picture = None
        if info and (ident, info["shape"]) in known:
            picture, library_name, pose_number = known[(ident, info["shape"])]
            entry_out["pose"] = {"source": "sprite library", "library_name": library_name, "pose_number": pose_number,
                                 "offset_frames": info["anchor_frames"], "of_frames": info["frames"],
                                 "offset_from": info["offset_from"]}
        elif info:
            picture = measured["drawn"][(ident, info["shape"])]
            entry_out["pose"] = {"source": "this run's capture (pose not found in the library)",
                                 "offset_frames": info["anchor_frames"], "of_frames": info["frames"]}
        else:
            entry_out["pose"] = None
        if picture:
            image = sprites.draw(picture, worker.rom.chr, rgb)
            ax, ay = info["anchor"]
            # The anchor is the sprites' top left corner relative to the object position.
            for canvas in (scene, boxes):
                canvas.alpha_composite(image, (max(0, x + ax), max(0, y + ay)))
                if behind_pipe:
                    # The pipe is terrain: put its cells (two columns from the pipe's top row down) back on top.
                    left, top = (entry["x"]) * TILE, entry["y"] * TILE
                    canvas.paste(terrain.crop((left, top, left + 2 * TILE, terrain.height)), (left, top))
            image.resize((image.width * 3, image.height * 3), Image.NEAREST).save(crops / f"{number:02d}.png")
            entry_out["drawn_at"] = {"x": x + ax, "y": y + ay}
            entry_out["placed_at"] = placed
            if ident == CARD:
                owner = next(c for c in catalogue if c["owner"] == "object" and c["id"] == CARD)
                # Faces in the order the game showed them: the first appearance of each pose in the library's
                # longest recorded sequence for the card.
                order = list(dict.fromkeys(step["pose"] for step in owner["animations"][0]["steps"])) \
                    if owner["animations"] else list(range(len(owner["poses"])))
                faces = [owner["poses"][n] for n in order]
                entry_out["roulette"] = roulette(output, terrain, faces, x, y, (ax, ay), worker.rom.chr, rgb)
                entry_out["roulette"]["library_pose_order"] = order
        colour = (0, 255, 0, 255) if found else (255, 0, 0, 255)
        marks.rectangle([x, y, x + TILE - 1, y + TILE - 1], outline=colour)
        marks.text((x + 2, y - 10), str(number), fill=(255, 255, 255, 255))
        entries.append(entry_out)
    scene.save(output / "world11_objects.png")
    boxes.save(output / "world11_objects_boxes.png")

    unmatched = Counter(names.get(i.ident, str(i.ident)) for i in result["unmatched"])
    cam_max = max(r.camera_x for r in rows)
    width = len(level["tiles"][0]) * TILE
    summary = {
        "schema": 1, "level": LEVEL, "rom_sha256": worker.rom.metadata.rom_sha256,
        "tool_git_commit": inventory.tool_commit(),
        "emulator_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "library_catalogue_sha256": hashlib.sha256((library / "catalogue.json").read_bytes()).hexdigest(),
        "input_script": SCRIPT, "forced_states": "none",
        "frames_logged": len(rows), "run_end": (folder / "done.txt").read_text().strip(),
        "camera_max_x": cam_max, "level_width_pixels": width,
        "camera_reached_fraction": round(min(1.0, (cam_max + 256) / width), 3),
        "decoded_entries": len(decoded),
        "entries_observed": sum(e["status"] == "observed" for e in entries),
        "entries_not_observed": [f"{e['number']} {e['name']}" for e in entries if e["status"] == "not observed"],
        "spawn_instances_seen": len(seen), "spawn_instances_matched": len(seen) - len(result["unmatched"]),
        "spawn_instances_unmatched_by_object": dict(unmatched),
        "spawn_offsets_from_tile_corner_by_id": {names.get(i, str(i)): list(v) for i, v in offsets.items()},
        "entries_with_library_pose": sum(bool(e["pose"]) and e["pose"]["source"] == "sprite library" for e in entries),
        "entries_with_pose_from_capture_only": sum(bool(e["pose"]) and e["pose"]["source"] != "sprite library" for e in entries),
        "entries_without_pose": sum(e["pose"] is None for e in entries),
        "sprite_records": measured["records"], "pose_frames_used_for_offsets": measured["pose_frames"],
        "entries": entries,
    }
    report.mkdir(parents=True)
    (report / "world11_objects.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
    write_page(output, summary, entries)
    return summary


def write_page(output: Path, summary: dict, entries: list) -> None:
    rows = []
    for e in entries:
        first = e["first_spawn"]
        spawn = (f"frame {first['frame']}, offset {first['dx_from_tile_corner']},{first['dy_from_tile_corner']} px"
                 if first else "not seen in this run")
        pose = ("<img src=\"poses/%02d.png\">" % e["number"]) if e["pose"] else "no pose captured"
        source = (e["pose"]["source"] + "; placed: " + e.get("placed_at", "")) if e["pose"] else "-"
        rows.append(f"<tr><td>{e['number']}</td><td>{html.escape(e['name'])} ({e['id']})</td>"
                    f"<td>{e['tile_x']}, {e['tile_y']}</td><td>{e['status']}</td><td>{html.escape(spawn)}</td>"
                    f"<td>{pose}</td><td>{html.escape(source)}</td></tr>")
    card = next((e for e in entries if e.get("roulette")), None)
    show = ("<h2>End card roulette (library poses, 8 game frames each, in order)</h2>"
            "<img src=\"roulette.gif\" style=\"zoom:3\"> <img src=\"roulette_strip.png\" style=\"zoom:3\">") if card else ""
    (output / "index.html").write_text(
        "<!doctype html><meta charset=\"utf-8\"><title>World 1-1 objects (private)</title>"
        "<style>body{font:14px sans-serif;background:#789;color:#fff}img{image-rendering:pixelated}"
        ".wide{overflow-x:auto;background:#000}.wide img{display:block}td,th{border:1px solid #567;padding:4px;vertical-align:top}"
        "table{border-collapse:collapse;background:#456}</style>"
        "<h1>SMB3 World 1-1: decoded objects on decoded terrain</h1>"
        "<p><b>Labels.</b> Terrain: <i>decoded</i> from the ROM and equal to the game's tile memory (see LEVELS.md). "
        "Object ids and tile positions: <i>decoded</i> from the ROM's object list. Pose and colours: <i>captured</i> "
        "(library). Sprite offset and spawn offset: <i>captured</i> in one play-through. Objects are drawn standing at "
        "their spawn position; movement, projectiles and objects made during play are not shown.</p>"
        f"<p>Decoded entries: {summary['decoded_entries']}. Observed spawning in the run: {summary['entries_observed']}. "
        f"Camera reached {summary['camera_max_x'] + 256} of {summary['level_width_pixels']} pixels "
        f"({summary['camera_reached_fraction']:.0%}). Run: {html.escape(summary['run_end'])}.</p>"
        "<h2>Objects drawn</h2><div class=\"wide\"><img src=\"world11_objects.png\"></div>"
        "<h2>Decoded positions (green: seen spawning, red: not seen)</h2>"
        "<div class=\"wide\"><img src=\"world11_objects_boxes.png\"></div>"
        + show + "<h2>Entries</h2><table><tr><th>#</th><th>Object</th><th>Tile x, y</th><th>Status</th><th>First spawn in game</th>"
        "<th>Pose</th><th>Pose source</th></tr>" + "".join(rows) + "</table>", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="levels folder written by spritemine.level_build")
    p.add_argument("library", type=Path, help="folder written by tools/m4_sprites/sprite_run.py (has catalogue.json)")
    p.add_argument("work", type=Path, help="New private directory for the capture")
    p.add_argument("output", type=Path, help="New private directory for images and the page")
    p.add_argument("report", type=Path, help="New private directory for world11_objects.json")
    p.add_argument("--mesen", type=Path, required=True)
    p.add_argument("--rgb-profile", type=Path, required=True)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.library, a.work.resolve(), a.output, a.report, files,
                      a.mesen.resolve(strict=True), a.rgb_profile)
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(f"world11_objects: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in summary.items() if k != "entries"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
