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

from . import smb1, sprite_capture, tengen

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


def own_exporter(catalog: dict):
    """The exporter module of a game whose library is not laid out like the SMB3 one, else None."""
    if catalog["rom_sha256"] == tengen.ROM_SHA:
        from .tengen import bridge
    elif catalog["rom_sha256"] == smb1.ROM_SHA:
        from .smb1 import bridge
    else:
        return None
    return bridge


def export_sprite_bundles(library: Path, entry: str, out: Path, builder_commit: str | None = None) -> list[Path]:
    """Write one bundle folder under ``out`` for each captured sequence of the sprite ``entry``; return their paths."""
    library, out = Path(library), Path(out)
    cat_path, catalog = _load_catalog(library)
    row = find_entry(catalog, entry)
    bridge = own_exporter(catalog)
    if bridge:
        return bridge.export(library, cat_path, row, out, builder_commit)
    return _export_row(library, catalog, cat_path, row, out, builder_commit)


def export_all_bundles(library: Path, out: Path, builder_commit: str | None = None, progress=None, cancel=None,
                       parts=("sprites",), sequences: dict | None = None, stills: bool = False, all_poses: bool = False) -> dict:
    """Export every sprite entry of a library that has captured sequences.

    ``progress(done, total, entry_id)`` is called before each entry; ``cancel`` is an object with ``is_set()`` (checked between
    entries, so a cancel never leaves half a bundle: the entry in flight finishes). An entry that cannot be exported does not stop the
    run; it is listed under ``skipped`` (no captured sequence) or ``failed`` (anything else) with its reason. Returns a summary;
    ``cancelled`` is true when the run stopped early. ``stills`` exports a sprite that has no captured sequence as one one-frame bundle per captured pose (labelled a still, not an animation). ``sequences`` (a loaded sequences.json, see sequences.py) replaces each sprite's captured stretches by its split cycles. ``parts`` picks what is exported: ``sprites`` (captured sequences),
    ``maps`` (overworld map renders), ``terrain`` (decoded level terrain pictures) and ``panoramas`` (enemy panorama GIFs, large) and ``audio`` (WAVs as ``soundbundle/1`` folders)."""
    library, out = Path(library), Path(out)
    unknown = set(parts) - set(PARTS)
    if unknown:
        raise BundleError(f"unknown parts: {', '.join(sorted(unknown))} (choose from {', '.join(PARTS)})")
    cat_path, catalog = _load_catalog(library)
    bridge = own_exporter(catalog)
    if bridge:
        rows = [e for e in catalog["entries"] if bridge.part(e) in parts]
    else:
        rows = [e for e in catalog["entries"] if _part_of(e) in parts]
    summary = {"library": str(library), "rom_sha256": catalog["rom_sha256"], "parts": list(parts), "entries": len(rows), "bundles": 0,
               "exported": [], "skipped": [], "failed": [], "cancelled": False}
    for done, row in enumerate(rows):
        if cancel is not None and cancel.is_set():
            summary["cancelled"] = True
            break
        if progress:
            progress(done, len(rows), row["id"])
        try:
            part = _part_of(row)
            folders = (bridge.export(library, cat_path, row, out, builder_commit) if bridge
                       else _export_row(library, catalog, cat_path, row, out, builder_commit, sequences, stills, all_poses) if part == "sprites"
                       else _export_sound_row(library, catalog, cat_path, row, out, builder_commit) if part == "audio"
                       else _export_picture_row(library, catalog, cat_path, row, out, builder_commit, part))
        except BundleError as exc:
            bucket = "skipped" if "no captured animation" in str(exc) else "failed"
            summary[bucket].append({"entry": row["id"], "reason": str(exc)})
            continue
        summary["exported"].append({"entry": row["id"], "bundles": [f.name for f in folders]})
        summary["bundles"] += len(folders)
    if out.is_dir():
        from . import classify
        if bridge:
            table = {bridge.asset(e): bridge.classification(e) for e in rows}
        else:
            table = {e["id"]: classify.classify_entry(e) for e in rows}      # today's rules, not those of the library's build
        stable = {"asset_ids": "stable"} if bridge else {}
        (out / "classification.json").write_text(json.dumps({**stable, "schema": classify.SCHEMA, "rom_sha256": catalog["rom_sha256"],
                                                             "entries": table}, indent=1) + "\n", "utf-8")
    return summary


