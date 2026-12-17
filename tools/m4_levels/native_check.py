"""Check built level maps against MesenCE, level by level.

For every map in a level_build output folder this starts a fresh headless MesenCE,
has the game load that level (see capture_level.lua), and compares two things:

* the game's tile memory with the map's tile grid, cell by cell;
* captured frames with the rendered map, pixel by pixel.

Levels are loaded by overriding the pointers the world map would have chosen, and
with no enemies or items, so this checks terrain and its rendering, not the way a
player reaches the level. Captures are game data and stay private.
"""
from __future__ import annotations

import argparse
import csv
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

from PIL import Image

from spritemine import frame_match, inventory, inventory_decode as dec, level_build, refasm
from spritemine.rom import load_rom

HERE = Path(__file__).resolve().parent
BANK = 8192
TILE_MEM = 0x1950
SPEED, EVERY = 3, 40
# Split-screen mode used for water and for airship intros. Screen lines 161 and 162 show only
# the backdrop while the game switches, and from line 163 down it shows the bottom of the map,
# as if the camera were at its lowest position (y 239).
RASTER_PARTITION = 0x40
PARTITION = (161, 163, 239)
# While Level_PSwitchCnt is not zero the game puts CHR page $3E in the second background half. The plant and toad house
# tilesets take their own animation branch first, so their pages do not change.
PSWITCH_PAGE = 0x3E
PSWITCH_OWN_PAGES = (5, 7)


def pswitch_pages(tileset: int, pages) -> tuple:
    """The background pages the game shows while a P-switch is running, or the given ones if it keeps them."""
    return tuple(pages) if tileset in PSWITCH_OWN_PAGES else tuple(pages[:2]) + (PSWITCH_PAGE, PSWITCH_PAGE + 1)


def sweep(width: int, height: int, vertical: bool) -> list[tuple[int, int]]:
    """Player waypoints, in level pixels, that drag the camera over the whole map."""
    if vertical:
        return [(128, 48), (128, height - 48)]
    # Reaching the goal area can lock the camera, so the far end is visited last.
    left, right, end = 24, max(24, width - 320), width - 24
    return [(right, 368), (right, 208), (left, 208), (left, 48), (right, 48), (end, 48), (end, 368)]


def height_sweep(width: int, heights: list[int]) -> list[tuple[int, int]]:
    """A serpentine drag along each of these player heights in turn, the far end last and at every height.

    For sideways rooms with lava or another death below: the ordinary sweep drags Mario down into it, and a dead Mario moves
    no camera. One height alone (``--height``) shows only the rows that camera position has.
    """
    left, right, end = 24, max(24, width - 320), width - 24
    points = []
    for n, y in enumerate(heights):
        points += [(left, y), (right, y)] if n % 2 == 0 else [(right, y), (left, y)]
    if len(heights) % 2 == 0:
        points.append((right, heights[-1]))
    return points + [(end, y) for y in reversed(heights)]


def watch_address(name: str, labels: dict) -> int:
    """A watched byte: a reference label (Horz_Scroll) or a number (0xFD)."""
    return int(name, 0) if name[0].isdigit() else labels[name]


def empty_object_list(prg: bytes) -> int:
    """CPU address in the object bank of a flag byte followed by the list terminator."""
    bank = prg[6 * BANK:7 * BANK]
    at = bank.find(b"\x01\xff")
    if at < 0:
        raise ValueError("No empty object list found")
    return 0xC000 + at


