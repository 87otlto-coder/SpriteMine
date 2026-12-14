"""Headless inventory of every byte and asset class in SMB3 USA PRG1.

Block *locations* come from re-sizing the pinned Southbird disassembly supplied
at run time (see ``refasm``) and are accepted only after every predicted byte
equals the user's ROM. Block *meanings* come from that reference's file and
label names and are labelled with a confidence. All outputs are private derived
game data: never commit or upload them.

    python -m spritemine.inventory ROM OUTPUT_DIR REPORT_DIR --fetch-reference
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import tarfile
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

from . import inventory_decode as dec
from . import refasm
from .audio_catalog import REQUESTS
from .rom import Rom, load_rom

DECODER_VERSION = "inventory-1"
ROM_SHA256 = "4377a7f5e6eb50bdd2ac6f249bf1a7085500aca8eb41f38545c3a2731c51a579"
REF_COMMIT = "09b1bd81a788de8ceec664a34094e84ddb463117"
REF_URL = f"https://codeload.github.com/captainsouthbird/smb3/tar.gz/{REF_COMMIT}"
BANK = 8192
PRG_FILE_OFFSET = 16
MAX_REFERENCE_BYTES = 64 * 1024 * 1024


# -- reference loading ------------------------------------------------------
def reference_digest(files: dict[str, str]) -> str:
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode() + b"\0" + files[name].replace("\r\n", "\n").encode("latin-1") + b"\0")
    return h.hexdigest()


def read_reference_dir(root: Path) -> dict[str, str]:
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in (".asm", ".inc", ".h"):
            files[path.relative_to(root).as_posix()] = path.read_bytes().decode("latin-1")
    if "smb3.asm" not in files:
        raise ValueError(f"No smb3.asm in {root}")
    return files


def fetch_reference() -> dict[str, str]:
    """Download the pinned reference into memory only; nothing is written to disk."""
    with urllib.request.urlopen(REF_URL, timeout=90) as response:
        data = response.read(MAX_REFERENCE_BYTES)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for member in archive.getmembers():
            if member.isfile() and member.name.endswith((".asm", ".inc", ".h")):
                files[member.name.split("/", 1)[1]] = archive.extractfile(member).read().decode("latin-1")
    return files


# -- classification ---------------------------------------------------------
# (path regex, label regex, class, confidence). First match wins.
RULES: tuple[tuple[str, str, str, str], ...] = (
    (r"^PRG/levels/", r"", "level_layout", "reference-file"),
    (r"^PRG/objects/", r"", "level_object_list", "reference-file"),
    (r"^PRG/maps/World\dL", r"", "world_map_layout", "reference-file"),
    (r"^PRG/maps/World\dS", r"", "world_map_level_pointers", "reference-file"),
    (r"^PRG/maps/World\dO", r"", "world_map_objects", "reference-file"),
    (r"", r"^Tile_Layout_TS", "metatile_layout", "reference-label"),
    (r"", r"^Tile_Attributes_TS", "metatile_attributes", "reference-label"),
    (r"", r"^PalSet_", "palette_set", "reference-label"),
    (r"", r"Palette_By_Tileset|_ColorSets$", "palette_selector", "reference-label"),
    (r"", r"Palette|_Pal$|Pals?\d|_Pals|EndSeq_World\dPal|Title_Load_Palette", "palette_data", "keyword"),
    (r"", r"^DMC\d", "dmc_sample", "reference-label"),
    (r"", r"^M(12A|2B)SegData", "music_sequence_data", "reference-label"),
    (r"", r"SegHedr", "music_segment_header", "reference-label"),
    (r"", r"^(Music_|PatL\d|PatS\d|Square\d_Table)", "music_tables", "reference-label"),
    (r"prg02[89]|prg031", r"^(Snd|Sound_|PlayerSnd|SFX|DMC_)", "sound_effect_data", "keyword"),
    (r"", r"^KingText_|^Letter_(World|Header)|^ToadMsg|HelpMsg|_Text$|^EndText|LetterItem_ByWorld",
     "text", "reference-label"),
    (r"", r"^StatusBar|^Video_DoStatusBar", "status_bar_graphics", "reference-label"),
    (r"", r"^Video_(?!Upd_Table)|^TitleScreen_|^EndPic_|^EndSeq_|^Ending_|^BonusGame_UNUSED",
     "video_update_stream", "keyword"),
    (r"", r"^Roulette_|Checkerboard|LoadMenu|_Tile_Layout$|^DiagBox|CardFace|_BufCmds$",
     "screen_graphics_table", "keyword"),
    (r"", r"AttrFlags|BoundBox|KillAction", "object_attributes", "keyword"),
    (r"", r"PatTableSel$", "object_pattern_select", "reference-label"),
    (r"", r"PatternStarts$|PatternSets$", "sprite_pattern_table", "reference-label"),
    (r"", r"Attributes\d?$", "object_attributes", "reference-label"),
    (r"", r"Level_BG_Pages|PatTable|MTCHR|StatusBarCHR|SpriteHideCHR|CHRROM|PT2_Anim|VROMPage",
     "chr_bank_table", "keyword"),
    (r"", r"Pattern|Pats|_Pats?\d*(_F\d)?$|SprPats|Sprites?\d*$|_Spr|Attrib|_Attr\d|FramesBy|Frames?$|FramePage|^SPPF",
     "sprite_graphics_table", "keyword"),
    (r"", r"^LL_|LoadLevel_|LeveLoad_|LevelLoad_|Slope|BigBlock|Block_Appear|TileAttr",
     "level_construction_data", "keyword"),
    (r"", r"JumpTable|_Table\d?$|^PRGROM|_ByTileset$", "pointer_or_jump_table", "keyword"),
    (r"", r"_(X|Y|XOff|YOff|XLo|XHi|Ys|XHis|XLos)$|Off[XY]|[XY]Vel|[XY]Off|Delta|Accel|^ASM|^ASMR",
     "motion_position_table", "keyword"),
)
GROUPS = {
    "level_layout": "levels", "level_object_list": "levels", "level_construction_data": "levels",
    "metatile_layout": "tilesets", "metatile_attributes": "tilesets",
    "world_map_layout": "world_maps", "world_map_level_pointers": "world_maps",
    "world_map_objects": "world_maps", "palette_set": "palettes", "palette_selector": "palettes",
    "palette_data": "palettes", "dmc_sample": "audio", "music_sequence_data": "audio",
    "music_segment_header": "audio", "music_tables": "audio", "sound_effect_data": "audio",
    "text": "text", "status_bar_graphics": "screens", "screen_graphics_table": "screens", "video_update_stream": "screens",
    "object_pattern_select": "sprites", "sprite_pattern_table": "sprites",
    "object_attributes": "sprites", "sprite_graphics_table": "sprites", "chr_bank_table": "graphics",
    "pointer_or_jump_table": "engine", "motion_position_table": "engine", "unclassified_data": "unclassified",
    "program_code": "engine", "unused_fill": "unused", "ines_header": "header", "chr_page": "graphics",
}
# Screen-level overrides: which game screen a bank's data serves.
BANK_SCREEN = {22: "bonus_games", 24: "title_and_ending", 25: "title_and_ending", 26: "bonus_games"}
NOT_DECODED = {
    "level_layout": "9-byte header is decoded; the construction command stream is not executed "
                    "(only World 1-1 has a partial compiler in tools/m1_world11).",
    "world_map_layout": "Animated tiles beyond frame 0, map sprites, locks and fortress state are not composed.",
    "video_update_stream": "Command structure parsed; screens are not composed into images.",
    "text": "Character-code to Unicode mapping is not established.",
    "music_sequence_data": "Note/rhythm sequence format is not decoded; audio is obtained by emulation.",
    "sound_effect_data": "Effect data format is not decoded.",
    "sprite_graphics_table": "Per-object draw routines are code; metasprites are not reconstructed.",
    "sprite_pattern_table": "Meaning depends on per-object draw routines; metasprites are not reconstructed.",
    "object_attributes": "Stored as raw table; fields not interpreted beyond the draw/size naming.",
    "unclassified_data": "Purpose not identified.",
    "program_code": "Engine code; not an asset. Some graphics parameters may be immediate operands.",
    "chr_page": "Which sprites use each tile is not established.",
}


def classify(file: str, label: str) -> tuple[str, str]:
    name = label.split(".")[0]
    for path_rule, label_rule, cls, confidence in RULES:
        if (not path_rule or re.search(path_rule, file)) and (not label_rule or re.search(label_rule, name)):
            return cls, confidence
    return "unclassified_data", "unclassified"


# -- records ----------------------------------------------------------------
def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _record(ident, cls, prg, offset, size, *, label="", file="", confidence, verification) -> dict:
    bank = offset // BANK
    group = GROUPS[cls]
    if group != "audio" and bank in BANK_SCREEN and cls not in ("unused_fill",):
        group = BANK_SCREEN[bank]
    return {"id": ident, "class": cls, "group": group, "name": label, "reference_file": file,
            "prg_bank": bank, "prg_offset": offset, "rom_offset": PRG_FILE_OFFSET + offset,
            "size": size, "sha256": sha(prg[offset:offset + size]), "status": "raw",
            "classification": confidence, "verification": verification,
            "not_decoded": NOT_DECODED.get(cls, ""), "exports": []}


def partition(assembly: refasm.Assembly, prg: bytes) -> list[dict]:
    """Split PRG-ROM into non-overlapping records that together cover every byte."""
    owner: list = [None] * len(prg)
    for e in assembly.emits:
        if e.kind == "code":
            key = ("program_code", "", "")
        else:
            # A level/object/map file is one asset even if it has inner labels.
            is_file = re.match(r"PRG/(levels|objects|maps)/", e.file)
            key = ("data", e.file, "" if is_file else e.label)
        for i in range(len(e.data)):
            owner[e.offset + i] = (key, e.label)
    records, start = [], 0
    while start < len(prg):
        current = owner[start]
        end = start + 1
        while (end < len(prg) and end % BANK and (owner[end] is None) == (current is None)
               and (current is None or owner[end][0] == current[0])):
            end += 1
        size = end - start
        ident = f"prg:{start:05x}"
        if current is None:
            if prg[start:end] != b"\xff" * size:
                records.append(_record(ident, "unclassified_data", prg, start, size,
                                       confidence="unclassified", verification="none"))
            else:
                records.append(_record(ident, "unused_fill", prg, start, size,
                                       confidence="byte-content", verification="rom-bytes-all-ff"))
        elif current[0][0] == "program_code":
            records.append(_record(ident, "program_code", prg, start, size,
                                   confidence="reference-assembly", verification="rom-byte-match"))
        else:
            _, file, _ = current[0]
            label = current[1]
            cls, confidence = classify(file, label)
            records.append(_record(ident, cls, prg, start, size, label=label, file=file,
                                   confidence=confidence, verification="rom-byte-match"))
        start = end
    return records


def chr_records(rom: Rom) -> list[dict]:
    base = rom.metadata.chr_rom_offset
    out = []
    for page in range(len(rom.chr) // 1024):
        data = rom.chr[page * 1024:(page + 1) * 1024]
        out.append({"id": f"chr:{page:02x}", "class": "chr_page", "group": "graphics",
                    "name": f"CHR 1 KiB page ${page:02X}", "chr_page": page, "chr_offset": page * 1024,
                    "rom_offset": base + page * 1024, "size": 1024, "sha256": sha(data),
                    "status": "raw", "classification": "ines-layout", "verification": "self-consistent",
                    "blank_tiles": sum(not any(data[i:i + 16]) for i in range(0, 1024, 16)),
                    "used_by": [], "not_decoded": NOT_DECODED["chr_page"], "exports": []})
    return out


# -- coverage ---------------------------------------------------------------
def coverage(records: list[dict], chr_pages: list[dict], decoded: dict, rom: Rom, check: dict) -> dict:
    by_class: dict[str, dict] = defaultdict(lambda: {"records": 0, "bytes": 0, "decoded_bytes": 0,
                                                     "rendered_bytes": 0})
    for r in records:
        row = by_class[r["class"]]
        row["records"] += 1
        row["bytes"] += r["size"]
        if r["status"] in ("decoded", "rendered"):
            row["decoded_bytes"] += r["size"]
        if r["status"] == "rendered":
            row["rendered_bytes"] += r["size"]
    prg_bytes = len(rom.prg)
    fill = by_class.get("unused_fill", {}).get("bytes", 0)
    code = by_class.get("program_code", {}).get("bytes", 0)
    data = prg_bytes - fill - code
    unclassified = by_class.get("unclassified_data", {}).get("bytes", 0)
    keyword = sum(r["size"] for r in records if r["classification"] == "keyword")
    interpreted = sum(r["size"] for r in records
                      if r["status"] in ("decoded", "rendered") and r["class"] != "level_layout")
    # A level block counts in full once its map was built; otherwise only its 9-byte header does.
    composed = [r for r in records if r["class"] == "level_layout" and r["status"] == "rendered"]
    headers_only = decoded["counts"].get("level_headers_decoded", 0) - len(composed)
    interpreted += sum(r["size"] for r in composed) + 9 * headers_only

    def part(n, d):
        return {"numerator": n, "denominator": d, "percent": round(100 * n / d, 2) if d else None}

    used = sum(bool(p["used_by"]) for p in chr_pages)
    return {
        "categories": categories(records, chr_pages, decoded["counts"], len(composed)),
        "schema": 1,
        "method": {
            "byte_accounting": "Every PRG byte belongs to exactly one record; CHR is split into 1 KiB pages; "
                               "plus the 16-byte header. Accounting is not the same as understanding.",
            "location": "Reference re-sized at run time; every predicted PRG byte compared with the ROM.",
            "classified": "Non-code, non-fill PRG bytes assigned a specific class from the reference's file or "
                          "label names. 'keyword' classifications are guesses from label words.",
            "decoded": "Bytes parsed by a format decoder in this tool. A level block counts in full only "
                       "when a level_build report says its map was built; otherwise only its header counts.",
            "usage": "CHR page has at least one reference in a decoded bank table; absence does not mean unused.",
        },
        "rom_accounted": part(len(rom.image), len(rom.image)),
        "location_check": {k: v for k, v in check.items() if k != "first_mismatches"},
        "prg_composition_bytes": {"code": code, "data": data, "ff_fill": fill},
        "data_classified": part(data - unclassified, data),
        "data_classified_by_name_only_keyword": part(keyword, data),
        "data_decoded": part(interpreted, data),
        "chr_pages_raw": part(len(chr_pages), len(rom.chr) // 1024),
        "chr_pages_with_known_usage": part(used, len(chr_pages)),
        "by_class": dict(sorted(by_class.items())),
        "counts": decoded["counts"],
        "checks": decoded["checks"],
        "gaps": decoded["gaps"],
        "complete_coverage": False,
    }


def mark_composed_levels(records: list[dict], report: dict, rom_sha256: str) -> int:
    """Mark the level blocks that a level_build report built from this same ROM."""
    if report.get("rom_sha256") != rom_sha256:
        raise ValueError("Level report was made from a different ROM")
    offsets = set(report["built_prg_offsets"])
    blocks = {r["prg_offset"]: r for r in records if r["class"] == "level_layout"}
    if not offsets <= blocks.keys():
        raise ValueError("Level report names offsets that are not level blocks")
    for offset in offsets:
        blocks[offset].update(status="rendered", verification="ROM level loader executed",
                              not_decoded="Terrain map built; objects are listed, not drawn.")
    return len(offsets)


def categories(records: list[dict], chr_pages: list[dict], counts: dict, composed: int = 0) -> list[dict]:
    """One row per asset category: how many exist and how far each got. None means not applicable."""
    def blocks(cls):
        return sum(r["class"] == cls for r in records)

    def row(name, found, denominator, decoded, pictured, note):
        return {"category": name, "found": found, "denominator_source": denominator,
                "decoded": decoded, "rendered_or_audible": pictured, "note": note}

    get = counts.get
    return [
        row("CHR 1 KiB pages", len(chr_pages), "iNES header", len(chr_pages), len(chr_pages),
            f"grayscale; {sum(bool(p['used_by']) for p in chr_pages)} pages have a known user"),
        row("Palette sets", get("palette_sets_decoded"), "ROM palette table", get("palette_sets_decoded"),
            sum(r["class"] == "palette_set" and r["status"] == "rendered" for r in records),
            "swatches need --rgb-profile"),
        row("Tileset metatile layouts", blocks("metatile_layout"), "reference labels",
            get("metatile_layouts_rendered"), get("metatile_layouts_rendered"), "default bank and palette row"),
        row("World maps (8 worlds and warp zone)", 9, "ROM map layouts", get("world_maps_decoded"),
            get("world_maps_decoded"), "background, animation frame 0, no sprites"),
        row("Level layout blocks", get("level_layout_blocks"), "reference level files",
            composed, composed, f"{get('level_headers_decoded')} headers decoded; "
            f"{get('level_layouts_reachable_from_tables')} reached from ROM pointer tables; "
            + (f"{composed} built as terrain maps by level_build" if composed else
               "command streams not executed without a level_build report")),
        row("Level object lists", blocks("level_object_list"), "reference object files",
            get("object_lists_parsed"), None, f"{get('object_placements')} object placements"),
        row("Object ids (sprites)", get("object_ids_listed"), "reference constants and object lists", 0, 0,
            f"{get('object_ids_with_sprite_chr_page')} linked to a CHR page; no metasprites"),
        row("DPCM sample table entries", get("dmc_table_entries_rendered"), "ROM DMC tables",
            get("dmc_table_entries_rendered"), get("dmc_table_entries_rendered"), "not listened to"),
        row("Music segments", get("music_segment_headers_decoded"), "reference segment headers", 0, 0,
            "headers decoded; note sequences not decoded"),
        row("Music and effect requests", get("audio_requests_listed"), "spritemine.audio_catalog", 0, 0,
            "listed only; export with spritemine.audio_catalog"),
        row("Screen update blocks (title, ending, bonus, status)", get("video_update_blocks"),
            "label keywords", get("video_update_blocks_parsed"), 0, "parsed, not composed"),
        row("Text blocks", blocks("text"), "reference labels", 0, 0, "character map not established"),
    ]


def summary_markdown(report: dict) -> str:
    def line(label, p):
        return f"| {label} | {p['numerator']:,} / {p['denominator']:,} | {p['percent']}% |"
    chk = report["location_check"]
    rows = ["# SMB3 PRG1 asset inventory (private)", "",
            "**This is not complete coverage.** Byte accounting is total; decoding is not.", "",
            "| Measure | Count | Share |", "| --- | --- | --- |",
            line("ROM bytes accounted to a record", report["rom_accounted"]),
            line("PRG data bytes with a specific class", report["data_classified"]),
            line("of which classified only by a label keyword", report["data_classified_by_name_only_keyword"]),
            line("PRG data bytes parsed by a decoder", report["data_decoded"]),
            line("CHR 1 KiB pages exported", report["chr_pages_raw"]),
            line("CHR pages with a known user", report["chr_pages_with_known_usage"]), "",
            f"Location check: {chk['matched_bytes']:,} PRG bytes matched, {chk['mismatched_bytes']} mismatched, "
            f"{chk['unevaluated_bytes']} unevaluated, {chk['unwritten_bytes']:,} not produced by the reference.", "",
            "## Asset categories", "",
            "| Category | Found | Decoded | Rendered or audible | Notes |", "| --- | --- | --- | --- | --- |"]
    rows += [f"| {c['category']} | {c['found']} | {c['decoded']} | "
             f"{'n/a' if c['rendered_or_audible'] is None else c['rendered_or_audible']} | {c['note']} |"
             for c in report["categories"]]
    rows += ["", "## By class", "", "| Class | Records | Bytes | Decoded bytes |", "| --- | --- | --- | --- |"]
    rows += [f"| {k} | {v['records']} | {v['bytes']:,} | {v['decoded_bytes']:,} |"
             for k, v in report["by_class"].items()]
    rows += ["", "## Counts", ""] + [f"- {k}: {v}" for k, v in sorted(report["counts"].items())]
    rows += ["", "## Checks", ""] + [f"- {k}: {v}" for k, v in sorted(report["checks"].items())]
    rows += ["", "## Gaps", ""] + [f"- {g}" for g in report["gaps"]]
    return "\n".join(rows) + "\n"


def tool_commit() -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(Path(__file__).resolve().parent), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None


# -- run ----------------------------------------------------------------------
def build(rom_path: Path, output: Path, report_dir: Path, files: dict[str, str], *,
          rgb_profile: Path | None = None, palette_capture: Path | None = None,
          require_pinned: str | None = None, levels_report: Path | None = None) -> dict:
    for target in (output, report_dir):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    rom = load_rom(rom_path)
    if rom.metadata.rom_sha256 != ROM_SHA256:
        raise ValueError("Unverified ROM: expected SMB3 US PRG1 / Revision A")
    digest = reference_digest(files)
    if require_pinned and digest != require_pinned:
        raise ValueError(f"Reference text digest {digest} does not match the pinned {require_pinned}")
    assembly = refasm.assemble(files)
    check = refasm.compare(assembly, rom.prg)
    if check["mismatched_bytes"] or check["unevaluated_bytes"]:
        raise ValueError(f"Reference does not match this ROM: {check}")
    records = partition(assembly, rom.prg)
    chr_pages = chr_records(rom)
    profile = dec.load_profile(rgb_profile)
    output.mkdir(parents=True)
    decoded = dec.decode_all(rom, assembly, records, chr_pages, output, profile=profile,
                             palette_capture=palette_capture)
    decoded["counts"]["audio_requests_listed"] = len(REQUESTS)
    decoded["counts"]["audio_requests_exported_by_this_run"] = 0
    if levels_report:
        mark_composed_levels(records, json.loads(levels_report.read_text("utf-8")), rom.metadata.rom_sha256)
        decoded["gaps"] = [g for g in decoded["gaps"] if not g.startswith("Level construction")]
        decoded["gaps"].append("Level maps are terrain only; unbuilt level blocks are listed by level_build, "
                               "and tools/m4_levels/native_check.py compares them with the emulator.")
    report = coverage(records, chr_pages, decoded, rom, check)
    provenance = {"rom_sha256": rom.metadata.rom_sha256, "decoder_version": DECODER_VERSION,
                  "tool_git_commit": tool_commit(),
                  "reference_commit": REF_COMMIT, "reference_text_sha256": digest,
                  "rgb_profile_sha256": sha(rgb_profile.read_bytes()) if rgb_profile else None}
    header = {"id": "ines:header", "class": "ines_header", "group": "header", "rom_offset": 0, "size": 16,
              "sha256": sha(rom.image[:16]), "status": "decoded", "classification": "ines-layout",
              "verification": "self-consistent", "exports": []}
    inventory = {"schema": 1, "provenance": provenance, "records": [header, *records, *chr_pages]}
    report["provenance"] = provenance
    report_dir.mkdir(parents=True)
    (output / "inventory.json").write_text(json.dumps(inventory, indent=1, sort_keys=True) + "\n",
                                           encoding="utf-8")
    (report_dir / "coverage.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                              encoding="utf-8")
    (report_dir / "coverage.md").write_text(summary_markdown(report), encoding="utf-8")
    return report


# Digest of the pinned reference's .asm/.inc/.h text, line endings normalised.
REF_TEXT_SHA256 = "020cdc3619860a167fd9faef39d0da55746f4307bf89f738298fc665cf0559ac"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("output", type=Path, help="New private directory for exported assets and inventory.json")
    p.add_argument("report", type=Path, help="New private directory for coverage.json and coverage.md")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path, help="Local copy of the pinned disassembly")
    source.add_argument("--fetch-reference", action="store_true",
                        help="Download the pinned disassembly into memory (not saved)")
    p.add_argument("--rgb-profile", type=Path, help="192-byte 2C02 RGB24 profile for colored renders")
    p.add_argument("--palette-capture", type=Path, help="32-byte palette RAM file or graphics ZIP to compare")
    p.add_argument("--levels-report", type=Path, help="levels.json from spritemine.level_build, to count its maps")
    a = p.parse_args(argv)
    try:
        files = read_reference_dir(a.reference_dir) if a.reference_dir else fetch_reference()
        report = build(a.rom, a.output, a.report, files, rgb_profile=a.rgb_profile,
                       palette_capture=a.palette_capture, require_pinned=REF_TEXT_SHA256 or None,
                       levels_report=a.levels_report)
    except (OSError, ValueError, RuntimeError, KeyError, tarfile.TarError) as exc:
        print(f"inventory: {exc}", file=sys.stderr)
        return 2
    print(summary_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