def _still_title(n: int, total: int, pose: dict) -> str:
    """Neutral and evidence based: the pose number and the object states the capture saw it in."""
    states = sorted(pose.get("object_states") or {})
    frames = sorted(pose.get("mario_frames") or {})
    names = [c for v in frames for c in (pose["mario_frames"][v].get("candidate_names") or [])]
    extra = (f", Player_Frame {'/'.join(frames)}" + (f" ({names[0]})" if len(names) == 1 else "")) if frames else ""
    return f"single pose {n + 1} of {total}" + (f", state {'/'.join(states)}" if states and states != ["normal"] else "") + extra


def _export_row(library: Path, catalog: dict, cat_path: Path, row: dict, out: Path, builder_commit: str | None,
                sequences: dict | None = None, stills: bool = False, all_poses: bool = False) -> list[Path]:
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
    stretches = record.get("animations") or []
    if sequences is not None:
        from . import sequences as seqmod
        rec = next((r for r in sequences["records"] if r["owner"] == record["owner"] and r["name"] == record["name"]
                    and r.get("object_id") == record.get("id")), None)
        stretches = seqmod.as_stretches(rec) if rec else []
    sequences = stretches
    if stills:
        covered = {p for q_ in sequences for p in (st["pose"] for st in q_["steps"])}
        only_new = bool(sequences)             # with sequences present, a still for a pose no sequence uses is added only with all_poses
        wanted = not only_new or all_poses
        sequences = list(sequences) + [
            {"steps": [{"pose": n, "frames": 1, "object_state": None}], "run": pose.get("first_seen", {}).get("run"),
             "first_frame": pose.get("first_seen", {}).get("frame"), "frames": 1, "slot": None,
             "_split": {"id": f"{record['name']}.pose{n}", "title": _still_title(n, len(poses), pose), "kind": "still",
                        "action": None, "action_basis": "none", "orientation": None, "orientation_basis": None,
                        "player_frames": [], "object_states": [], "occurrences": pose.get("times_seen")}}
            for n, pose in enumerate(poses)
            if wanted and images[n] is not None and n not in covered and (not only_new or (pose.get("times_seen") or 0) >= 3)]
    if not sequences:
        raise BundleError(f"{row['id']} has no captured animation sequences (fewer than two poses were seen in play)")

    written = []
    for index, seq in enumerate(sequences):
        steps = [(s["pose"], s["frames"]) for s in seq["steps"]]
        if any(p >= len(images) or images[p] is None for p, _ in steps):
            raise BundleError(f"sequence {index} of {row['id']} uses a pose that is not on the sheet")
        frames, _ = sprite_capture.animation_frames(images, steps, anchor_edge)
        if seq.get("_mirror"):
            from PIL import ImageOps
            frames = [ImageOps.mirror(f) for f in frames]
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
            "name": (f"{row['name']} - {seq['_split']['title']}" if "_split" in seq
                     else f"{row['name']} (captured sequence {index})"),
            "source": {
                "tool": "spritemine", "tool_commit": builder_commit or row["provenance"].get("builder_commit"),
                "exporter": EXPORTER, "game": GAME, "edition": EDITION,
                "rom_sha256": catalog["rom_sha256"], "catalog_entry": row["id"], "stage": "sprites",
                "run": seq.get("run"), "slot": seq.get("slot"), "first_frame": seq.get("first_frame"),
                "library_catalog_sha256": _sha256(cat_path.read_bytes()),
            },
            "label": "composed" if seq.get("_mirror") else "captured",
            "note": ("Composed, not captured: the same steps as the captured opposite facing with every picture mirrored, because the "
                     "game makes the other facing only by flipping the player (Player_FlipBits). Anchor is the "
                     f"{anchor_edge}-centre of the frame." if seq.get("_mirror") else
                     "One captured pose, drawn once; the game showed this object with no other pose in a stretch of play, so "
                     "there is no animation. Cut from the sprite sheet in its usual colours. Anchor is the "
                     f"{anchor_edge}-centre of the frame." if seq.get("_split", {}).get("kind") == "still" else
                     "Captured stretch of play from one object slot; it may start or end mid-cycle and is not the game's "
                     "animation table. Poses are cut from the sprite sheet in their usual colours. Anchor is the "
                     f"{anchor_edge}-centre of the frame (SpriteMine's convention); on-screen movement is not reproduced."),
            "canvas": {"width": width, "height": height, "transparency": "alpha",
                       "palette": "baked from the captured NES palette indices (sprite sheet colours)"},
            "timebase": {"hz_num": HZ_NUM, "hz_den": HZ_DEN, "unit": "game frame"},
            "frames": entries,
            "playback": {"loop": {"enabled": False, "start_frame": 0, "end_frame": len(entries) - 1, "verified": False},
                         "direction": "forward", "phase_ticks": 0, "flip_x": False},
            "extra": {"anchor_edge": anchor_edge, "game_frames_total": seq.get("frames"),
                      **({"split": seq["_split"]} if "_split" in seq else {})},
        }
        (folder / "bundle.json").write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
        written.append(folder)
    return written


