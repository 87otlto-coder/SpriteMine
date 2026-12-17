"""Reconstruct SMB3 level tile maps by running the ROM's own level loader.

The loader and its per-tileset generators execute on a small CPU core
(``cpu6502``) against the user's verified ROM, so no construction command is
re-implemented here. Cells that depend on the random number generator are found
by comparing runs with different seeds. Object lists are drawn as labelled
boxes: they are decoded placements, not sprites. Outputs are private.

    python -m spritemine.level_build ROM OUTPUT_DIR REPORT_DIR --fetch-reference --rgb-profile P
"""
from __future__ import annotations

import argparse
import html
import json
import sys
import tarfile
from collections import Counter
from pathlib import Path

from PIL import ImageDraw

from . import cpu6502, frame_match, inventory, refasm
from . import inventory_decode as dec
from .rom import load_rom

SCREEN_BYTES = 0x1B0          # horizontal screen: 16 columns x 27 rows
ROWS, VERTICAL_ROWS = 27, 15
SEEDS = (b"\x00" * 8, b"\x88\x31\x5a\xc3\x17\xe9\x42\x7d", b"\x13\xf0\x2b\x9e\x64\x05\xbd\xa1")


def run_loader(prg: bytes, assembly: refasm.Assembly, offset: int, tileset: int, world: int,
               seed: bytes, keep: list | None = None) -> dict:
    """Execute ``LevelLoad_ByTileset`` for the layout at ``offset`` and read back tile memory."""
    labels = {**assembly.constants, **assembly.labels}
    machine = cpu6502.Machine(prg)
    if keep is not None:
        keep.append(machine)            # lets a caller carry on from the loaded state (asset_rebuild.py)

    def poke(name: str, value: int, index: int = 0):
        machine.write(labels[name] + index, value)

    def peek(name: str) -> int:
        return machine.read(labels[name])

    a000 = prg[assembly.label_offsets["PAGE_A000_ByTileset"] + tileset]
    c000 = prg[assembly.label_offsets["PAGE_C000_ByTileset"] + tileset]
    if offset // cpu6502.BANK == a000:
        address = 0xA000 + offset % cpu6502.BANK
    elif offset // cpu6502.BANK == c000:        # e.g. 2P Vs and bonus-game layouts sit in the C000 page
        address = 0xC000 + offset % cpu6502.BANK
    else:
        raise cpu6502.CpuError(f"Layout is not in the bank of tileset {tileset}")
    poke("Level_Tileset", tileset)
    poke("World_Num", world)
    poke("Level_LayPtr_AddrL", address & 0xFF)
    poke("Level_LayPtr_AddrH", address >> 8)
    for i, value in enumerate(seed):
        poke("RandomN", value, i)
    machine.set_banks(a000, c000)
    poke("PAGE_A000", a000)
    poke("PAGE_C000", c000)
    steps = machine.call(labels["LevelLoad_ByTileset"])

    screens = peek("Level_Width") + 1
    vertical = bool(peek("Level_7Vertical"))
    memory = labels["Tile_Mem"]
    if vertical:
        low, high = assembly.label_offsets["Tile_Mem_AddrVL"], assembly.label_offsets["Tile_Mem_AddrVH"]
        bases = [prg[low + s] | prg[high + s] << 8 for s in range(screens)]
        grid = [[machine.read(base + row * 16 + col) for col in range(16)]
                for base in bases for row in range(VERTICAL_ROWS)]
    else:
        screens = min(screens, 15)  # tile memory holds fifteen horizontal screens
        grid = [[machine.read(memory + s * SCREEN_BYTES + row * 16 + col)
                 for s in range(screens) for col in range(16)] for row in range(ROWS)]
    return {"grid": grid, "vertical": vertical, "screens": screens, "instructions": steps,
            "interrupts": machine.breaks,
            "palette_row": peek("PalSel_Tile_Colors") & 7, "object_palette_row": peek("PalSel_Obj_Colors"),
            "bg_bank_index": peek("Level_BG_Page1_2")}


def build_level(prg, assembly, offset, tileset, world) -> dict:
    """Seed zero is the base map; other seeds reveal which cells are random."""
    runs = [run_loader(prg, assembly, offset, tileset, world, seed) for seed in SEEDS]
    base = runs[0]
    random_cells = set()
    for other in runs[1:]:
        if len(other["grid"]) != len(base["grid"]):
            raise cpu6502.CpuError("Map size depends on the random seed")
        for y, (row, row2) in enumerate(zip(base["grid"], other["grid"])):
            random_cells.update((x, y) for x, (a, b) in enumerate(zip(row, row2)) if a != b)
    # An all-zero seed never advances, so every random object lands on cell (0, 0).
    # Take that one cell from the other runs; the rest of the zero-seed map is free of them.
    if (0, 0) in random_cells:
        base["grid"][0][0] = runs[1]["grid"][0][0]
    base["random_cells"] = sorted(random_cells)
    return base


