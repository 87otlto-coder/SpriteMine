"""Export captured sprite animations from a finished unified library as ``animbundle/1`` folders.

A bundle is one animation of one thing: ``bundle.json`` plus ``frames/NNNN.png``. It is the only thing that crosses
between SpriteMine and other tools (see docs/ANIMBUNDLE.md). Nothing here runs an emulator; it only reads a library
that ``spritemine library build/assemble`` already wrote, checks every file it uses against the catalog hashes, and
never writes into the library.

Frames are cut from the sprite sheet using each pose's ``sheet_rect`` and placed on one equal-size canvas by
``sprite_capture.animation_frames`` (the same routine that draws SpriteMine's own GIF/APNG), so the bundle's pictures
and its timing match SpriteMine's own animation. The sequences are *captured stretches of play*, not the game's
animation tables, so loops are never marked verified.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from PIL import Image

from . import sprite_capture

SCHEMA = "animbundle/1"
EXPORTER = "spritemine.animbundle/1"
GAME, EDITION = "Super Mario Bros. 3", "US PRG1 / Revision A"
HZ_NUM, HZ_DEN = 600988, 10000          # sprite_capture.FRAME_RATE (60.0988), written as an exact fraction


class BundleError(ValueError):
    """The library or the request cannot produce a bundle; the message says why."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _checked(library: Path, rel: str, expected: str) -> bytes:
    path = library / rel
    if not path.is_file():
        raise BundleError(f"library file is missing: {rel}")
    data = path.read_bytes()
    if _sha256(data) != expected:
        raise BundleError(f"library file does not match its catalog hash (library changed or damaged): {rel}")
    return data


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_") or "x"


def find_entry(catalog: dict, entry: str) -> dict:
    """An entry by full id (``sprite:object:100:CHEEPCHEEPHOPPER``) or by unique sprite name."""
    sprites = [e for e in catalog["entries"] if e["section"] == "sprites"]
    exact = [e for e in sprites if e["id"] == entry]
    hits = exact or [e for e in sprites if e["name"].lower() == entry.lower()]
    if not hits:
        raise BundleError(f"no sprite entry matches {entry!r}")
    if len(hits) > 1:
        raise BundleError(f"{entry!r} matches {len(hits)} entries, use the full id: " + ", ".join(e["id"] for e in hits))
    return hits[0]


def _load_catalog(library: Path) -> tuple[Path, dict]:
    cat_path = library / "catalog.json"
    if not cat_path.is_file():
        raise BundleError(f"not a unified library (no catalog.json): {library}")
    catalog = json.loads(cat_path.read_text(encoding="utf-8"))
    if catalog.get("schema") != 2:
        raise BundleError(f"unsupported catalog schema {catalog.get('schema')!r} (this exporter reads schema 2)")
    return cat_path, catalog


def export_sprite_bundles(library: Path, entry: str, out: Path, builder_commit: str | None = None) -> list[Path]:
    """Write one bundle folder under ``out`` for each captured sequence of the sprite ``entry``; return their paths."""
    library, out = Path(library), Path(out)
    cat_path, catalog = _load_catalog(library)
    return _export_row(library, catalog, cat_path, find_entry(catalog, entry), out, builder_commit)


def export_all_bundles(library: Path, out: Path, builder_commit: str | None = None, progress=None, cancel=None) -> dict:
    """Export every sprite entry of a library that has captured sequences.

    ``progress(done, total, entry_id)`` is called before each entry; ``cancel`` is an object with ``is_set()`` (checked between
    entries, so a cancel never leaves half a bundle: the entry in flight finishes). An entry that cannot be exported does not stop the
    run; it is listed under ``skipped`` (no captured sequence) or ``failed`` (anything else) with its reason. Returns a summary;
    ``cancelled`` is true when the run stopped early."""
    library, out = Path(library), Path(out)
    cat_path, catalog = _load_catalog(library)
    rows = [e for e in catalog["entries"] if e["section"] == "sprites"]
    summary = {"library": str(library), "rom_sha256": catalog["rom_sha256"], "entries": len(rows), "bundles": 0,
               "exported": [], "skipped": [], "failed": [], "cancelled": False}
    for done, row in enumerate(rows):
        if cancel is not None and cancel.is_set():
            summary["cancelled"] = True
            break
        if progress:
            progress(done, len(rows), row["id"])
        try:
            folders = _export_row(library, catalog, cat_path, row, out, builder_commit)
        except BundleError as exc:
            bucket = "skipped" if "no captured animation" in str(exc) else "failed"
            summary[bucket].append({"entry": row["id"], "reason": str(exc)})
            continue
        summary["exported"].append({"entry": row["id"], "bundles": [f.name for f in folders]})
        summary["bundles"] += len(folders)
    return summary