PARTS = ("sprites", "maps", "terrain", "panoramas", "audio")
SOUND_SCHEMA = "soundbundle/1"
MS_TIMEBASE = {"hz_num": 1000, "hz_den": 1, "unit": "millisecond"}


def _part_of(row: dict) -> str | None:
    """Which export part a catalog entry belongs to, or None when it is not exported as an animation bundle."""
    if row["section"] == "sprites":
        return "sprites"
    if row["id"].startswith("map:rom:world") and row["kind"] in ("graphic", "animation"):
        return "maps"
    if row["id"].startswith("level:terrain:") and row["kind"] == "terrain-map":
        return "terrain"
    if row["id"].startswith("level:panorama:") and row["kind"] == "panorama":
        return "panoramas"
    if row["section"] == "audio" and any(f["path"].endswith(".wav") for f in row["files"]):
        return "audio"
    return None


_PICTURE_NOTE = {
    "maps": "Overworld background rendered from the ROM's map data (background only: no sprites, no player). A picture of the map, not its layout data.",
    "terrain": "Level terrain drawn from decoded level data, as one wide picture. Objects and enemies are not on it. A picture, not a scrollable room.",
    "panoramas": "Enemy panorama of a level: a rendered, composed animation of enemies moving through the level. Not a gameplay capture and not a scrollable room.",
}


def _picture_files(row: dict, part: str) -> list[dict]:
    """The catalog file records to turn into bundles, in order (one bundle per file)."""
    files = row["files"]
    if part == "maps":
        animated = [f for f in files if f["path"].endswith(".apng")]
        return animated or [f for f in files if f["path"].endswith(".png")][:1]
    if part == "terrain":
        return [f for f in files if f["path"].endswith(".png") and not f["path"].endswith("_objects.png")][:1]
    return [f for f in files if f["path"].endswith(".gif")]


