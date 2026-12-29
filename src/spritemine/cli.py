"""Minimal command-line workbench; GUI is a later milestone."""

from __future__ import annotations

import argparse
import json
import sys

from .chr import export_chr
from .rom import RomFormatError, load_rom


def main(argv: list[str] | None = None) -> int:
    arguments = argv if argv is not None else sys.argv[1:]
    if arguments[:1] == ['smb1']:
        from .smb1.__main__ import main as smb1_main
        return smb1_main(arguments[1:])
    if (argv if argv is not None else sys.argv[1:])[:1] == ["library"]:
        from .unified.cli import main as library_main
        return library_main((argv if argv is not None else sys.argv[1:])[1:])
    if (argv if argv is not None else sys.argv[1:])[:2] == ["bundle", "export"]:
        return _bundle_export((argv if argv is not None else sys.argv[1:])[2:])
    if (argv if argv is not None else sys.argv[1:])[:2] == ["bundle", "export-all"]:
        return _bundle_export_all((argv if argv is not None else sys.argv[1:])[2:])
    if (argv if argv is not None else sys.argv[1:])[:1] == ["enemy-loops"]:
        return _enemy_loops((argv if argv is not None else sys.argv[1:])[1:])
    if (argv if argv is not None else sys.argv[1:])[:1] == ["terrain-anim"]:
        return _terrain_anim((argv if argv is not None else sys.argv[1:])[1:])
    if (argv if argv is not None else sys.argv[1:])[:1] == ["sequences"]:
        return _sequences((argv if argv is not None else sys.argv[1:])[1:])
    if (argv if argv is not None else sys.argv[1:])[:2] == ["bundle", "build"]:
        from .bundle_build import main as build_main
        return build_main((argv if argv is not None else sys.argv[1:])[2:])
    parser = argparse.ArgumentParser(prog="spritemine", description="Read-only NES ROM explorer")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("smb1", help="Extract the verified Super Mario Bros. ROM")
    inspect = sub.add_parser("inspect", help="Show validated iNES information as JSON")
    inspect.add_argument("rom", help="Path to .nes or single-ROM .zip")
    export = sub.add_parser("chr-export", help="Export grayscale CHR-ROM tiles with manifest")
    export.add_argument("rom")
    export.add_argument("--output", required=True, help="Destination directory")
    selector = export.add_mutually_exclusive_group()
    selector.add_argument("--bank", type=int, help="Single 8 KiB CHR bank (0-based)")
    selector.add_argument("--tile", type=int, help="Single global 8x8 tile index (0-based)")
    args = parser.parse_args(argv)
    try:
        rom = load_rom(args.rom)
        if args.command == "inspect":
            print(json.dumps(rom.metadata.to_dict(), indent=2, sort_keys=True))
        else:
            manifest = export_chr(rom, args.output, bank=args.bank, tile=args.tile)
            print(manifest)
        return 0
    except (RomFormatError, OSError, ValueError) as exc:
        print(f"SpriteMine: {exc}", file=sys.stderr)
        return 2


def _bundle_export(argv: list[str]) -> int:
    """spritemine bundle export --library DIR --entry ID_OR_NAME --out DIR  (animbundle/1, see docs/ANIMBUNDLE.md)"""
    from pathlib import Path
    from .animbundle import BundleError, export_sprite_bundles
    p = argparse.ArgumentParser(prog="spritemine bundle export")
    p.add_argument("--library", type=Path, required=True, help="A finished Library-<ts> folder (read only)")
    p.add_argument("--entry", required=True, help="Sprite entry id (sprite:object:100:NAME) or unique sprite name")
    p.add_argument("--out", type=Path, required=True, help="Folder that receives one bundle folder per sequence")
    args = p.parse_args(argv)
    try:
        for folder in export_sprite_bundles(args.library, args.entry, args.out):
            print(folder)
        return 0
    except (BundleError, OSError, ValueError) as exc:
        print(f"SpriteMine: {exc}", file=sys.stderr)
        return 2


