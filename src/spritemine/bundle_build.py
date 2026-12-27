"""One command from an original ROM ZIP to every captured sprite animation as ``animbundle/1`` folders.

``spritemine bundle build --rom ROM.zip --cache DIR --out DIR [--cancel-file FILE] [--library DIR] [--search DIR ...]``

Steps, each reported as a ``PROGRESS<TAB>fraction<TAB>message`` line on stdout (the ScummBucket bridge reads these):

1. Find a finished unified library for this ROM: ``--library``, else a child of a ``--search`` folder whose ``catalog.json``
   carries this ROM's hash, else one built earlier in ``--cache``. Nothing found: build one with only the stages the sprite
   bundles need (levels and sprites; no links, graphics, panoramas or audio), privately, and publish it into the cache only
   when it completed. The ROM is only read.
2. Export every entry of the requested ``--parts`` (``animbundle.export_all_bundles``) into ``<out>.partial``, then
   rename to ``<out>`` and write ``export_summary.json`` there. A cancelled or failed run leaves no ``<out>``.

Cancel: create the ``--cancel-file`` (or press Ctrl+C). The build's whole process tree is killed (Windows Job Object) and the
private staging folder is removed. Exit codes: 0 done, 2 error, 3 cancelled.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from pathlib import Path
from tempfile import mkdtemp

from . import animbundle, tengen
from .rom import RomFormatError, load_rom
from .workbench_model import Cancelled, remove_tree, run_build

DEFAULT_PARTS = ("sprites", "maps", "terrain", "audio")      # panoramas are opt-in: a 25 minute extra stage and very large frames


def skipped_stages(parts) -> list[str]:
    """Pipeline stages a library for these parts does not need. Levels feed sprites and terrain; world maps need no stage."""
    return ["links", "graphics"] + ([] if "audio" in parts else ["audio"]) + ([] if "panoramas" in parts else ["panoramas"])


def cache_suffix(parts) -> str:
    return "-sprites" + ("-panoramas" if "panoramas" in parts else "") + ("-audio" if "audio" in parts else "") + "-v2"
# Rough share of the progress bar: a first sprite-only build is about 15 minutes, nearly all of it the sprite stage.
LEVELS_END, SPRITES_END, BUILD_END = 0.03, 0.88, 0.90
EXPECTED_SPRITE_RUNS = 392


def report(fraction: float, message: str) -> None:
    print(f"PROGRESS\t{fraction:.4f}\t{message}", flush=True)


def find_library(rom_sha256: str, explicit: Path | None, search: list[Path], cache: Path, parts=("sprites",)) -> Path | None:
    """A finished library for this ROM, or None. An explicit library that is for another ROM is an error, not a miss."""
    def sha_of(folder: Path) -> str | None:
        try:
            return json.loads((folder / "catalog.json").read_text(encoding="utf-8")).get("rom_sha256")
        except (OSError, ValueError):
            return None

    if explicit is not None:
        got = sha_of(explicit)
        if got is None:
            raise ValueError(f"not a unified library (no readable catalog.json): {explicit}")
        if got != rom_sha256:
            raise ValueError(f"library {explicit} was built from a different ROM ({got[:12]}, expected {rom_sha256[:12]})")
        return explicit
    cached = cache / (rom_sha256[:16] + cache_suffix(parts)) / "library"
    candidates = [cached] + [c for root in search if root.is_dir() for c in sorted(root.iterdir(), reverse=True) if c.is_dir()]
    for folder in candidates:
        if sha_of(folder) == rom_sha256 and (folder / "catalog.json").is_file():
            # a library missing a requested part cannot feed those bundles, whatever its ROM hash
            cat = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
            have = {animbundle._part_of(e) for e in cat.get("entries", [])}
            if set(parts) <= have:
                return folder
    return None


def stage_tracker(emit):
    """Turn the pipeline's ``[stage] ...`` lines and the sprite runner's counters into coarse progress."""
    state = {"stage": "levels"}

    def on_line(line: str) -> None:
        m = re.match(r"\[(\w+)\]", line)
        if m:
            state["stage"] = m.group(1)
            base = {"levels": 0.0, "sprites": LEVELS_END}.get(m.group(1), SPRITES_END)
            emit(base, f"Building: {m.group(1)} stage")
            return
        if state["stage"] == "sprites" and line.startswith('{"run"'):
            # sprite_run prints one JSON line per finished capture run and never says the total; 392 is what the
            # verified SMB3 build made, so the bar is an estimate and is held below the end of the stage.
            state["runs"] = state.get("runs", 0) + 1
            share = min(state["runs"] / EXPECTED_SPRITE_RUNS, 0.99)
            emit(LEVELS_END + (SPRITES_END - LEVELS_END) * share, f"Capturing sprites: run {state['runs']} (about {EXPECTED_SPRITE_RUNS})")
    return on_line


def build_sprite_library(rom: Path, cache: Path, digest: str, cancel: threading.Event, jobs: int = 4, parts=DEFAULT_PARTS) -> Path:
    cache.mkdir(parents=True, exist_ok=True)
    destination = cache / (digest[:16] + cache_suffix(parts)) / "library"
    staging = Path(mkdtemp(prefix="build-", dir=cache))
    output, log = staging / "library", staging / "build.log"
    command = [sys.executable, "-u", "-m", "spritemine.cli", "library", "build", "--rom", str(rom.resolve()),
               "--out", str(output), "--work", str(staging / "work"), "--jobs", str(jobs), "--skip", *skipped_stages(parts)]
    try:
        code = run_build(command, log, stage_tracker(report), cancel, cwd=Path(__file__).resolve().parents[2])
    except BaseException:
        remove_tree(staging)
        raise
    if code:
        keep = cache / f"failed-{staging.name}.log"
        keep.write_bytes(log.read_bytes()) if log.is_file() else None
        remove_tree(staging)
        raise ValueError(f"library build failed (exit {code}); log kept at {keep}")
    if find_library(digest, output, [], cache, parts) is None:
        remove_tree(staging)
        raise ValueError(f"library build finished but lacks entries for: {', '.join(parts)}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    output.rename(destination)
    remove_tree(staging)               # the multi-GB work folder is not needed once the library is published
    return destination


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="spritemine bundle build")
    p.add_argument("--rom", type=Path, required=True, help="Original ROM or single-ROM ZIP (read only)")
    p.add_argument("--cache", type=Path, required=True, help="Folder for built libraries, reused on later runs")
    p.add_argument("--out", type=Path, required=True, help="New folder: bundles/ plus export_summary.json (must not exist)")
    p.add_argument("--library", type=Path, help="Use this finished library instead of searching or building")
    p.add_argument("--search", type=Path, action="append", default=[], help="Folder of finished Library-<ts> folders to reuse")
    p.add_argument("--cancel-file", type=Path, help="Cancel when this file appears")
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--parts", nargs="+", default=list(DEFAULT_PARTS), choices=animbundle.PARTS,
                   help="what to export (default: sprites maps terrain audio; panoramas adds a 25 minute build stage and big output)")
    args = p.parse_args(argv)
    cancel = threading.Event()
    if args.cancel_file:
        def watch():
            while not cancel.wait(0.5):
                if args.cancel_file.exists():
                    cancel.set()
        threading.Thread(target=watch, daemon=True).start()
    partial = args.out.with_name(args.out.name + ".partial")
    try:
        if args.out.exists():
            raise ValueError(f"output folder already exists: {args.out}")
        digest = load_rom(args.rom).metadata.rom_sha256
        report(0.0, f"ROM {digest[:12]} verified")
        if digest == tengen.ROM_SHA:
            from .workbench_model import Library, open_rom
            if args.library:
                verified = Library(args.library)
                if verified.rom_sha256 != digest or not tengen.complete(verified):
                    raise ValueError("Expected a complete Tengen Workbench library for this ROM")
            else:
                verified = open_rom(args.rom, args.cache, progress=lambda msg: report(0.1, msg), cancel=cancel)
            library = verified.directory
        else:
            library = find_library(digest, args.library, args.search, args.cache, args.parts)
        if library is None:
            report(0.0, "No library for this ROM yet; building it (about 15 minutes, first time only"
                        + ("; panoramas add about 25 more)" if "panoramas" in args.parts else ")"))
            library = build_sprite_library(args.rom, args.cache, digest, cancel, args.jobs, args.parts)
        else:
            report(BUILD_END, f"Using existing library {library}")
        if partial.exists():
            remove_tree(partial)

        def step(done, total, entry):
            report(BUILD_END + (1 - BUILD_END) * done / max(total, 1), f"Exporting {done + 1} of {total}: {entry}")

        summary = animbundle.export_all_bundles(library, partial / "bundles", progress=step, cancel=cancel, parts=args.parts)
        if summary["cancelled"]:
            raise Cancelled("Cancelled")
        if digest == tengen.ROM_SHA and summary["failed"]:
            raise ValueError(str(summary["failed"][0]))
        if not summary["bundles"]:
            raise ValueError("the library has no exportable sprite sequences")
        (partial / "export_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        partial.rename(args.out)
        report(1.0, f"Done: {summary['bundles']} bundles from {len(summary['exported'])} entries "
                    f"({len(summary['skipped'])} skipped, {len(summary['failed'])} failed)")
        return 0
    except (Cancelled, KeyboardInterrupt):
        remove_tree(partial)
        print("SpriteMine: cancelled", file=sys.stderr)
        return 3
    except (RomFormatError, animbundle.BundleError, OSError, ValueError) as exc:
        remove_tree(partial)
        print(f"SpriteMine: {exc}", file=sys.stderr)
        return 2
