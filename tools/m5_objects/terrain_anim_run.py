"""Animated terrain for every level: the level picture once per background animation page, as a bridge bundle with a scene.

For each decoded level the terrain is drawn (as ``level_build`` does: decoded tile grid, the level's CHR pages, its palette row)
once per step of the game's background animation page cycle (``asset_enemies.animation_pages``: 4 pages of 8 frames, 26 in the
plant levels, none in toad houses) and written as ``bundles/<slug>.pic0`` (animbundle/1, part ``terrain-animated``, label
``rendered``) with ``scene/scene.json`` for the bridge. The library's still picture must equal one of the pages (checked and reported).
Levels where no picture differs get no bundle. Needs no emulator and does not read or change the library.

    python tools/m5_objects/terrain_anim_run.py <rom zip> <levels dir> <library dir> <new output dir> --rgb-profile F (--reference-dir D | --fetch-reference)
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

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ("m4_levels", "m4_sprites")] + [str(HERE), str(HERE.parents[1] / "src")]

from PIL import Image  # noqa: E402

from spritemine import animbundle, enemy_loops, inventory, terrain_anim  # noqa: E402


def build_one(args) -> dict:
    rom, level_path, library, out, rgb_profile, reference_dir, fetch = args
    import asset_enemies as ae
    import native_check
    import sprite_run
    started = time.time()
    level = json.loads(Path(level_path).read_text("utf-8"))
    name = level["name"]
    row = {"level": name, "tileset": level["tileset"]}
    try:
        files = inventory.read_reference_dir(Path(reference_dir)) if reference_dir else inventory.fetch_reference()
        scratch = Path(tempfile.mkdtemp(prefix="terrainanim-"))
        checker = native_check.Checker(Path(rom), scratch, files, Path(sys.executable), Path(rgb_profile))
        worker = sprite_run.Worker(Path(rom), scratch, files, Path(sys.executable), Path(rgb_profile))
        offsets = worker.assembly.label_offsets
        shown = dict(level, grid=level["tiles"])            # the decoded grid the library still was drawn from
        pages0 = checker.renderer.pages(shown, level["tileset"])
        anim, ticks = ae.animation_pages(level["tileset"], pages0[2], [worker.rom.prg[offsets["PT2_Anim"] + i] for i in range(4)],
                                         ae.plant_pages(worker.rom.prg, offsets["PlantInfest_PatTablePerACnt"]))
        cache: dict = {}

        def page(bank1: int) -> Image.Image:
            if bank1 not in cache:
                cache[bank1] = checker.renderer.image(shown, level["tileset"], (pages0[0], pages0[1], bank1 & 0x7E, (bank1 & 0x7E) + 1)).convert("RGBA")
            return cache[bank1]

        pictures = [page(b) for b in anim]
        cat_path, catalog = animbundle._load_catalog(Path(library))
        rows = [r for r in catalog["entries"] if r.get("kind") == "terrain-map" and r.get("name") == name]
        catalog_row = next((r for r in rows if r.get("meta", {}).get("tileset") == level["tileset"]), rows[0] if rows else None)
        if catalog_row is None:
            raise ValueError(f"no terrain picture for {name} in the library")
        ref = animbundle._picture_files(catalog_row, "terrain")[0]
        still_png = animbundle._checked(Path(library), ref["path"], ref["sha256"])
        still = Image.open(io.BytesIO(still_png)).convert("RGBA")
        spec, data, report = terrain_anim.compose(name, pictures, ticks, still=still)
        report["pages"] = list(anim)
        if spec is not None:
            source = {"tool": "spritemine", "tool_commit": catalog_row["provenance"].get("builder_commit"), "exporter": "spritemine.terrain_anim/1",
                      "game": animbundle.GAME, "edition": animbundle.EDITION, "rom_sha256": catalog["rom_sha256"],
                      "catalog_entry": catalog_row["id"].replace("terrain", "terrain-animated"), "stage": "levels", "part": "terrain-animated",
                      "source_file": ref["path"], "library_catalog_sha256": animbundle._sha256(cat_path.read_bytes())}
            enemy_loops.write_composed_bundle(
                Path(out) / "bundles" / f"{animbundle.slug(source['catalog_entry'])}.pic0", name, spec, data, still_png, source, label="rendered",
                note=("Animated level terrain: the decoded tiles drawn with each of the game's background animation pages, in the game's "
                      "own order and timing. Objects and enemies are not shown. Rendered, not captured."))
        report["seconds"] = round(time.time() - started, 1)
        (Path(out) / "reports").mkdir(parents=True, exist_ok=True)
        (Path(out) / "reports" / f"{name}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        row.update(status="animated" if spec is not None else "no animated tiles", **{k: report[k] for k in ("steps", "distinct_pictures", "animated_cells", "cycle_ms")},
                   still_matches_a_page=report.get("still_matches_a_page"))
    except Exception as exc:                                  # one level must not stop the run; the row says what happened
        row.update(status="error", error=f"{type(exc).__name__}: {exc}")
    return row


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="Decoded levels folder (world*/NAME.json)")
    p.add_argument("library", type=Path, help="Unified library folder (catalog.json), read only")
    p.add_argument("out", type=Path, help="New folder; refused when it exists")
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--level", action="append", help="Only this level name (repeatable)")
    p.add_argument("--jobs", type=int, default=4)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--reference-dir", type=Path)
    src.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    if a.out.exists():
        print(f"terrain_anim_run: refusing to write into the existing folder {a.out}", file=sys.stderr)
        return 2
    paths = sorted(a.levels.glob("world*/*.json"))
    if a.level:
        paths = [q for q in paths if json.loads(q.read_text("utf-8"))["name"] in set(a.level)]
    if not paths:
        print("terrain_anim_run: no level matches", file=sys.stderr)
        return 2
    a.out.mkdir(parents=True)
    jobs = [(a.rom, q, a.library, a.out, a.rgb_profile, a.reference_dir, a.fetch_reference) for q in paths]
    rows = []
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, a.jobs)) as pool:
        for n, row in enumerate(pool.map(build_one, jobs), 1):
            rows.append(row)
            print(f"[{n}/{len(jobs)}] {row['level']}: {row['status']}" + (f" {row.get('error')}" if row.get("error") else ""), flush=True)
    summary = {"levels": len(rows), "animated": sum(r["status"] == "animated" for r in rows),
               "no_animated_tiles": sum(r["status"] == "no animated tiles" for r in rows), "errors": [r for r in rows if r["status"] == "error"],
               "still_not_one_of_the_pages": [r["level"] for r in rows if r.get("still_matches_a_page") is False], "rows": rows}
    (a.out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "rows"}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