def _enemy_loops(argv: list[str]) -> int:
    """spritemine enemy-loops ROM LEVELS LIBRARY OUT --rgb-profile FILE (--reference-dir DIR | --fetch-reference) [--level NAME]
    Composed rooms: walkers patrol their platform, plants repeat a closed cycle (docs/ENEMY_LOOPS.md). Needs a source checkout."""
    from pathlib import Path
    tools = Path(__file__).resolve().parents[2] / "tools" / "m5_objects"
    if not (tools / "enemy_loops_run.py").exists():
        print("spritemine enemy-loops: needs the tools folder of a source checkout (tools/m5_objects/enemy_loops_run.py)", file=sys.stderr)
        return 2
    sys.path.insert(0, str(tools))
    import enemy_loops_run
    return enemy_loops_run.main(argv)


def _terrain_anim(argv: list[str]) -> int:
    """spritemine terrain-anim ROM LEVELS LIBRARY OUT --rgb-profile FILE (--reference-dir DIR | --fetch-reference) [--level NAME]
    Animated terrain bundles: each level's picture once per background animation page (docs/TERRAIN_ANIMATION.md)."""
    from pathlib import Path
    tools = Path(__file__).resolve().parents[2] / "tools" / "m5_objects"
    if not (tools / "terrain_anim_run.py").exists():
        print("spritemine terrain-anim: needs the tools folder of a source checkout (tools/m5_objects/terrain_anim_run.py)", file=sys.stderr)
        return 2
    sys.path.insert(0, str(tools))
    import terrain_anim_run
    return terrain_anim_run.main(argv)


def _sequences(argv: list[str]) -> int:
    """spritemine sequences --catalogue FILE [--work DIR] --out FILE  (split captured stretches into cycles, read only)"""
    from pathlib import Path
    from . import sequences
    p = argparse.ArgumentParser(prog="spritemine sequences")
    p.add_argument("--catalogue", type=Path, required=True, help="sprites/catalogue.json of a sprite library or unified library")
    p.add_argument("--work", type=Path, default=None, help="The sprite run's work folder (player.csv logs); without it players are not split by action")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        result = sequences.build_all(json.loads(args.catalogue.read_text("utf-8")), args.work)
        args.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        print(json.dumps(result["summary"], indent=1))
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"SpriteMine: {exc}", file=sys.stderr)
        return 2


def _bundle_export_all(argv: list[str]) -> int:
    """spritemine bundle export-all --library DIR --out DIR  (every sprite with captured sequences)"""
    from pathlib import Path
    from .animbundle import BundleError, export_all_bundles
    p = argparse.ArgumentParser(prog="spritemine bundle export-all")
    p.add_argument("--library", type=Path, required=True, help="A finished Library-<ts> folder (read only)")
    p.add_argument("--out", type=Path, required=True, help="Folder that receives one bundle folder per sequence")
    p.add_argument("--parts", nargs="+", default=["sprites"], help="sprites maps terrain panoramas (default: sprites)")
    p.add_argument("--sequences", type=Path, default=None, help="sequences.json from `spritemine sequences`: export split cycles")
    p.add_argument("--stills", action="store_true", help="Also export sprites without a captured sequence as one-frame stills")
    p.add_argument("--all-poses", action="store_true", help="With --stills, also export a still for every pose no sequence uses that was seen 3 or more times (default: only sprites with no sequence)")
    args = p.parse_args(argv)
    try:
        seqs = json.loads(args.sequences.read_text("utf-8")) if args.sequences else None
        summary = export_all_bundles(args.library, args.out, parts=args.parts, sequences=seqs, stills=args.stills, all_poses=args.all_poses,
                                     progress=lambda d, t, e: print(f"{d + 1}/{t} {e}", file=sys.stderr))
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "export_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in summary.items()}, indent=1))
        return 1 if summary["failed"] else 0
    except (BundleError, OSError, ValueError) as exc:
        print(f"SpriteMine: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
