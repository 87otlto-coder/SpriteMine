"""Capture SMB3 sprites in MesenCE and build a private sprite library from them.

Two kinds of run, each a fresh headless emulator:

* every built level map, loaded with its own object list while the camera is dragged
  across it, so that its enemies and items appear;
* scripted play in a land level and a water level with each of Mario's suits.

Each sprite is rebuilt from CHR ROM tiles and checked against the captured screen.
Everything written is game data and stays private.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import sys
import tarfile
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "m4_levels"))

import native_check  # noqa: E402
from spritemine import inventory, inventory_decode as dec, refasm, sprite_capture as sprites  # noqa: E402
from spritemine.rom import load_rom  # noqa: E402

BANK = 8192
RECORD_EVERY, SCREEN_EVERY, DRAG_SPEED = 3, 24, 2
SUIT_SETTLE = 60        # frames from the first record until the suit change has finished
SUITS = ("small", "big", "fire", "raccoon", "frog", "tanooki", "hammer")
LAND_LEVEL, WATER_LEVEL = "W101L", "W301L"
# Stand, walk, turn, run and skid, jump, duck, attack, then a long run and repeated jumps to fly.
LAND_SCRIPT = ("40:;50:right;40:left;30:;70:right+b;20:left;30:;20:a;40:;30:right+a;40:;40:down;30:;"
               "10:b;20:;10:b;20:;30:down+b;60:;150:right+b;"
               + "8:right+b+a;4:right+b;" * 20 + "60:right;40:;20:left+b;30:")
# Sink, swim strokes both ways, duck.
WATER_SCRIPT = ("60:;" + "8:a;16:;" * 6 + "8:right+a;16:right;" * 6 + "8:left+a;16:left;" * 4
                + "60:down;30:;10:b;30:")


def jobs_for(levels: Path, only: list[str]) -> list[dict]:
    """One run per object list of each map, then the scripted Mario runs."""
    found, scripted = [], {}
    for path in sorted(levels.glob("world*/*.json")):
        level = json.loads(path.read_text("utf-8"))
        if level["name"] in (LAND_LEVEL, WATER_LEVEL):
            scripted.setdefault(level["name"], path)
        if only and level["name"] not in only:
            continue
        for n, objects in enumerate(level["object_lists"]):
            found.append({"id": f"{path.stem}_o{n}", "level": path, "objects": objects["prg_offset"]})
    if not only or "player" in only:
        for name, script, scene in ((LAND_LEVEL, LAND_SCRIPT, "land"), (WATER_LEVEL, WATER_SCRIPT, "water")):
            if name in scripted:
                found += [{"id": f"player_{scene}_{suit}", "level": scripted[name], "objects": None,
                           "suit": n, "script": script} for n, suit in enumerate(SUITS)]
    return found


class Worker:
    def __init__(self, rom_path: Path, work: Path, files: dict, exe: Path, rgb_profile: Path):
        self.rom = load_rom(rom_path)
        if self.rom.metadata.rom_sha256 != inventory.ROM_SHA256:
            raise ValueError("Unverified ROM: expected SMB3 US PRG1 / Revision A")
        self.assembly = refasm.assemble(files)
        if refasm.compare(self.assembly, self.rom.prg)["mismatched_bytes"]:
            raise ValueError("Reference does not match this ROM")
        dec.load_profile(rgb_profile)                     # size check
        self.rgb = rgb_profile.read_bytes()
        self.routines = sprites.Routines(self.assembly.label_offsets)
        self.needed = sprites.bank_requirements(self.rom.prg, self.assembly.label_offsets)
        self.work, self.exe = work, exe

    def settings(self, job: dict) -> dict:
        labels = {**self.assembly.constants, **self.assembly.labels}
        level = json.loads(job["level"].read_text("utf-8"))
        loop_end = self.assembly.label_offsets["PRG000_C9D2"]
        if self.rom.prg[loop_end:loop_end + 2] != b"\xca\x10":     # DEX, BPL: the object loop's end
            raise ValueError("Object loop not where the reference says it is")
        objects = (native_check.empty_object_list(self.rom.prg) if job["objects"] is None
                   else 0xC000 + job["objects"] - 6 * BANK)
        path = native_check.sweep(len(level["tiles"][0]) * 16, len(level["tiles"]) * 16, level["vertical"])
        settings = {"SM_LAYOUT": 0xA000 + level["prg_offset"] % BANK, "SM_OBJECTS": objects,
                    "SM_TILESET": level["tileset"], "SM_WORLD": max((level["world"] or 1) - 1, 0),
                    "SM_HOOK": labels["PRG030_893F"], "SM_LOADER": labels["LevelLoad_ByTileset"],
                    "SM_RANDOM": labels["RandomN"], "SM_PSWITCH": labels["Level_PSwitchCnt"],
                    "SM_RASTER": labels["Raster_Effect"], "SM_SPEED": DRAG_SPEED,
                    "SM_EVERY": 150, "SM_PATH": ";".join(f"{x},{y}" for x, y in path),
                    "SM_SPRITES": 1, "SM_SPRITE_EVERY": RECORD_EVERY, "SM_SCREEN_EVERY": SCREEN_EVERY,
                    "SM_OBJECT_LOOP": labels["PRG000_C975"], "SM_OBJECT_LOOP_END": labels["PRG000_C9D2"] + 3,
                    "SM_SLOT": labels["SlotIndexBackup"], "SM_OBJECT_IDS": labels["Level_ObjectID"],
                    "SM_BANKS": labels["PatTable_BankSel"],
                    "SM_HVIS": labels["Objects_SprHVis"], "SM_VVIS": labels["Objects_SprVVis"]}
        if job["objects"] is None:
            settings.update(SM_INPUT=job["script"], SM_SUIT=job["suit"], SM_QUEUE_SUIT=labels["Player_QueueSuit"],
                            SM_SCREEN_EVERY=24)
        return settings

    def run(self, job: dict) -> dict:
        folder = self.work / job["id"]
        entry = {"run": job["id"], "records": 0, "frames_checked": 0, "pixels_compared": 0, "pixels_equal": 0}
        found: dict = {}
        try:
            native_check.capture(self.exe, self.work / "replay.nes", folder, self.settings(job))
            log = folder / "sprites.bin"
            data = log.read_bytes()
            first = None
            for record in sprites.parse(data):
                entry["records"] += 1
                first = first or record.frame
                counts = sprites.check(record, self.rom.chr, self.rgb)
                if record.screen is not None:
                    entry["frames_checked"] += 1
                    entry["pixels_compared"] += sum(c for c, _ in counts.values())
                    entry["pixels_equal"] += sum(e for _, e in counts.values())
                # Mario is still changing into the chosen suit at the start of a scripted run.
                if "suit" in job and record.frame < first + SUIT_SETTLE:
                    continue
                for owner, pose, where in sprites.poses(record, self.rom.chr, self.routines, self.needed):
                    if owner[0] == "routine" and owner[1] == "Player_Draw" and "suit" in job:
                        owner = ("player", SUITS[job["suit"]])
                    key = (owner, sprites.shape(pose, self.rom.chr))
                    if key not in found:
                        found[key] = {"sprites": pose, "seen": 0, "run": job["id"], "frame": record.frame,
                                      "checked": 0, "wrong": 0, "colours": {}}
                    found[key]["seen"] += 1
                    version = tuple(sorted((s[0], s[1], s[5]) for s in pose))
                    found[key]["colours"].setdefault(version, [0, pose])[0] += 1
                    compared = sum(counts[i][0] for i in where if i in counts)
                    wrong = compared - sum(counts[i][1] for i in where if i in counts)
                    found[key]["checked"] = max(found[key]["checked"], compared)
                    found[key]["wrong"] += wrong
            entry["log_sha256"] = hashlib.sha256(data).hexdigest()
            log.unlink()            # large, and reproducible from the same inputs
        except (OSError, RuntimeError, ValueError, KeyError, IndexError) as exc:
            entry["error"] = str(exc)
        return {"entry": entry, "found": found}


_worker: Worker | None = None


def _start(*args):
    global _worker
    _worker = Worker(*args)


def _run(job: dict) -> dict:
    return _worker.run(job)


def merge(library: dict, found: dict) -> None:
    for key, pose in found.items():
        if key in library:
            library[key]["seen"] += pose["seen"]
            library[key]["checked"] = max(library[key]["checked"], pose["checked"])
            library[key]["wrong"] += pose["wrong"]
            for version, (seen, pictured) in pose["colours"].items():
                library[key]["colours"].setdefault(version, [0, pictured])[0] += seen
            library[key]["runs"].add(pose["run"])
        else:
            library[key] = dict(pose, runs={pose["run"]},
                                colours={v: list(entry) for v, entry in pose["colours"].items()})


def write_library(library: dict, output: Path, chr_rom: bytes, rgb: bytes, names: dict) -> list[dict]:
    """One sheet of poses per owner, a catalogue and an index page."""
    owners: dict = {}
    for (owner, _), pose in library.items():
        owners.setdefault(owner, []).append(pose)
    (output / "sheets").mkdir(parents=True)
    catalogue = []
    for owner, found in sorted(owners.items(), key=lambda item: (item[0][0], str(item[0][1]))):
        kind, ident = owner
        found.sort(key=lambda p: (-p["seen"], p["run"], p["frame"]))
        numbered = kind in ("object", "wrong_bank")
        label = names.get(ident, f"object_{ident:02X}") if numbered else ident
        stem = f"{kind}_{ident:02X}_{label}" if numbered else f"{kind}_{label}"
        partial = sprites.fragments([(p["seen"], p["sprites"]) for p in found])
        found = [p for n, p in enumerate(found) if n not in partial]
        drawn = sprites.choose_colours([list(p["colours"].values()) for p in found])
        images = [sprites.draw(picture, chr_rom, rgb) for picture in drawn]
        first, second = sprites.facings([p["sprites"] for p in found], chr_rom)
        sprites.sheet([images[n] for n in first], [None if n is None else images[n] for n in second]).save(
            output / "sheets" / f"{stem}.png")
        catalogue.append({
            "owner": kind, "id": ident, "name": label, "fragments_left_out": len(partial), "sheet": f"sheets/{stem}.png",
            "arrangement": "captured", "palette": "captured", "tiles": "raw",
            "poses": [{"times_seen": p["seen"], "first_seen": {"run": p["run"], "frame": p["frame"]},
                       "runs": len(p["runs"]),
                       "screen_pixels_checked": p["checked"], "screen_pixels_wrong": p["wrong"],
                       "colour_versions": [{"times_seen": n, "colours": [list(s[5]) for s in pictured]}
                                           for n, pictured in sorted(p["colours"].values(), key=lambda v: -v[0])],
                       "sprites": [{"dx": dx, "dy": dy, "chr_offset_top": top, "chr_offset_bottom": bottom,
                                    "flip_h": bool(a & 0x40), "flip_v": bool(a & 0x80), "behind": bool(a & 0x20),
                                    "colours": list(colours)}
                                   for dx, dy, top, bottom, a, colours in picture]}
                      for p, picture in zip(found, drawn)]})
    def section(c: dict) -> str:
        what = ("drawn with another object's tiles loaded; unidentified shapes, not this object's art"
                if c["owner"] == "wrong_bank" else c["owner"])
        return (f"<h2>{html.escape(c['name'])} <small>{html.escape(what)}, {len(c['poses'])} poses</small></h2>"
                f"<img src=\"{html.escape(c['sheet'])}\">")

    ordered = sorted(catalogue, key=lambda c: c["owner"] == "wrong_bank")     # glitched ones last
    rows = "".join(section(c) for c in ordered)
    (output / "index.html").write_text(
        "<!doctype html><meta charset=\"utf-8\"><title>SMB3 sprites (private)</title>"
        "<style>body{font:14px sans-serif;background:#789;color:#fff}img{image-rendering:pixelated;zoom:3}"
        "small{font-weight:normal}</style><h1>SMB3 sprites captured by owner</h1>"
        "<p>A pose is what the game drew for one object or routine in one frame. It is not claimed to be "
        "a complete character.</p>" + rows, encoding="utf-8")
    return catalogue


def run(rom_path: Path, levels: Path, work: Path, output: Path, report: Path, files: dict, exe: Path,
        rgb_profile: Path, only: list[str], jobs: int = 1) -> dict:
    for target in (work, output, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    rom = load_rom(rom_path)
    todo = jobs_for(levels, only)
    if not todo:
        raise ValueError("No runs to make")
    work.mkdir(parents=True)
    (work / "replay.nes").write_bytes(rom.image)
    library: dict = {}
    entries = []
    with ProcessPoolExecutor(max_workers=jobs, initializer=_start,
                             initargs=(rom_path, work, files, exe, rgb_profile)) as pool:
        for result in pool.map(_run, todo):
            entries.append(result["entry"])
            merge(library, result["found"])
            print(json.dumps({k: result["entry"][k] for k in ("run", "error") if k in result["entry"]}
                             | {"poses": len(result["found"])}), flush=True)

    assembly = refasm.assemble(files)
    names = {value: name[4:] for name, value in sorted(assembly.constants.items(), reverse=True)
             if name.startswith("OBJ_") and 0 <= value <= 0xD6}
    output.mkdir(parents=True)
    catalogue = write_library(library, output, rom.chr, rgb_profile.read_bytes(), names)

    placed: set = set()
    for path in levels.glob("world*/*.json"):
        for objects in json.loads(path.read_text("utf-8"))["object_lists"]:
            placed.update(o["id"] for o in objects["objects"])
    captured = {c["id"] for c in catalogue if c["owner"] == "object"}
    used = {s[half] // 16 for c in catalogue if c["owner"] != "wrong_bank" for p in c["poses"] for s in p["sprites"]
            for half in ("chr_offset_top", "chr_offset_bottom")}

    def total(key):
        return sum(e[key] for e in entries)

    summary = {
        "schema": 1, "rom_sha256": rom.metadata.rom_sha256, "tool_git_commit": inventory.tool_commit(),
        "emulator_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "rgb_profile_sha256": hashlib.sha256(rgb_profile.read_bytes()).hexdigest(),
        "runs": len(entries), "runs_failed": [e["run"] for e in entries if "error" in e],
        "frames_recorded": total("records"), "frames_checked_against_screen": total("frames_checked"),
        "sprite_pixels_compared": total("pixels_compared"), "sprite_pixels_equal": total("pixels_equal"),
        "object_ids_named": len(names), "object_ids_placed_in_built_maps": len(placed),
        "object_ids_placed_and_captured": len(placed & captured),
        "object_ids_captured_not_placed": len(captured - placed),
        "object_ids_placed_not_captured": sorted(f"{i:02X} {names.get(i, '')}".strip() for i in placed - captured),
        "routines_captured": sorted(c["name"] for c in catalogue if c["owner"] == "routine"),
        "player_suits_captured": sorted(c["name"] for c in catalogue if c["owner"] == "player"),
        "poses": sum(len(c["poses"]) for c in catalogue if c["owner"] != "wrong_bank"),
        "wrong_bank_poses": sum(len(c["poses"]) for c in catalogue if c["owner"] == "wrong_bank"),
        "fragment_poses_left_out": sum(c["fragments_left_out"] for c in catalogue),
        "wrong_bank_objects": sorted(c["name"] for c in catalogue if c["owner"] == "wrong_bank"),
        "poses_compared_with_screen": sum(bool(p["screen_pixels_checked"]) for c in catalogue for p in c["poses"]),
        "poses_with_wrong_pixels": sum(bool(p["screen_pixels_wrong"]) for c in catalogue for p in c["poses"]),
        "chr_tiles_used": len(used), "chr_tiles_total": len(rom.chr) // 16,
    }
    report.mkdir(parents=True)
    (report / "sprites.json").write_text(json.dumps(dict(summary, run_results=entries), indent=1) + "\n", "utf-8")
    (output / "catalogue.json").write_text(json.dumps(catalogue, indent=1) + "\n", "utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="levels folder written by spritemine.level_build")
    p.add_argument("work", type=Path, help="New private directory for captures")
    p.add_argument("output", type=Path, help="New private directory for sheets and catalogue")
    p.add_argument("report", type=Path, help="New private directory for sprites.json")
    p.add_argument("--mesen", type=Path, required=True,
                   help="Mesen.exe with a settings.json beside it that allows script file access")
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--only", nargs="+", default=[], help="Level names to run, and 'player' for Mario; default all")
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                   help="Emulators to run at once")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.work.resolve(), a.output, a.report, files, a.mesen.resolve(strict=True),
                      a.rgb_profile, a.only, a.jobs)
    except (OSError, ValueError, RuntimeError, KeyError, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(f"sprite_run: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
