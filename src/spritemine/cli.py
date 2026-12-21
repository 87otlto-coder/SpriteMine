"""Minimal command-line workbench; GUI is a later milestone."""

from __future__ import annotations

import argparse
import json
import sys

from .chr import export_chr
from .rom import RomFormatError, load_rom


def main(argv: list[str] | None = None) -> int:
    if (argv if argv is not None else sys.argv[1:])[:1] == ["library"]:
        from .unified.cli import main as library_main
        return library_main((argv if argv is not None else sys.argv[1:])[1:])
    if (argv if argv is not None else sys.argv[1:])[:2] == ["bundle", "export"]:
        return _bundle_export((argv if argv is not None else sys.argv[1:])[2:])
    if (argv if argv is not None else sys.argv[1:])[:2] == ["bundle", "export-all"]:
        return _bundle_export_all((argv if argv is not None else sys.argv[1:])[2:])
    if (argv if argv is not None else sys.argv[1:])[:2] == ["bundle", "build"]:
        from .bundle_build import main as build_main
        return build_main((argv if argv is not None else sys.argv[1:])[2:])
    parser = argparse.ArgumentParser(prog="spritemine", description="Read-only NES ROM explorer")
    sub = parser.add_subparsers(dest="command", required=True)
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


if __name__ == "__main__":
    raise SystemExit(main())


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


def _bundle_export_all(argv: list[str]) -> int:
    """spritemine bundle export-all --library DIR --out DIR  (every sprite with captured sequences)"""
    from pathlib import Path
    from .animbundle import BundleError, export_all_bundles
    p = argparse.ArgumentParser(prog="spritemine bundle export-all")
    p.add_argument("--library", type=Path, required=True, help="A finished Library-<ts> folder (read only)")
    p.add_argument("--out", type=Path, required=True, help="Folder that receives one bundle folder per sequence")
    p.add_argument("--parts", nargs="+", default=["sprites"], help="sprites maps terrain panoramas (default: sprites)")
    args = p.parse_args(argv)
    try:
        summary = export_all_bundles(args.library, args.out, parts=args.parts,
                                     progress=lambda d, t, e: print(f"{d + 1}/{t} {e}", file=sys.stderr))
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "export_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in summary.items()}, indent=1))
        return 1 if summary["failed"] else 0
    except (BundleError, OSError, ValueError) as exc:
        print(f"SpriteMine: {exc}", file=sys.stderr)
        return 2
