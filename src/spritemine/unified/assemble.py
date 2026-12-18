"""Assemble stage output folders into one library."""
from __future__ import annotations

import subprocess
from pathlib import Path

from .. import inventory, world_maps
from ..rom import load_rom
from . import ingest, map_sources
from .catalog import Builder


def git_commit() -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(Path(__file__).resolve().parent), "rev-parse", "HEAD"],
                           capture_output=True, text=True, timeout=10)
        return r.stdout.strip() or None if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def assemble(rom: Path, out: Path, *, graphics: Path | None = None, levels: Path | None = None,
             panoramas: Path | None = None, panorama_reports: Path | None = None, sprites: Path | None = None,
             links: Path | None = None, audio: Path | None = None, link: bool = False,
             provided_maps: dict[int, Path] | None = None, rgb_profile: Path | None = None) -> dict:
    """Write a new library to `out`. Stage folders that are not given are listed under `missing`; nothing is invented."""
    source = load_rom(rom)
    b = Builder(out, rom_sha256=source.metadata.rom_sha256, tool_commit=git_commit(), link=link)
    missing = []
    b.sources.append(ingest.ingest_chr(b, rom))
    plan = (("graphics library (World 1-1 stage graphics, map package)", graphics, lambda: ingest.ingest_graphics_library(b, graphics)),
            ("sprite library", sprites, lambda: ingest.ingest_sprites(b, sprites)),
            ("level terrain maps", levels, lambda: ingest.ingest_terrain(b, levels)),
            ("enemy panoramas", panoramas, lambda: ingest.ingest_panoramas(b, panoramas, panorama_reports)),
            ("level links and special blocks", links, lambda: ingest.ingest_links(b, links)),
            ("audio catalog", audio, lambda: ingest.ingest_audio(b, audio)))
    for what, folder, run in plan:
        if folder is None:
            missing.append(what + ": no source folder given")
        else:
            b.sources.append({**run(), "source_folder_name": Path(folder).name})
    if panoramas and not panorama_reports:
        missing.append("enemy panoramas: no report folder given, so no loop settings or per-level counts")
    for world, package in sorted((provided_maps or {}).items()):
        b.sources.append(map_sources.ingest(b, world, package))
    if source.metadata.rom_sha256 == inventory.ROM_SHA256:
        b.sources.append(world_maps.ingest(b, source, rgb_profile))
    return b.finish({"missing": missing})