class Renderer:
    def __init__(self, context: dec.Context, palette_sets: dict):
        self.c, self.sets = context, palette_sets
        self.layouts = {}
        for record in context.of_class("metatile_layout"):
            for part in record["name"].split("_TS")[1:]:
                self.layouts[int(part.split("_")[0])] = record["prg_offset"]

    def pages(self, level: dict, tileset: int) -> tuple:
        return dec.bg_pages(self.c, level["bg_bank_index"] or tileset)

    def image(self, level: dict, tileset: int, pages: tuple | None = None, palette: list | None = None):
        start = self.layouts[tileset]
        row = level["palette_row"]
        width = len(level["grid"][0])
        return dec.tile_sheet(self.c.chr, pages or self.pages(level, tileset), self.c.prg[start:start + 1024],
                              [t for line in level["grid"] for t in line], width,
                              palette if palette is not None else self.sets[tileset][row * 16:row * 16 + 16],
                              self.c.profile)


def overlay(image, objects: list[dict]):
    """Mark decoded object placements; these are positions, not sprite art."""
    marked = image.copy()
    draw = ImageDraw.Draw(marked)
    outside = 0
    for item in objects:
        x, y = item["x"] * 16, item["y"] * 16
        if x >= marked.width or y >= marked.height:
            outside += 1
            continue
        draw.rectangle((x, y, x + 15, y + 15), outline=(255, 0, 0))
        draw.text((x + 2, y + 3), f"{item['id']:02X}", fill=(0, 0, 0))
    return marked, outside


def index_page(levels: list[dict]) -> str:
    parts = ['<!doctype html><meta charset="utf-8"><title>SMB3 reconstructed levels (private)</title>'
             "<style>body{background:#181b20;color:#eee;font:14px system-ui;margin:20px}"
             "figure{margin:0 0 20px;overflow-x:auto}img{image-rendering:pixelated;display:block}"
             "a{color:#9dd8ff}</style><h1>Reconstructed level maps (private)</h1>"
             "<p>Terrain from the ROM's own loader. Red boxes are decoded object ids, not sprites. "
             "Only levels listed in the coverage report as compared were checked against captured frames.</p>"]
    for world in sorted({entry["world"] for entry in levels}, key=lambda w: w or 0):
        parts.append(f"<h2>World {world}</h2>" if world else "<h2>World not known</h2>")
        for e in [e for e in levels if e["world"] == world]:
            links = f'<a href="{e["image"]}">map</a> · <a href="{e["data"]}">data</a>'
            if e.get("objects_image"):
                links += f' · <a href="{e["objects_image"]}">objects</a>'
            parts.append(f'<figure><figcaption>{html.escape(e["name"])} · tileset {e["tileset"]} · '
                         f'{e["screens"]} screens{" vertical" if e["vertical"] else ""} · {links}</figcaption>'
                         f'<img loading="lazy" src="{e["image"]}" alt="{html.escape(e["name"])}"></figure>')
    return "".join(parts)


