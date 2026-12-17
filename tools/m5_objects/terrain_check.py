"""Compare the terrain layer of the enemy-only panoramas with emulator frames, level by level.

The panorama draws the level behind its sprites with the background palette the game's ``Setup_PalData`` produced (static
decoder table for World 1-1), the level's CHR pages, the animation pages the game would cycle and a zero random seed. This
builds exactly that layer (``asset_enemies.terrain_layer``) and compares it with the frames ``native_check.py`` captured in
MesenCE, where the game loaded the same level. Sprites are masked out by their sprite-memory rectangles. Nothing is run in
the emulator here: give it the capture folder of a ``native_check.py`` run.

    python tools/m5_objects/terrain_check.py <rom zip> <levels dir> <captures dir> <report dir> --rgb-profile <bin> --fetch-reference

A level passes when every compared pixel is equal (screen columns 16 to 239 of the playfield, sprites excluded) in every
usable frame. Cells where the emulator's tile memory differs from the panorama's zero-seed map are left out of the pixel comparison and
counted; a difference that is not between two random-decoration values (the rule ``native_check.py`` uses) fails the level. Cells no frame showed are not verified, so each level also reports how much of it was seen;
a level that passes with less than half of its cells seen is labelled ``passed_partly_seen``. The report holds no pixels.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ("m4_levels", "m4_sprites")] + [str(HERE)]

SEEN_FOR_FULL_PASS = 0.5
# Background palette entries the screen can show: the backdrop and colours 1 to 3 of the four background palettes.
BACKGROUND_ENTRIES = tuple(i for i in range(16) if i == 0 or i % 4)


def is_fade_step(load: int, now: int) -> bool:
    """A palette value the game's fade out passes through: the same hue, darker, or black ($0F)."""
    return now == 0x0F or (now < load and now & 0x0F == load & 0x0F)


