"""Composed enemy loops for every level: walkers patrol their platform, plants repeat a closed cycle (see docs/ENEMY_LOOPS.md).

Runs each walker and plant entry of a decoded level on the 6502 core (the same one-enemy recording as the enemy panoramas,
``asset_enemies.life``), renders the recorded poses from the game's sprite RAM and CHR, composes the loops
(``spritemine.enemy_loops``) and writes one bridge bundle folder per level:

    <out>/bundles/level_composed_<id>.pic0/{bundle.json, frames/0000.png, scene/scene.json, scene/data/*}
    <out>/reports/<level>.json, <out>/summary.json

Labels: terrain decoded; poses and walking speed measured from the game's own routines; paths and loop lengths authored.
Never modifies the ROM or the library; refuses to write into an existing folder.

    python enemy_loops_run.py ROM LEVELS_DIR LIBRARY OUT --rgb-profile FILE (--reference-dir DIR | --fetch-reference) [--level NAME ...] [--jobs 4]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ("m4_levels", "m4_sprites")] + [str(HERE), str(HERE.parents[1] / "src")]

from PIL import Image  # noqa: E402

from spritemine import animbundle, cpu6502, enemy_loops as el, inventory  # noqa: E402
el_pick = el.object_list_for
from spritemine.terrain_motion import Terrain  # noqa: E402


# Liquid tile ids by tileset, from the disassembly's TILEn_WATER / TILE2_LAVA constants; "all": the whole room is water (underwater tileset)
LIQUID_TILES = {1: {0xD8, 0xD9, 0xDB, 0xDC, 0xDD, 0xDE}, 4: {0xD8, 0xD9, 0xDB, 0xDC, 0xDD, 0xDE},
                3: {0xC2, 0xC3}, 2: {0x94, 0x95}, 6: "all"}


def _terrain(level, prg, offsets):
    """The decoded grid as a floor model (None for tilesets without a validated threshold table)."""
    import creative_panorama as cp
    if not cp.ATTR_LABELS[level["tileset"]]:
        return None
    return cp.terrain_model(level["tiles"], level["tileset"], prg, offsets)


def _render_cache(worker, palette, rgb):
    """render(f) -> (RGBA image, offset) of everything drawn that frame, relative to the object; ``split(f)`` ->
    ((front image, offset), (behind image, offset)) with the sprites that carry the behind-background bit (0x20) apart."""
    import world11_playback as pb
    cache: dict = {}

    def pixels(f):
        rec = SimpleNamespace(oam=f["oam"], banks=f["banks"], palette=palette)
        won = pb.won_pixels(rec, worker.rom.chr, lambda r, i: True, False)
        return {(x + f["camera_x"] - f["x"], y + f["camera_y"] - f["y"]): v for (x, y), v in won.items()}

    def draw(pts):
        if not pts:
            return (None, (0, 0))
        x0, y0 = min(x for x, _ in pts), min(y for _, y in pts)
        im = Image.new("RGBA", (max(x for x, _ in pts) - x0 + 1, max(y for _, y in pts) - y0 + 1))
        px = im.load()
        for (x, y), (value, attr) in pts.items():
            c = palette[16 + 4 * (attr & 3) + value] & 0x3F
            px[x - x0, y - y0] = (*rgb[c * 3:c * 3 + 3], 255)
        return (im, (x0, y0))

    def key_of(f):
        return (bytes(f["oam"]), bytes(f["banks"]), f["camera_x"] - f["x"], f["camera_y"] - f["y"])

    def render(f):
        key = key_of(f)
        if key not in cache:
            cache[key] = draw(pixels(f))
        return cache[key]

    def split(f):
        key = ("split",) + key_of(f)
        if key not in cache:
            pts = pixels(f)
            cache[key] = (draw({k: v for k, v in pts.items() if not v[1] & 0x20}),
                          draw({k: v for k, v in pts.items() if v[1] & 0x20}))
        return cache[key]

    render.split = split
    return render


def _terrain_pages(rom, level, worker, scratch, files, rgb_profile, ae):
    """[(picture, duration_ms)] of the level's background animation pages (as terrain_anim_run draws them), or None when no
    picture differs."""
    import native_check
    from spritemine import terrain_anim
    checker = native_check.Checker(Path(rom), scratch, files, Path(sys.executable), Path(rgb_profile))
    offsets = worker.assembly.label_offsets
    shown = dict(level, grid=level["tiles"])
    pages0 = checker.renderer.pages(shown, level["tileset"])
    anim, ticks = ae.animation_pages(level["tileset"], pages0[2], [worker.rom.prg[offsets["PT2_Anim"] + i] for i in range(4)],
                                     ae.plant_pages(worker.rom.prg, offsets["PlantInfest_PatTablePerACnt"]))
    cache: dict = {}
    pictures = []
    for bank1 in anim:
        if bank1 not in cache:
            cache[bank1] = checker.renderer.image(shown, level["tileset"], (pages0[0], pages0[1], bank1 & 0x7E, (bank1 & 0x7E) + 1)).convert("RGBA")
        pictures.append(cache[bank1])
    if len({im.tobytes() for im in pictures}) < 2:
        return None
    out, spent = [], 0
    for n, im in enumerate(pictures):
        end = el.ms((n + 1) * ticks)
        out.append((im, end - spent))
        spent = end
    return out


def compose_one(args) -> dict:
    """Compose one level in this process (own emulator worker). Returns its summary row."""
    rom, level_path, library, out, rgb_profile, reference_dir, fetch, frames_dir = args
    import asset_enemies as ae
    import asset_rebuild as ar
    import sprite_run
    started = time.time()
    level = json.loads(Path(level_path).read_text("utf-8"))
    name = level["name"]
    row = {"level": name, "level_file": str(level_path)}
    try:
        files = inventory.read_reference_dir(Path(reference_dir)) if reference_dir else inventory.fetch_reference()
        scratch = Path(tempfile.mkdtemp(prefix="enemyloops-"))
        worker = sprite_run.Worker(Path(rom), scratch, files, Path(sys.executable), Path(rgb_profile))
        labels = {**worker.assembly.constants, **worker.assembly.labels}
        rgb = Path(rgb_profile).read_bytes()
        width = len(level["tiles"][0]) * 16
        height = len(level["tiles"]) * 16 if level["vertical"] else 0
        if not level["object_lists"]:
            row.update(status="no object list")
            return row
        entries = el_pick(level)["objects"]
        wanted = [n for n, e in enumerate(entries) if el.is_walker(e["name"]) or el.is_plant(e["name"])]
        dumped: dict = {}
        if frames_dir:
            dump = Path(frames_dir) / f"{name}.pkl.gz"
            if dump.exists():
                import gzip
                import pickle
                with gzip.open(dump, "rb") as fh:
                    dumped = {e["entry"]: e for e in pickle.load(fh)["entries"]}
        from spritemine import composed_families as cf
        others = [n for n, e in enumerate(entries) if n in dumped and n not in wanted and cf.classify(e["name"])[1] is None]
        row["entries"] = len(entries)
        if not wanted and not others:
            row.update(status="no walkers or plants" if not frames_dir else "nothing to compose")
            return row

        def make_game():
            return ar.Rebuild(worker.rom.prg, worker.assembly, level, el_pick(level)["prg_offset"], 0, b"\0" * 8)

        palette = make_game().palette
        render = _render_cache(worker, palette, rgb)
        items = []
        for n in range(len(entries)):
            e = entries[n]
            if n not in wanted and n not in others:
                items.append({"entry": n, "name": e["name"], "frames": []})
                continue
            if n in others:
                inst = {"frames": dumped[n]["frames"], "spawn": dumped[n]["start"][0],
                        "authored": (f"authored: Mario's height for this recording is {dumped[n]['mario_y']} (96 px above the floor), "
                                     "so the Boo hovers in the room instead of sitting in the floor") if dumped[n].get("mario_y") else None}
            else:
                inst = ae.life_any_camera(make_game, e, width, labels, True, height=height)
            frames = []
            split_art = el.is_plant(e["name"]) or (n in others and any(
                f_["oam"][4 * k + 2] & 0x20 for f_ in inst["frames"] for k in range(64) if f_["oam"][4 * k] < 0xEF))
            for f in (inst["frames"] if inst else []):
                image, offset = render(f)
                row_ = {"x": f["x"], "y": f["y"], "image": image, "offset": offset}
                if split_art:
                    (row_["front"], row_["front_offset"]), (row_["behind"], row_["behind_offset"]) = render.split(f)
                frames.append(row_)
            items.append({"entry": n, "name": e["name"], "frames": frames, **({"spawn": inst["spawn"], "authored": inst["authored"]} if inst and "spawn" in inst else {})})
        terrain = _terrain(level, worker.rom.prg, worker.assembly.label_offsets)
        pages = _terrain_pages(rom, level, worker, scratch, files, rgb_profile, ae)
        catalog_row = _terrain_row(Path(library), name, level["tileset"])
        cat_path, catalog = animbundle._load_catalog(Path(library))
        ref = animbundle._picture_files(catalog_row, "terrain")[0]
        terrain_png = animbundle._checked(Path(library), ref["path"], ref["sha256"])
        background = Image.open(io.BytesIO(terrain_png)).convert("RGBA")
        backdrop = tuple(rgb[(palette[0] & 0x3F) * 3:(palette[0] & 0x3F) * 3 + 3])
        world = None
        if frames_dir:
            grid = level["tiles"]
            world = {"terrain": terrain, "width": width, "columns": len(grid[0]), "rows": len(grid),
                     "liquid": cf.liquid_cells(grid, level["tileset"], LIQUID_TILES)}
        spec, data, report = el.compose_level(name, items, terrain, width, background, backdrop=backdrop, terrain_pages=pages, world=world)
        el.run_seam_tests(spec, report)
        out = Path(out)
        source = {"tool": "spritemine", "tool_commit": catalog_row["provenance"].get("builder_commit"), "exporter": "spritemine.enemy_loops/1",
                  "game": animbundle.GAME, "edition": animbundle.EDITION, "rom_sha256": catalog["rom_sha256"],
                  "catalog_entry": catalog_row["id"].replace("terrain", "composed"), "stage": "levels", "part": "composed",
                  "source_file": ref["path"], "library_catalog_sha256": animbundle._sha256(cat_path.read_bytes())}
        if spec["entities"]:
            el.write_composed_bundle(out / "bundles" / f"{animbundle.slug(source['catalog_entry'])}.pic0", name, spec, data, terrain_png, source)
        report["summary"]["seconds"] = round(time.time() - started, 1)
        (out / "reports").mkdir(parents=True, exist_ok=True)
        (out / "reports" / f"{name}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        row.update(status="composed" if spec["entities"] else "nothing composable", **report["summary"])
        row["skipped_reasons"] = dict(_count(r["reason"] for r in report["entries"] if r.get("verdict") in ("skipped", "standing")))
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, IndexError, ZeroDivisionError, cpu6502.CpuError) as exc:
        row.update(status="error", error=f"{type(exc).__name__}: {exc}")
    return row


def _count(items):
    out: dict = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out.items()


def _terrain_row(library: Path, name: str, tileset: int) -> dict:
    cat_path, catalog = animbundle._load_catalog(library)
    rows = [r for r in catalog["entries"] if r.get("kind") == "terrain-map" and r.get("name") == name]
    exact = [r for r in rows if r.get("meta", {}).get("tileset") == tileset]
    if not (exact or rows):
        raise ValueError(f"no terrain picture for {name} in the library")
    return (exact or rows)[0]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="Decoded levels folder (world*/NAME.json)")
    p.add_argument("library", type=Path, help="Unified library folder (catalog.json)")
    p.add_argument("out", type=Path, help="New folder; refused when it exists")
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--level", action="append", help="Only this level name (repeatable)")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--frames", type=Path, help="Folder of <level>.pkl.gz loop dumps (asset_enemies.py --dump-frames): also composes "
                                                   "the hoppers, fliers, swimmers and platforms")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--reference-dir", type=Path)
    src.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    if a.out.exists():
        print(f"enemy_loops_run: refusing to write into the existing folder {a.out}", file=sys.stderr)
        return 2
    paths = sorted(a.levels.glob("world*/*.json"))
    if a.level:
        paths = [q for q in paths if json.loads(q.read_text("utf-8"))["name"] in set(a.level)]
    if not paths:
        print("enemy_loops_run: no level matches", file=sys.stderr)
        return 2
    a.out.mkdir(parents=True)
    jobs = [(a.rom, q, a.library, a.out, a.rgb_profile, a.reference_dir, a.fetch_reference, a.frames) for q in paths]
    rows = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        for n, row in enumerate(pool.map(compose_one, jobs), 1):
            rows.append(row)
            print(f"[{n}/{len(jobs)}] {row['level']}: {row['status']}" + (f" {row.get('error')}" if row.get("error") else ""), flush=True)
    total = {k: sum(r.get(k, 0) for r in rows) for k in ("patrols", "plants", "cycles", "strides", "standing", "skipped", "seam_passed", "seam_failed")}
    reasons: dict = {}
    for r in rows:
        for k, v in r.get("skipped_reasons", {}).items():
            reasons[k] = reasons.get(k, 0) + v
    summary = {"levels": len(rows), "composed": sum(r["status"] == "composed" for r in rows),
               "no_walkers_or_plants": sum(r["status"] == "no walkers or plants" for r in rows),
               "no_object_list": sum(r["status"] == "no object list" for r in rows),
               "nothing_composable": sum(r["status"] == "nothing composable" for r in rows),
               "errors": [r for r in rows if r["status"] == "error"], "totals": total, "skipped_or_standing_reasons": reasons, "rows": rows}
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