def build(rom_path: Path, output: Path, report_dir: Path, files: dict, *, rgb_profile: Path,
          native_frames: tuple[Path, ...] = (), native_level: str = "W101L",
          require_pinned: str | None = None) -> dict:
    for target in (output, report_dir):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    rom = load_rom(rom_path)
    if rom.metadata.rom_sha256 != inventory.ROM_SHA256:
        raise ValueError("Unverified ROM: expected SMB3 US PRG1 / Revision A")
    digest = inventory.reference_digest(files)
    if require_pinned and digest != require_pinned:
        raise ValueError("Reference text does not match the pinned disassembly")
    assembly = refasm.assemble(files)
    check = refasm.compare(assembly, rom.prg)
    if check["mismatched_bytes"] or check["unevaluated_bytes"]:
        raise ValueError(f"Reference does not match this ROM: {check}")
    records = inventory.partition(assembly, rom.prg)
    profile = dec.load_profile(rgb_profile)
    output.mkdir(parents=True)
    context = dec.Context(rom, assembly, records, inventory.chr_records(rom), output, profile)
    sets = dec.palettes(context)
    dec.levels(context)
    renderer = Renderer(context, sets)
    object_names = {v: k for k, v in sorted(assembly.constants.items(), reverse=True)
                    if k.startswith("OBJ_") and 0 <= v <= 0xD6}

    built, failures, skipped = [], [], []
    native_target = None
    for record in sorted(context.of_class("level_layout"), key=lambda r: r["prg_offset"]):
        offset = record["prg_offset"]
        label = record["name"]
        tilesets = record.get("tilesets_used")
        if not tilesets:
            skipped.append({"name": label, "prg_offset": offset, "reason": "no pointer table reaches it"})
            continue
        worlds = sorted(record.get("worlds", []))
        for tileset in tilesets:
            ident = f"{label}_{offset:05x}_ts{tileset}"
            try:
                level = build_level(rom.prg, assembly, offset, tileset, (worlds[0] - 1) if worlds else 0)
                image = renderer.image(level, tileset)
            except (cpu6502.CpuError, KeyError, IndexError) as exc:
                failures.append({"name": label, "prg_offset": offset, "tileset": tileset, "error": str(exc)})
                continue
            world = worlds[0] if worlds else None
            folder = f"levels/world{world or 0}"
            entry = {"name": label, "world": world, "worlds": worlds, "tileset": tileset,
                     "prg_offset": offset, "screens": level["screens"], "vertical": level["vertical"],
                     "random_cells": len(level["random_cells"]), "interrupts": level["interrupts"], "image": context.save(f"{folder}/{ident}.png", image),
                     "object_lists": []}
            for listed in record.get("object_lists", []):
                size = context.starts[listed]["size"]
                try:
                    data = dec.object_list(rom.prg[listed:listed + size])
                except ValueError:
                    continue
                for item in data["objects"]:
                    item["name"] = object_names.get(item["id"])
                entry["object_lists"].append({"prg_offset": listed, **data})
            if entry["object_lists"] and not level["vertical"]:
                marked, outside = overlay(image, entry["object_lists"][0]["objects"])
                entry["objects_image"] = context.save(f"{folder}/{ident}_objects.png", marked)
                entry["objects_outside_map"] = outside
            entry["data"] = context.write_json(f"{folder}/{ident}.json", {
                **entry, "tiles": level["grid"], "random_cell_positions": level["random_cells"],
                "palette_row": level["palette_row"], "bg_bank_index": level["bg_bank_index"],
                "method": "ROM level loader executed on spritemine.cpu6502"})
            built.append(entry)
            if label == native_level and native_target is None:
                native_target = (level, tileset)

    native = None
    if native_frames:
        if native_target is None:
            raise ValueError(f"Level {native_level} was not built; cannot compare frames")
        level, tileset = native_target
        anim = context.at("PT2_Anim")
        first = renderer.pages(level, tileset)
        variants = [renderer.image(level, tileset, first[:2] + (rom.prg[anim + i], rom.prg[anim + i] + 1))
                    for i in range(4)]
        native = frame_match.compare_folders(variants, native_frames)

    (output / "index.html").write_text(index_page(built), encoding="utf-8")
    report = {
        "schema": 1,
        "rom_sha256": rom.metadata.rom_sha256,
        "reference_text_sha256": digest,
        "tool_git_commit": inventory.tool_commit(),
        "method": "ROM level loader executed on an emulated CPU; terrain only, objects listed not drawn",
        "level_layout_blocks": len(context.of_class("level_layout")),
        "blocks_reached_by_pointer_tables": len({e["prg_offset"] for e in built + failures}),
        "maps_built": len(built),
        "maps_failed": failures,
        "blocks_built": len({e["prg_offset"] for e in built}),
        "built_prg_offsets": sorted({e["prg_offset"] for e in built}),
        "blocks_not_attempted": len(skipped),
        "vertical_maps": sum(e["vertical"] for e in built),
        "maps_with_random_cells": sum(bool(e["random_cells"]) for e in built),
        "maps_by_tileset": dict(sorted(Counter(e["tileset"] for e in built).items())),
        "maps_by_world": dict(sorted(Counter(e["world"] or 0 for e in built).items())),
        "maps_relying_on_interrupt_model": [e["name"] for e in built if e["interrupts"]],
        "native_comparison": native or "not run",
        "compared_levels": [native_level] if native else [],
        "complete_coverage": False,
    }
    report_dir.mkdir(parents=True)
    (report_dir / "levels.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                            encoding="utf-8")
    (report_dir / "skipped.json").write_text(json.dumps(skipped, indent=1) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("output", type=Path, help="New private directory for level maps")
    p.add_argument("report", type=Path, help="New private directory for levels.json")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--native-frames", type=Path, nargs="+", default=[],
                   help="Folders of MesenCE *screen_rgb.bin captures of the level named by --native-level")
    p.add_argument("--native-level", default="W101L")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        report = build(a.rom, a.output, a.report, files, rgb_profile=a.rgb_profile,
                       native_frames=tuple(a.native_frames), native_level=a.native_level,
                       require_pinned=inventory.REF_TEXT_SHA256)
    except (OSError, ValueError, RuntimeError, KeyError, tarfile.TarError) as exc:
        print(f"level_build: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