def _export_row(library: Path, catalog: dict, cat_path: Path, row: dict, out: Path, builder_commit: str | None) -> list[Path]:
    detail = next((d for d in catalog.get("detail_files", []) if d["path"] == row["meta"].get("detail")), None)
    if detail is None:
        raise BundleError("catalog has no sprites/catalogue.json detail record")
    cache = catalog.setdefault("_records", {})           # an export-all run reads each detail file once
    if detail["path"] not in cache:
        cache[detail["path"]] = json.loads(_checked(library, detail["path"], detail["sha256"]))
    records = cache[detail["path"]]
    record = next((r for r in records if r["owner"] == row["kind"] and r["id"] == row["meta"]["object_id"]
                   and r["name"] == row["name"]), None)
    if record is None:
        raise BundleError(f"sprites/catalogue.json has no record for {row['id']}")
    sheet_rel = "sprites/" + record["sheet"]
    sheet_file = next((f for f in row["files"] if f["path"] == sheet_rel), None)
    if sheet_file is None:
        raise BundleError(f"catalog entry {row['id']} does not list its sheet {sheet_rel}")
    import io
    sheet = Image.open(io.BytesIO(_checked(library, sheet_rel, sheet_file["sha256"]))).convert("RGBA")

    poses = record["poses"]
    images: list[Image.Image] = []
    for n, pose in enumerate(poses):
        rect = pose.get("sheet_rect")
        if rect is None:
            images.append(None)             # a pose that is not on the sheet cannot appear in a sequence
            continue
        x, y, w, h = rect
        images.append(sheet.crop((x, y, x + w, y + h)))
    anchor_edge = (record.get("animation") or {}).get("anchor", "bottom")
    sequences = record.get("animations") or []
    if not sequences:
        raise BundleError(f"{row['id']} has no captured animation sequences (fewer than two poses were seen in play)")

    written = []
    for index, seq in enumerate(sequences):
        steps = [(s["pose"], s["frames"]) for s in seq["steps"]]
        if any(p >= len(images) or images[p] is None for p, _ in steps):
            raise BundleError(f"sequence {index} of {row['id']} uses a pose that is not on the sheet")
        frames, _ = sprite_capture.animation_frames(images, steps, anchor_edge)
        width, height = frames[0].size
        folder = out / f"{slug(row['id'])}.seq{index}"
        if folder.exists() and any(folder.iterdir()):
            raise BundleError(f"output folder is not empty: {folder}")
        (folder / "frames").mkdir(parents=True, exist_ok=True)
        by_pose: dict[int, dict] = {}
        entries = []
        for (pose_no, held), frame in zip(steps, frames):
            if pose_no not in by_pose:
                name = f"frames/{len(by_pose):04d}.png"
                frame.save(folder / name)
                by_pose[pose_no] = {"file": name, "sha256": _sha256((folder / name).read_bytes())}
            entries.append({**by_pose[pose_no], "ticks": held,
                            "anchor": [width // 2, 0 if anchor_edge == "top" else height],
                            "pose": pose_no, "object_state": seq["steps"][len(entries)].get("object_state")})
        bundle = {
            "schema": SCHEMA,
            "id": f"smb3:{row['id']}:seq{index}",
            "name": f"{row['name']} (captured sequence {index})",
            "source": {
                "tool": "spritemine", "tool_commit": builder_commit or row["provenance"].get("builder_commit"),
                "exporter": EXPORTER, "game": GAME, "edition": EDITION,
                "rom_sha256": catalog["rom_sha256"], "catalog_entry": row["id"], "stage": "sprites",
                "run": seq.get("run"), "slot": seq.get("slot"), "first_frame": seq.get("first_frame"),
                "library_catalog_sha256": _sha256(cat_path.read_bytes()),
            },
            "label": "captured",
            "note": ("Captured stretch of play from one object slot; it may start or end mid-cycle and is not the game's "
                     "animation table. Poses are cut from the sprite sheet in their usual colours. Anchor is the "
                     f"{anchor_edge}-centre of the frame (SpriteMine's convention); on-screen movement is not reproduced."),
            "canvas": {"width": width, "height": height, "transparency": "alpha",
                       "palette": "baked from the captured NES palette indices (sprite sheet colours)"},
            "timebase": {"hz_num": HZ_NUM, "hz_den": HZ_DEN, "unit": "game frame"},
            "frames": entries,
            "playback": {"loop": {"enabled": False, "start_frame": 0, "end_frame": len(entries) - 1, "verified": False},
                         "direction": "forward", "phase_ticks": 0, "flip_x": False},
            "extra": {"anchor_edge": anchor_edge, "game_frames_total": seq.get("frames")},
        }
        (folder / "bundle.json").write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
        written.append(folder)
    return written