def _export_picture_row(library: Path, catalog: dict, cat_path: Path, row: dict, out: Path,
                        builder_commit: str | None, part: str) -> list[Path]:
    import io
    from PIL import ImageSequence
    chosen = _picture_files(row, part)
    if not chosen:
        raise BundleError(f"{row['id']} lists no {part} picture file")
    written = []
    for index, ref in enumerate(chosen):
        image = Image.open(io.BytesIO(_checked(library, ref["path"], ref["sha256"])))
        frames, durations = [], []
        for frame in ImageSequence.Iterator(image):
            durations.append(max(1, round(frame.info.get("duration", 100))))
            frames.append(frame.convert("RGBA"))
        width, height = frames[0].size
        if any(f.size != (width, height) for f in frames):
            raise BundleError(f"{ref['path']}: frames differ in size")
        if any(a not in (0, 255) for f in frames for a in f.getchannel("A").getextrema()):
            raise BundleError(f"{ref['path']}: partial transparency is not allowed in animbundle/1")
        folder = out / f"{slug(row['id'])}.pic{index}"
        if folder.exists() and any(folder.iterdir()):
            raise BundleError(f"output folder is not empty: {folder}")
        (folder / "frames").mkdir(parents=True, exist_ok=True)
        by_hash: dict[bytes, dict] = {}
        entries = []
        for frame, ticks in zip(frames, durations):
            raw = frame.tobytes()
            if raw not in by_hash:
                name = f"frames/{len(by_hash):04d}.png"
                frame.save(folder / name)
                by_hash[raw] = {"file": name, "sha256": _sha256((folder / name).read_bytes())}
            entries.append({**by_hash[raw], "ticks": ticks, "anchor": [0, 0]})
        animated = len(frames) > 1
        suffix = "" if len(chosen) == 1 else f" ({Path(ref['path']).stem})"
        bundle = {
            "schema": SCHEMA, "id": f"smb3:{row['id']}:pic{index}", "name": row["name"] + suffix,
            "source": {"tool": "spritemine", "tool_commit": builder_commit or row["provenance"].get("builder_commit"),
                       "exporter": EXPORTER, "game": GAME, "edition": EDITION, "rom_sha256": catalog["rom_sha256"],
                       "catalog_entry": row["id"], "stage": row["provenance"].get("stage"), "part": part,
                       "source_file": ref["path"], "library_catalog_sha256": _sha256(cat_path.read_bytes())},
            "label": row["label"], "note": _PICTURE_NOTE[part],
            "canvas": {"width": width, "height": height, "transparency": "alpha",
                       "palette": "baked colours of the library picture (never re-paletted)"},
            "timebase": MS_TIMEBASE, "frames": entries,
            "playback": {"loop": {"enabled": animated, "start_frame": 0, "end_frame": len(entries) - 1, "verified": False},
                         "direction": "forward", "phase_ticks": 0, "flip_x": False},
            "extra": {"anchor": "top-left", "frames_in_file": len(frames), "distinct_pictures": len(by_hash)},
        }
        (folder / "bundle.json").write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
        written.append(folder)
    return written


def _export_sound_row(library: Path, catalog: dict, cat_path: Path, row: dict, out: Path, builder_commit: str | None) -> list[Path]:
    """One ``soundbundle/1`` folder (``sound.json`` + ``audio.wav``) for an audio catalog entry.

    The WAV is a render of the original sound engine through an emulator (label ``captured``), not decoded music data. Loop
    settings are copied from the library's ``loops.json`` as data; nothing here applies them to the audio."""
    ref = next(f for f in row["files"] if f["path"].endswith(".wav"))
    data = _checked(library, ref["path"], ref["sha256"])
    loop = None
    if row.get("loop"):
        loops_path = library / "loops.json"
        if loops_path.is_file():
            document = json.loads(loops_path.read_text(encoding="utf-8"))
            loop = {"key": row["loop"], "sample_rate": (document.get("audio") or {}).get("sample_rate"),
                    "record": ((document.get("audio") or {}).get("assets") or {}).get(row["loop"].removeprefix("audio:"))}
    folder = out / f"sound.{slug(row['id'])}"
    if folder.exists() and any(folder.iterdir()):
        raise BundleError(f"output folder is not empty: {folder}")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "audio.wav").write_bytes(data)
    meta = row.get("meta", {})
    doc = {"schema": SOUND_SCHEMA, "id": f"smb3:{row['id']}", "name": row["name"], "label": row["label"],
           "note": ("Audio captured by running the original SMB3 sound engine in an emulator (Game Music Emu). It is not decoded "
                    "note or sequence data. Loop settings are playback metadata only; the WAV file is unchanged."),
           "source": {"tool": "spritemine", "tool_commit": builder_commit or row["provenance"].get("builder_commit"),
                      "exporter": EXPORTER, "game": GAME, "edition": EDITION, "rom_sha256": catalog["rom_sha256"],
                      "catalog_entry": row["id"], "stage": "audio", "part": "audio", "source_file": ref["path"],
                      "request": meta.get("request"), "library_catalog_sha256": _sha256(cat_path.read_bytes())},
           "audio": {"file": "audio.wav", "sha256": _sha256(data), "bytes": len(data), "seconds": meta.get("seconds"),
                     "kind": row["kind"], "voice": meta.get("voice")},
           "loop": loop, "tags": [t for t in row.get("tags", []) if t]}
    (folder / "sound.json").write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return [folder]
