"""python -m spritemine.unified {assemble,build,search,verify}   (also: spritemine library ...)"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import catalog, pipeline, schema, quality, map_sources
from .assemble import assemble


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="spritemine library", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("assemble", help="Assemble stage output folders that already exist into one library")
    a.add_argument("--rom", type=Path, required=True)
    a.add_argument("--rgb-profile", type=Path, help="Optional RGB24 profile for direct ROM world map rendering")
    a.add_argument("--out", type=Path, required=True, help="New library folder (must be empty or missing)")
    a.add_argument("--graphics", type=Path, help="Folder from tools/m1_world11/build_library.py")
    a.add_argument("--sprites", type=Path, help="Folder from tools/m4_sprites/sprite_run.py (catalogue.json)")
    a.add_argument("--levels", type=Path, help="The 'levels' folder written by spritemine.level_build")
    a.add_argument("--panoramas", type=Path, help="Output folder of tools/m5_objects/enemy_batch.py")
    a.add_argument("--panorama-reports", type=Path, help="Report folder of the same run (loop settings, counts)")
    a.add_argument("--links", type=Path, help="Output folder of spritemine.level_links")
    a.add_argument("--audio", type=Path, help="Folder from spritemine.audio_catalog (+ audio_loops.json)")
    a.add_argument("--link", action="store_true", help="Hard-link files instead of copying when on the same drive")

    b = sub.add_parser("build", help="Run every stage from the ROM ZIP, then assemble")
    b.add_argument("--rom", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--work", type=Path, help="Intermediate folders (default: <out>.work)")
    b.add_argument("--rgb-profile", type=Path, help="Optional RGB24 override; defaults to the installed Mesen display profile")
    b.add_argument("--graphics-zip", type=Path, help="Optional same-frame PPU/palette validation override; normally captured from the ROM")
    b.add_argument("--map-package", type=Path)
    b.add_argument("--mesen", type=Path, help="Optional Mesen.exe location (normally discovered)")
    b.add_argument("--gme", type=Path, help="Optional Game Music Emu shared library location (normally discovered)")
    b.add_argument('--reference-dir', type=Path, help='Optional pinned reference cache; normally acquired automatically')
    b.add_argument("--worlds", type=int, nargs="+", default=list(range(1, 9)))
    b.add_argument("--jobs", type=int, default=4)
    b.add_argument('--panorama-mode', choices=('source', 'creative'), default='source')
    b.add_argument("--reuse", nargs="+", default=[], metavar="ROLE=PATH",
                   help="Use a finished folder instead of running the stage. Roles: " +
                        "levels (the 'levels' folder), links, sprites, graphics, panoramas, panorama_reports, audio")
    b.add_argument("--skip", nargs="+", default=[], choices=pipeline.STAGES)
    b.add_argument("--dry-run", action="store_true", help="Print the commands and stop")
    b.add_argument("--link", action="store_true")

    s = sub.add_parser("search", help="Search a built library through catalog.sqlite")
    s.add_argument("library", type=Path)
    s.add_argument("text", nargs="?", default="")
    s.add_argument("--section", choices=catalog.SECTIONS)
    s.add_argument("--label", choices=catalog.LABELS)
    s.add_argument("--limit", type=int, default=25)

    sv = sub.add_parser("validate", help="Check catalog.json against the schema only (no file hashing)")
    sv.add_argument("library", type=Path)

    v = sub.add_parser("verify", help="Re-hash every file against catalog.json and cross-check catalog.sqlite")
    v.add_argument("library", type=Path)

    q = sub.add_parser("audit", help="Read-only coverage and animation timing audit")
    q.add_argument("library", type=Path)
    q.add_argument("--seam-level", action="append", default=[])

    cl = sub.add_parser("classify", help="Read-only: classification of every entry of a library (older libraries get it computed)")
    cl.add_argument("library", type=Path)
    cl.add_argument("--json", type=Path, default=None, help="Write the full id-to-classification table here")
    cl.add_argument("--list-unclassified", action="store_true")

    for parser in (a, b):
        parser.add_argument("--map-source", action="append", default=[], metavar="WORLD=PATH",
                            help="Import existing hash-verified map package (repeatable)")

    args = p.parse_args(argv)
    try:
        if args.cmd == "audit":
            print(json.dumps(quality.audit(args.library, args.seam_level), indent=1))
            return 0
        if args.cmd == "classify":
            from .. import classify as cls
            cat = json.loads((args.library / "catalog.json").read_text("utf-8"))
            table = cls.classify_catalog(cat)
            if args.json:
                args.json.write_text(json.dumps(table, indent=1) + "\n", "utf-8")
            print(json.dumps(table["_summary"], indent=1))
            if args.list_unclassified:
                for k, v in table.items():
                    if k != "_summary" and v["category"] == cls.UNCLASSIFIED:
                        print(f"{k}\t{v['note']}")
            return 0
        if args.cmd == "assemble":
            r = assemble(args.rom, args.out, graphics=args.graphics, levels=args.levels, panoramas=args.panoramas,
                         panorama_reports=args.panorama_reports, sprites=args.sprites, links=args.links, audio=args.audio,
                         link=args.link, provided_maps=map_sources.parse_sources(args.map_source), rgb_profile=args.rgb_profile)
            print(json.dumps({"entries": r["entry_count"], "files": r["file_count"], "counts": r["counts"],
                              "missing": r["missing"]}, indent=1))
            return 0
        if args.cmd == "build":
            reuse = {}
            for item in args.reuse:
                role, _, path = item.partition("=")
                if role not in ("levels", "links", "sprites", "graphics", "panoramas", "panorama_reports", "audio") or not path:
                    p.error(f"--reuse takes ROLE=PATH, got {item!r}")
                reuse[role] = Path(path)
            work = args.work or args.out.with_name(args.out.name + ".work")
            r = pipeline.run({k: getattr(args, k) for k in ("rom", "rgb_profile", "graphics_zip", "map_package", "mesen", "gme",
                                                            "worlds", "jobs", "panorama_mode", "reference_dir")}, args.out, work, reuse=reuse,
                             skip=set(args.skip), dry_run=args.dry_run, link=args.link,
                             provided_maps=map_sources.parse_sources(args.map_source))
            if not r.get("dry_run"):
                print(json.dumps({"entries": r["entry_count"], "counts": r["counts"], "missing": r["missing"]}, indent=1))
            return 0
        if args.cmd == "search":
            rows = catalog.search(args.library, args.text, section=args.section, label=args.label, limit=args.limit)
            for r in rows:
                print(f"{r['id']}\t{r['label']}\t{r['name']}\t{', '.join(f['path'] for f in r['files'][:2])}")
            print(f"{len(rows)} result(s)", file=sys.stderr)
            return 0
        if args.cmd == "validate":
            lib = args.library
            lp = lib / "loops.json"
            probs = schema.validate_catalog(json.loads((lib / "catalog.json").read_text("utf-8")),
                                            json.loads(lp.read_text("utf-8")) if lp.is_file() else None)
            print(json.dumps({"problems": probs}, indent=1))
            return 1 if probs else 0
        r = catalog.verify(args.library)
        print(json.dumps(r, indent=1))
        return 1 if r["problems"] else 0
    except (OSError, ValueError, SystemExit) as exc:
        if isinstance(exc, SystemExit):
            raise
        print(f"SpriteMine: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