def palette_change(folder: Path, in_level=None) -> tuple[str, list[dict]]:
    """Whether the background palette in any captured frame differs from the one at load.

    ``in_level`` says from a capture's tile memory whether the game was still in the level; frames after it left are not
    looked at. ``not_recorded`` for captures made before the palette was dumped, ``faded`` if every difference is a step
    of a fade out, otherwise ``changed``. Also returns one record per distinct palette: the frames that had it and the
    entries that differ.
    """
    at_load = folder / "palette.bin"
    if not at_load.is_file():
        return "not_recorded", []
    first = at_load.read_bytes()
    found: dict = {}
    with (folder / "frames.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            path = folder / f"{row['capture']}_pal.bin"
            if not path.is_file():
                return "not_recorded", []
            memory = folder / f"{row['capture']}_mem.bin"
            if in_level and memory.is_file() and not in_level(memory.read_bytes()):
                continue
            now = path.read_bytes()
            differing = tuple((i, first[i], now[i]) for i in BACKGROUND_ENTRIES if now[i] != first[i])
            if differing:
                found.setdefault(differing, []).append(row["capture"])
    faded = all(is_fade_step(load, now) for key in found for _, load, now in key)
    return ("unchanged" if not found else "faded" if faded else "changed",
            [{"entries_index_load_now": [list(d) for d in key], "captures": value} for key, value in found.items()])


def status(compared: int, equal: int, frames: int, seen: int, cells: int) -> str:
    if not frames or not compared:
        return "not_compared"
    if equal != compared:
        return "failed"
    return "passed" if seen >= SEEN_FOR_FULL_PASS * cells else "passed_partly_seen"


def table(rows: list[dict]) -> str:
    lines = ["| Level | World | Status | Pixels equal / compared | Share | Frames | Cells seen | Random cells left out | Background palette |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if "error" in r:
            lines.append(f"| {r['level']} | {r['world']} | error: {r['error']} | | | | | | |")
            continue
        share = f"{100 * r['equal'] / r['compared']:.3f}%" if r["compared"] else "-"
        lines.append(f"| {r['level']} | {r['world']} | {r['status']} | {r['equal']:,} / {r['compared']:,} | {share} | "
                     f"{r['frames']} | {r['cells_seen']} / {r['cells']} | {r['random_cells_excluded']} | "
                     f"{r.get('background_palette', 'not_recorded')} |")
    return "\n".join(lines) + "\n"


_context = None


def _start(rom: Path, profile: Path, files: dict) -> None:
    global _context
    import native_check
    import sprite_run
    scratch = Path(tempfile.mkdtemp(prefix="terrain-"))
    checker = native_check.Checker(rom, scratch, files, Path(sys.executable), profile)
    worker = sprite_run.Worker(rom, scratch, files, Path(sys.executable), profile)
    _context = (checker, worker, scratch)


def check_level(item: tuple[Path, Path]) -> dict:
    path, folder = item
    import asset_enemies as ae
    import asset_rebuild as ar
    import native_check
    from spritemine import level_build as lb
    checker, worker, _ = _context
    level = json.loads(path.read_text("utf-8"))
    row = {"level": level["name"], "map": path.stem, "world": level["world"], "tileset": level["tileset"]}
    try:
        if not (folder / "tile_mem.bin").is_file():
            raise RuntimeError("no emulator capture")
        columns, rows = len(level["tiles"][0]), len(level["tiles"])
        zero = b"\x00" * 8

        def make_game():
            return ar.Rebuild(worker.rom.prg, worker.assembly, level, level["object_lists"][0]["prg_offset"], 0, zero)

        shown, pages0, (anim, _), palette = ae.terrain_layer(checker, worker, level, level["name"], zero, make_game)
        low, high = checker.context.at("Tile_Mem_AddrVL"), checker.context.at("Tile_Mem_AddrVH")
        screens = rows // lb.VERTICAL_ROWS if level["vertical"] else 0
        bases = [worker.rom.prg[low + s] | worker.rom.prg[high + s] << 8 for s in range(screens)]

        def read_grid(memory: bytes):
            return native_check.grid_from_tile_mem(memory, level["vertical"], rows, columns, bases)

        native = read_grid((folder / "tile_mem.bin").read_bytes())
        differ = frozenset((x, y) for y, (a, b) in enumerate(zip(shown["grid"], native))
                           for x, (one, two) in enumerate(zip(a, b)) if one != two)
        # native_check's rule: the loader run with the capture's seed may differ from the emulator only between values that
        # random cells take; anything else is unexplained and fails the level.
        seed = bytes.fromhex((folder / "seed.txt").read_text().strip())
        seeded = lb.run_loader(worker.rom.prg, worker.assembly, level["prg_offset"], level["tileset"],
                               max((level["world"] or 1) - 1, 0), seed)["grid"]
        random_values = set()
        for grid in (seeded, *(lb.run_loader(worker.rom.prg, worker.assembly, level["prg_offset"], level["tileset"],
                                             max((level["world"] or 1) - 1, 0), s)["grid"] for s in lb.SEEDS)):
            random_values.update(grid[y][x] for x, y in level["random_cell_positions"])
        unexplained = sum(one != two and not (one in random_values and two in random_values)
                          for a, b in zip(seeded, native) for one, two in zip(a, b))
        # A difference from the panorama's zero-seed map is only excused where both values are random decorations.
        unexplained += sum(not (shown["grid"][y][x] in random_values and native[y][x] in random_values) for x, y in differ)
        variants = [checker.renderer.image(shown, level["tileset"], (pages0[0], pages0[1], page & 0x7E, (page & 0x7E) + 1),
                                           palette) for page in dict.fromkeys(anim)]
        result = native_check.compare_frames(variants, folder, native, read_grid, level["vertical"], differ)
        row.update(compared=result["inner_pixels"], equal=result["inner_equal"], frames=result["frames"],
                   frames_not_used=result["frames_not_used"], frames_with_differences=result["frames_with_differences"],
                   worst_frames=result["worst_frames"], cells_seen=result["cells_seen"], cells=result["cells_total"],
                   random_cells_excluded=len(differ), cells_differing_not_random=unexplained,
                   animation_pages=anim, level_pages=list(pages0))
        def in_level(data: bytes) -> bool:       # the rule native_check.compare_frames uses to drop a frame
            changed = sum(a != b for one, two in zip(native, read_grid(data)) for a, b in zip(one, two))
            return changed <= len(native) * len(native[0]) // 5

        row["background_palette"], row["palette_changes"] = palette_change(folder, in_level)
        row["status"] = status(row["compared"], row["equal"], row["frames"], row["cells_seen"], row["cells"])
        if row["cells_differing_not_random"]:
            row["status"] = "failed"
    except (OSError, ValueError, RuntimeError, KeyError, IndexError) as exc:
        row["error"] = f"{type(exc).__name__}: {exc}"[:200]
    return row


def jobs_for(levels: Path, captures: list[Path], only: list[str]) -> list[tuple[Path, Path]]:
    """Every level that has an enemy panorama (a non-empty object list), with its capture folder."""
    out = []
    for path in sorted(levels.glob("world*/*.json")):
        level = json.loads(path.read_text("utf-8"))
        if any(o["objects"] for o in level["object_lists"]) and (not only or level["name"] in only):
            found = [c / path.stem for c in captures if (c / path.stem / "tile_mem.bin").is_file()]
            out.append((path, found[-1] if found else captures[0] / path.stem))
    return out


def main(argv: list[str] | None = None) -> int:
    from spritemine import inventory
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("rom", "levels", "captures", "report"):
        p.add_argument(name, type=Path)
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--also", type=Path, nargs="+", default=[],
                   help="Later capture folders (native_check reruns); a level takes its capture from the last one that has it")
    p.add_argument("--only", nargs="+", default=[], help="Level names to check; default is every level with objects")
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    if a.report.exists():
        print(f"terrain_check: Refusing to overwrite: {a.report}", file=sys.stderr)
        return 2
    files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
    items = jobs_for(a.levels, [a.captures, *a.also], a.only)
    if not items:
        print("terrain_check: no levels to check", file=sys.stderr)
        return 2
    with ProcessPoolExecutor(a.jobs, initializer=_start, initargs=(a.rom, a.rgb_profile, files)) as pool:
        rows = list(pool.map(check_level, items))
    rows.sort(key=lambda r: (r["world"] or 0, r["level"], r["map"]))
    a.report.mkdir(parents=True)
    counts: dict = {}
    for r in rows:
        counts[r.get("status", "error")] = counts.get(r.get("status", "error"), 0) + 1
    summary = {"schema": 1, "tool_git_commit": inventory.tool_commit(), "captures": [str(c) for c in (a.captures, *a.also)],
               "pass_rule": f"every compared pixel equal; passed_partly_seen if under {SEEN_FOR_FULL_PASS:.0%} of cells were seen",
               "background_palette_changed": [r["level"] for r in rows if r.get("background_palette") == "changed"],
               "background_palette_faded": [r["level"] for r in rows if r.get("background_palette") == "faded"],
               "background_palette_not_recorded": sum(r.get("background_palette") == "not_recorded" for r in rows),
               "counts": counts, "pixels_compared": sum(r.get("compared", 0) for r in rows),
               "pixels_equal": sum(r.get("equal", 0) for r in rows), "levels": rows}
    (a.report / "terrain_check.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
    (a.report / "terrain_check.md").write_text(table(rows), "utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "levels"}, indent=1))
    for r in rows:
        if r.get("status") != "passed":
            print(r["level"], r.get("status") or r.get("error"), r.get("compared", 0) - r.get("equal", 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