def grid_from_tile_mem(memory: bytes, vertical: bool, rows: int, columns: int, bases) -> list[list[int]]:
    if vertical:
        return [[memory[base - 0x6000 + row * 16 + col] for col in range(16)]
                for base in bases for row in range(level_build.VERTICAL_ROWS)]
    return [[memory[(col // 16) * level_build.SCREEN_BYTES + row * 16 + col % 16] for col in range(columns)]
            for row in range(rows)]


def compare_grids(built: list, native: list, skip) -> dict:
    """Cells that differ, leaving out the cells known to depend on the random seed."""
    skip = {tuple(cell) for cell in skip}
    differing = [(x, y, a, b) for y, (row, other) in enumerate(zip(built, native))
                 for x, (a, b) in enumerate(zip(row, other)) if a != b and (x, y) not in skip]
    return {"cells": sum(map(len, built)) - len(skip), "differing": len(differing),
            "examples": [list(item) for item in differing[:8]]}


def capture(exe: Path, rom: Path, folder: Path, settings: dict) -> None:
    folder.mkdir(parents=True)
    env = dict(os.environ, SM_DIR=str(folder), **{k: str(v) for k, v in settings.items()})
    command = [str(exe), "--testRunner", "--timeout=180", "--doNotSaveSettings",
               str(HERE / "capture_level.lua"), str(rom)]
    result = subprocess.run(command, env=env, cwd=str(exe.parent), capture_output=True, timeout=240,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    done = folder / "done.txt"
    if result.returncode or not done.is_file() or not done.read_text().startswith("path complete"):
        state = done.read_text().strip() if done.is_file() else "no result"
        raise RuntimeError(f"emulator exit {result.returncode}: {state}")


def compare_frames(variants: list[Image.Image], folder: Path, initial: list, read_grid,
                   vertical: bool = False, exclude: frozenset = frozenset()) -> dict:
    """Compare every usable capture of one level.

    Each capture carries the tile memory of that moment. Cells the player has since changed are
    left out. A capture is not used at all if the game has moved on to another area, if its camera
    is past the right end of the map (airships have no scroll lock without their controller), or if
    its vertical scroll is past the 240-line nametable, where the screen does not show map rows.
    """
    totals = dict.fromkeys(("pixels_outside_sprites", "equal_outside_sprites", "inner_pixels", "inner_equal"), 0)
    frames, split_frames, poor, covered = 0, 0, [], set()
    skipped = {"left_the_level": 0, "past_the_map_end": 0, "scroll_outside_nametable": 0}
    last_x = max(0, variants[0].size[0] - frame_match.WIDTH)
    cells = len(initial) * len(initial[0])
    altered: set = set()
    with (folder / "frames.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            name = row["capture"]
            now = read_grid((folder / f"{name}_mem.bin").read_bytes())
            changed = {(cx, cy) for cy, (one, two) in enumerate(zip(initial, now))
                       for cx, (a, b) in enumerate(zip(one, two)) if a != b}
            if len(changed) > cells // 5:
                skipped["left_the_level"] += 1
                continue
            scroll_x, scroll_y = int(row["scroll_x"]), int(row["scroll_y"])
            if scroll_x > last_x + 4:
                skipped["past_the_map_end"] += 1
                continue
            if scroll_y & 0xFF > 239:
                skipped["scroll_outside_nametable"] += 1
                continue
            altered |= changed
            frame = {"data": (folder / f"{name}_screen_rgb.bin").read_bytes(),
                     "oam": (folder / f"{name}_oam.bin").read_bytes()}
            y = (scroll_y >> 8) * 240 + (scroll_y & 0xFF)
            pinned = PARTITION if int(row["raster"]) == RASTER_PARTITION and not vertical else None
            split_frames += pinned is not None
            result, ox, oy, variant = frame_match.match_near(
                variants, frame, scroll_x, y, skip_cells=changed | exclude, pinned=pinned)
            frames += 1
            for key in totals:
                totals[key] += result[key]
            covered.update((cx, cy) for cx in range((ox + 16) // 16, min((ox + 240) // 16, len(initial[0])))
                           for cy in range(max(oy // 16, 0), min((oy + 192) // 16, len(initial)))
                           if (cx, cy) not in changed)
            if result["inner_equal"] < result["inner_pixels"]:
                poor.append({"capture": name, "x": ox, "y": oy, "variant": variant,
                             "differing": result["inner_pixels"] - result["inner_equal"]})
    return {"frames": frames, "split_screen_frames": split_frames, "frames_not_used": skipped, **totals, "frames_with_differences": len(poor),
            "worst_frames": sorted(poor, key=lambda p: -p["differing"])[:5],
            "cells_changed": len(altered), "cells_seen": len(covered), "cells_total": cells}


class Checker:
    """Everything one worker needs to check maps."""

    def __init__(self, rom_path: Path, work: Path, files: dict, exe: Path, rgb_profile: Path, hold: str = "", height: int = 0,
                 watch: tuple[str, ...] = (), heights: tuple[int, ...] = (), no_drag: int = 0, camera_cap: int = 0,
                 pswitch: int = 0):
        self.pswitch = pswitch
        self.hold, self.height, self.watch = hold, height, watch
        self.heights, self.no_drag, self.camera_cap = heights, no_drag, camera_cap
        self.rom = load_rom(rom_path)
        if self.rom.metadata.rom_sha256 != inventory.ROM_SHA256:
            raise ValueError("Unverified ROM: expected SMB3 US PRG1 / Revision A")
        self.assembly = refasm.assemble(files)
        if refasm.compare(self.assembly, self.rom.prg)["mismatched_bytes"]:
            raise ValueError("Reference does not match this ROM")
        records = inventory.partition(self.assembly, self.rom.prg)
        self.context = dec.Context(self.rom, self.assembly, records, inventory.chr_records(self.rom), work,
                                   dec.load_profile(rgb_profile))
        self.renderer = level_build.Renderer(self.context, dec.palettes(self.context))
        self.work, self.exe = work, exe

    def one(self, path: Path) -> dict:
        rom, assembly, context, renderer = self.rom, self.assembly, self.context, self.renderer
        labels = {**assembly.constants, **assembly.labels}
        anim = context.at("PT2_Anim")
        low, high = context.at("Tile_Mem_AddrVL"), context.at("Tile_Mem_AddrVH")
        level = json.loads(path.read_text("utf-8"))
        offset, tileset = level["prg_offset"], level["tileset"]
        ident = path.stem
        entry = {"map": ident, "name": level["name"], "tileset": tileset, "vertical": level["vertical"]}
        grid = level["tiles"]
        columns, rows = len(grid[0]), len(grid)
        folder = self.work / ident
        settings = {"SM_LAYOUT": 0xA000 + offset % BANK, "SM_OBJECTS": empty_object_list(rom.prg),
                    "SM_TILESET": tileset, "SM_WORLD": max((level["world"] or 1) - 1, 0),
                    "SM_HOOK": labels["PRG030_893F"], "SM_LOADER": labels["LevelLoad_ByTileset"],
                    "SM_RANDOM": labels["RandomN"], "SM_PSWITCH": labels["Level_PSwitchCnt"],
                    "SM_RASTER": labels["Raster_Effect"], "SM_SPEED": SPEED, "SM_EVERY": EVERY,
                    "SM_PATH": ";".join(f"{x},{y}" for x, y in sweep(columns * 16, rows * 16, level["vertical"]))}
        if self.height and not level["vertical"]:      # keep the whole drag above the lava
            settings["SM_PATH"] = ";".join(f"{x},{self.height}" for x, _ in sweep(columns * 16, rows * 16, False))
        if self.heights and not level["vertical"]:
            settings["SM_PATH"] = ";".join(f"{x},{y}" for x, y in height_sweep(columns * 16, list(self.heights)))
        if self.no_drag:                                # the level's own code moves Mario: no position writes
            settings["SM_IDLE"] = self.no_drag
        if self.camera_cap:
            settings.update(SM_CAMERA_CAP=self.camera_cap, SM_VSCROLL=labels["Vert_Scroll"])
        if self.hold:
            settings["SM_HOLD"] = self.hold
        if self.pswitch:
            settings["SM_PSWITCH_AT"] = self.pswitch
        if self.watch:                                  # per-frame log of these bytes (watch.csv), for diagnosis
            settings["SM_WATCH"] = ",".join(str(watch_address(name, labels)) for name in self.watch)
        try:
            capture(self.exe, self.work / "replay.nes", folder, settings)
            memory = (folder / "tile_mem.bin").read_bytes()
            if len(memory) != TILE_MEM:
                raise RuntimeError("short tile memory dump")
            screens = rows // level_build.VERTICAL_ROWS if level["vertical"] else 0
            bases = [rom.prg[low + s] | rom.prg[high + s] << 8 for s in range(screens)]
            native = grid_from_tile_mem(memory, level["vertical"], rows, columns, bases)
            seed = bytes.fromhex((folder / "seed.txt").read_text())
            same = level_build.run_loader(rom.prg, assembly, offset, tileset, settings["SM_WORLD"], seed)
            random_values = set()
            for other in (same, *(level_build.run_loader(rom.prg, assembly, offset, tileset, settings["SM_WORLD"], s)
                                  for s in level_build.SEEDS)):
                random_values.update(other["grid"][cy][cx] for cx, cy in level["random_cell_positions"])
            entry["tile_memory"] = compare_grids(same["grid"], native, [])
            entry["tile_memory"]["unexplained"] = sum(
                a != b and not (a in random_values and b in random_values)
                for one, two in zip(same["grid"], native) for a, b in zip(one, two))
            entry["cells_differing_from_built_map"] = compare_grids(
                grid, native, level["random_cell_positions"])["differing"]
            # Draw from the game's own cells so that random ones do not count against the renderer.
            shown = dict(level, grid=native)
            first = renderer.pages(shown, tileset)
            # Animated blocks swap the second background half. Most levels use the PT2_Anim pages;
            # airships and tanks cycle the four page pairs that follow their own base page.
            halves = dict.fromkeys([first[2], *(rom.prg[anim + i] for i in range(4)),
                                    *(first[2] + step for step in (2, 4, 6))])
            variants = [renderer.image(shown, tileset, first[:2] + (page, page + 1)) for page in halves]

            def read_grid(data):
                return grid_from_tile_mem(data, level["vertical"], rows, columns, bases)

            if not self.pswitch:
                entry["frames"] = compare_frames(variants, folder, native, read_grid, level["vertical"])
            else:
                switched = variants if tileset in PSWITCH_OWN_PAGES else [
                    renderer.image(shown, tileset, pswitch_pages(tileset, first))]
                entry["frames"] = compare_frames(switched, folder, native, read_grid, level["vertical"])
                # The same frames against the pages of a level with no switch running: if these also matched, the
                # capture would say nothing about the switched graphics.
                control = compare_frames(variants, folder, native, read_grid, level["vertical"])
                entry["pswitch"] = {"timer_held_from_frame": self.pswitch, "pages_change": tileset not in PSWITCH_OWN_PAGES,
                                    "normal_pages_differing_pixels": control["inner_pixels"] - control["inner_equal"]}
        except (OSError, RuntimeError, KeyError, IndexError, subprocess.SubprocessError) as exc:
            entry["error"] = str(exc)
        return entry


_worker: Checker | None = None


def _start(*args):
    global _worker
    _worker = Checker(*args)


def _one(path: Path) -> dict:
    return _worker.one(path)


def check(rom_path: Path, levels: Path, work: Path, report: Path, files: dict, exe: Path,
          rgb_profile: Path, only: list[str], jobs: int = 1, hold: str = "", height: int = 0,
          watch: tuple[str, ...] = (), heights: tuple[int, ...] = (), no_drag: int = 0, camera_cap: int = 0,
          pswitch: int = 0) -> dict:
    for target in (work, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    rom = load_rom(rom_path)
    paths = [p for p in sorted(levels.glob("world*/*.json"))
             if not only or json.loads(p.read_text("utf-8"))["name"] in only]
    if not paths:
        raise ValueError("No level maps to check")
    work.mkdir(parents=True)
    (work / "replay.nes").write_bytes(rom.image)
    results = []
    with ProcessPoolExecutor(max_workers=jobs, initializer=_start,
                             initargs=(rom_path, work, files, exe, rgb_profile, hold, height, watch, heights, no_drag, camera_cap,
                                       pswitch)) as pool:
        for entry in pool.map(_one, paths):
            results.append(entry)
            print(json.dumps({k: entry[k] for k in ("map", "error") if k in entry}
                             | ({"cells": entry["tile_memory"]["unexplained"],
                                 "pixels": entry["frames"]["inner_pixels"] - entry["frames"]["inner_equal"]}
                                if "frames" in entry else {})), flush=True)

    done = [r for r in results if "frames" in r]

    def total(section, key):
        return sum(r[section][key] for r in done)

    summary = {
        "schema": 1,
        "rom_sha256": rom.metadata.rom_sha256,
        "tool_git_commit": inventory.tool_commit(),
        "emulator_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "rgb_profile_sha256": hashlib.sha256(rgb_profile.read_bytes()).hexdigest(),
        "method": "level forced at load time with an empty object list; player moved by script"
        + (f"; P-switch timer held at $80 from frame {pswitch} after the load" if pswitch else ""),
        "maps_checked": len(results), "maps_captured": len(done),
        "maps_with_identical_tile_memory": sum(not r["tile_memory"]["unexplained"] for r in done),
        "maps_with_identical_pixels": sum(
            r["frames"]["inner_pixels"] == r["frames"]["inner_equal"] > 0 for r in done),
        "maps_without_compared_frames": [r["map"] for r in done if not r["frames"]["inner_pixels"]],
        "tile_cells_compared": total("tile_memory", "cells"),
        "tile_cells_differing_random_decoration": total("tile_memory", "differing")
        - total("tile_memory", "unexplained"),
        "tile_cells_differing_unexplained": total("tile_memory", "unexplained"),
        "cells_changed_by_the_player": total("frames", "cells_changed"),
        "frames": total("frames", "frames"),
        "split_screen_frames": total("frames", "split_screen_frames"),
        "frames_not_used": {key: sum(r["frames"]["frames_not_used"][key] for r in done)
                            for key in ("left_the_level", "past_the_map_end", "scroll_outside_nametable")},
        "pixels_compared_columns_16_to_239_outside_sprites": total("frames", "inner_pixels"),
        "pixels_equal_columns_16_to_239_outside_sprites": total("frames", "inner_equal"),
        "pixels_compared_columns_8_to_255_outside_sprites": total("frames", "pixels_outside_sprites"),
        "pixels_equal_columns_8_to_255_outside_sprites": total("frames", "equal_outside_sprites"),
        "map_cells_seen_in_frames": total("frames", "cells_seen"),
        "map_cells_total": total("frames", "cells_total"),
        "maps": results,
    }
    report.mkdir(parents=True)
    (report / "native_check.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="levels folder written by spritemine.level_build")
    p.add_argument("work", type=Path, help="New private directory for captures")
    p.add_argument("report", type=Path, help="New private directory for native_check.json")
    p.add_argument("--mesen", type=Path, required=True,
                   help="Mesen.exe with a settings.json beside it that allows script file access")
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--hold", default="", metavar="X,Y",
                   help="Keep Mario at this pixel until the drag starts, for rooms that drop him into lava on load")
    p.add_argument("--height", type=int, default=0, metavar="Y",
                   help="Drag sideways levels at this one height only, for rooms with lava below")
    p.add_argument("--heights", type=int, nargs="+", default=[], metavar="Y",
                   help="Drag sideways levels at each of these heights in turn, for tall rooms with lava below")
    p.add_argument("--no-drag", type=int, default=0, metavar="FRAMES",
                   help="Write no position: let the level move Mario itself (airship intros) and capture for FRAMES frames")
    p.add_argument("--camera-cap", type=int, default=0, metavar="Y",
                   help="Keep the camera height at or below Y (camera position write; the game itself does not do this)")
    p.add_argument("--watch", nargs="+", default=[], metavar="LABEL",
                   help="Log these bytes (reference labels or addresses) every frame into each capture's watch.csv")
    p.add_argument("--pswitch", type=int, default=0, metavar="FRAMES",
                   help="Hold the P-switch timer from this many frames after the load (timer write only) and compare the "
                   "frames with the pages the game shows while a switch runs")
    p.add_argument("--only", nargs="+", default=[], help="Level names to check; default is all")
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                   help="Emulators to run at once")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = check(a.rom, a.levels, a.work.resolve(), a.report, files, a.mesen.resolve(strict=True),
                        a.rgb_profile, a.only, a.jobs, a.hold, a.height, tuple(a.watch),
                        tuple(a.heights), a.no_drag, a.camera_cap, a.pswitch)
    except (OSError, ValueError, RuntimeError, KeyError, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(f"native_check: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in summary.items() if k != "maps"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
