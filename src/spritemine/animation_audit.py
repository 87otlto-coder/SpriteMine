"""Read-only QA of existing animation exports; no ROM or emulator is needed.

Report evidence of represented poses, timing, and possible loop discontinuities.
A flagged seam is a review candidate, not proof that the motion is wrong.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops

FRAME_RATE = 60.0988
SCHEMA = 1


def _read(path: Path) -> Any:
    return json.loads(path.read_text("utf-8"))


def _inside(root: Path, relative: str) -> Path:
    """Resolve catalogue-relative paths without permitting an escape."""
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative or ".." in relative.split("/"):
        raise ValueError(f"invalid relative file path: {relative!r}")
    path = (root / relative).resolve()
    if root.resolve() not in path.parents or Path(relative).is_absolute():
        raise ValueError(f"file path escapes the library: {relative!r}")
    return path


def _changed(a: Image.Image, b: Image.Image) -> int:
    # Premultiplied RGBA makes hidden RGB beneath alpha=0 irrelevant.
    channels = ImageChops.difference(a, b).split()
    mask = channels[0]
    for channel in channels[1:]:
        mask = ImageChops.lighter(mask, channel)
    return a.width * a.height - mask.histogram()[0]


def _centre(frame: Image.Image) -> tuple[float, float] | None:
    alpha = frame.getchannel(3)
    if alpha.getextrema()[0] == 255:
        return None  # an opaque scene has no single foreground anchor
    box = alpha.getbbox()
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2) if box else None


def _jump(a: tuple | None, b: tuple | None) -> float | None:
    return math.dist(a, b) if a is not None and b is not None else None


def _outlier(seam: float | None, internal_max: float | None) -> bool:
    # Conservative flag: a boundary must exceed every internal transition by
    # at least 50%. A natural cut or one-shot animation can still satisfy it.
    return seam is not None and internal_max is not None and seam > 0 and seam > 1.5 * internal_max


def _exact_period(values: list[tuple]) -> int | None:
    """A whole-number repetition of the displayed (pixel hash, duration) sequence.

    Two complete, identical cycles are required. This is not source-state proof.
    """
    n = len(values)
    for period in range(1, n // 2 + 1):
        if n % period == 0 and all(values[i] == values[i % period] for i in range(period, n)):
            return period
    return None


def inspect_animation(path: Path, *, pixels: bool = True) -> dict:
    """Decode animation frames and inspect timing, repeat flags and seam candidates.

    APNG default posters are not playback frames. Only first/previous frames
    are retained in memory; palette indices and hidden transparent RGB are
    not treated as visual differences.
    """
    with Image.open(path) as img:
        fmt, size = img.format, img.size
        loop = img.info.get("loop")
        start = int(fmt == "PNG" and bool(img.info.get("default_image")))
        durations: list[float] = []
        hashes: list[tuple] = []
        changed: list[int] = []
        jumps: list[float] = []
        invalid_delays = 0
        first = prev = None
        first_centre = prev_centre = None
        for index in range(start, getattr(img, "n_frames", 1)):
            img.seek(index)
            delay = img.info.get("duration")
            if not isinstance(delay, (int, float)) or not math.isfinite(delay) or delay <= 0:
                invalid_delays += 1
                delay = 0
            durations.append(delay)
            if pixels:
                frame = img.convert("RGBA").convert("RGBa")
                centre = _centre(frame)
                hashes.append((hashlib.sha256(frame.tobytes()).hexdigest(), delay))
                if prev is not None:
                    changed.append(_changed(prev, frame))
                    jump = _jump(prev_centre, centre)
                    if jump is not None:
                        jumps.append(jump)
                else:
                    first, first_centre = frame, centre
                prev, prev_centre = frame, centre

        n = len(durations)
        flags = []
        if n < 2:
            flags.append("single_display_frame")
        elif loop != 0:
            flags.append("not_infinite_loop")
        if n >= 2 and invalid_delays:
            flags.append("invalid_frame_duration")
        result = {"format": fmt, "width": size[0], "height": size[1],
                  "display_frames": n, "duration_ms": sum(durations), "frame_durations_ms": durations,
                  "invalid_delay_frames": invalid_delays, "loop_count": loop,
                  "default_poster_excluded": bool(start), "flags": flags, "pixels_checked": pixels}
        if pixels and n:
            distinct = len({h for h, _ in hashes})
            result["distinct_display_frames"] = distinct
            if n >= 2:
                seam = _changed(prev, first)
                internal_max = max(changed, default=0)
                seam_jump = _jump(prev_centre, first_centre)
                internal_jump = max(jumps) if jumps else None
                result.update(seam_changed_pixels=seam, max_internal_changed_pixels=internal_max,
                              seam_changed_fraction=round(seam / (size[0] * size[1]), 8),
                              seam_anchor_jump=seam_jump, max_internal_anchor_jump=internal_jump,
                              exact_display_period_frames=_exact_period(hashes))
                if _outlier(seam, internal_max):
                    flags.append("seam_pixel_outlier")
                if _outlier(seam_jump, internal_jump):
                    flags.append("seam_anchor_outlier")
                if seam == 0 and distinct > 1:
                    flags.append("identical_boundary_frames")
                if distinct == 1:
                    flags.append("visually_static")
        return result


def _file(root: Path, relative: str, expected_format: str, pixels: bool) -> dict:
    result = {"file": relative}
    try:
        result.update(inspect_animation(_inside(root, relative), pixels=pixels))
        if result["format"] != expected_format:
            result["flags"].append("unexpected_file_format")
    except (OSError, ValueError, TypeError, IndexError) as exc:
        result["error"] = str(exc)
        result["flags"] = ["unreadable_export"]
    return result


def _sequence_steps(sequence: dict, pose_count: int) -> tuple[set[int], list[int], list[str]]:
    poses, delays, errors = set(), [], []
    for step in sequence.get("steps", []):
        pose, held = step.get("pose"), step.get("frames")
        if type(pose) is not int or not 0 <= pose < pose_count:
            errors.append(f"invalid pose index: {pose!r}")
        else:
            poses.add(pose)
        if type(held) is not int or held <= 0:
            errors.append(f"invalid frame hold: {held!r}")
        else:
            delays.append(round(held * 1000 / FRAME_RATE))
    if not delays:
        errors.append("no timed steps")
    declared = sequence.get("frames")
    if declared is not None and not errors and declared != sum(step["frames"] for step in sequence["steps"]):
        errors.append("declared sequence frame count differs from timed steps")
    return poses, delays, errors


def _expected_gif_delays(durations: list[int]) -> list[int]:
    """Mirror the producer's cumulative centisecond rounding without importing it."""
    out, total, emitted = [], 0, 0
    for ms in durations:
        total += ms
        delay = max(round(total / 10) - emitted, 1)
        out.append(delay * 10)
        emitted += delay
    return out


def audit_sprite(root: Path, row: dict, *, pixels: bool = True) -> dict:
    """Compare visible pose inventory, listed timed sequences and actual export files.

    Older catalogues exported only the first listed sequence. Both those and
    numbered gif_2/apng_2 keys are supported. Never count a listed but missing
    animation file as exported coverage.
    """
    count = len(row.get("poses", []))
    listed, backed = set(), {"gif": set(), "apng": set()}
    out = {"owner": row.get("owner"), "id": row.get("id"), "name": row.get("name"),
           "anchor": row.get("anchor"), "known_poses": count, "sequences": [], "errors": []}
    exports = row.get("animation_files") or {}
    used_keys = set()
    for number, sequence in enumerate(row.get("animations") or [], 1):
        poses, delays, errors = _sequence_steps(sequence, count)
        listed.update(poses)
        item = {"number": number, "pose_ids": sorted(poses), "expected_duration_ms": sum(delays),
                "errors": errors, "exports": {}}
        for kind, fmt, tolerance in (("gif", "GIF", 5), ("apng", "PNG", 0.5)):
            key = kind + (f"_{number}" if number > 1 else "")
            if key not in exports:
                item["exports"][kind] = {"flags": ["not_exported"]}
                continue
            used_keys.add(key)
            result = _file(root, exports[key], fmt, pixels)
            item["exports"][kind] = result
            if "error" in result:
                continue
            delta = result["duration_ms"] - sum(delays)
            result["duration_error_ms"] = round(delta, 6)
            if abs(delta) > tolerance:
                result["flags"].append("duration_mismatch")
            expected_delays = _expected_gif_delays(delays) if kind == "gif" else delays
            actual_delays = result["frame_durations_ms"]
            if len(actual_delays) == len(expected_delays):
                result["timing_check"] = "per_display_frame"
                # Equal total duration alone cannot catch a shifted hold.
                if any(abs(a - e) > (0 if kind == "gif" else 0.5)
                       for a, e in zip(actual_delays, expected_delays)):
                    result["flags"].append("frame_timing_mismatch")
            elif len(actual_delays) < len(expected_delays):
                # Encoders can merge identical adjacent images.
                result["timing_check"] = "total_only_frame_coalescing_possible"
            else:
                result["timing_check"] = "unexpected_extra_frames"
                result["flags"].append("unexpected_extra_frames")
            # Coverage is backed by a readable, timed multi-frame export
            # associated with its metadata, not decoded pose-by-pose matching.
            disqualified = {"unexpected_file_format", "duration_mismatch", "single_display_frame",
                            "invalid_frame_duration", "visually_static", "frame_timing_mismatch", "unexpected_extra_frames"}
            if not errors and not disqualified.intersection(result["flags"]):
                backed[kind].update(poses)
        out["sequences"].append(item)
    for key in sorted(set(exports) - used_keys):
        out["errors"].append(f"animation file key has no listed sequence: {key}")
    union = backed["gif"] | backed["apng"]
    known = set(range(count))
    out.update(listed_pose_count=len(listed), export_backed_pose_count=len(union),
               gif_backed_pose_count=len(backed["gif"]), apng_backed_pose_count=len(backed["apng"]),
               poses_not_in_listed_sequences=sorted(known - listed),
               listed_poses_without_verified_export=sorted(listed - union),
               poses_without_verified_export=sorted(known - union))
    return out


def suggest_scene_period(periods: dict[str, int], total: int, *, cap: int = 2400) -> dict | None:
    """Find the longest duration up to the existing total that aligns the most tracks.

    Unmeasured cuts are excluded by the caller. Keep the current duration if
    no strictly better alignment exists; never override user settings here.
    """
    if not periods or type(total) is not int or not 0 < total <= cap:
        return None
    def aligned(t):
        return sum(t % period == 0 for period in periods.values())
    current = aligned(total)
    best = max(range(1, total + 1), key=lambda t: (aligned(t), t))
    return {"declared_tracks": len(periods), "aligned_at_current_duration": current,
            "suggested_scene_frames": best if aligned(best) > current else total,
            "aligned_at_suggested_duration": aligned(best),
            "unaligned_at_suggested_duration": sorted(k for k, n in periods.items() if best % n)}


def audit_panorama(root: Path, entry: dict, loops: dict, *, pixels: bool = True) -> dict:
    """Flag declared object-loop risks and inspect the finished GIF separately."""
    level = entry.get("meta", {}).get("level")
    spec = loops.get(level, {})
    total = spec.get("loop_frames")
    total_valid = type(total) is int and total > 0
    objects, periods = [], {}
    for key, obj in sorted(spec.get("entries", {}).items()):
        length, pad = obj.get("length"), obj.get("pad_to", 0)
        valid = type(length) is int and length > 0 and type(pad) is int and pad >= 0
        effective = max(length, pad) if valid else None
        flags = []
        if obj.get("mode") == "cut":
            flags.append("unmeasured_cut")
        if not valid:
            flags.append("unknown_declared_period")
        if valid and pad > length:
            flags.append("authored_hold")
        if total_valid and effective is not None and total % effective:
            flags.append("declared_period_does_not_divide_scene")
        if valid and obj.get("mode") in ("cycle", "own_life"):
            periods[key] = effective
        if flags:
            objects.append({"entry": key, "object": obj.get("object"), "mode": obj.get("mode"),
                            "declared_period_frames": effective, "flags": flags})
    return {"id": entry.get("id"), "level": level, "declared_scene_frames": total,
            "loop_settings_present": bool(spec), "objects_for_review": objects,
            "period_suggestion": suggest_scene_period(periods, total),
            "exports": [_file(root, f["path"], "GIF", pixels) for f in entry.get("files", [])
                        if f["path"].lower().endswith(".gif")]}


def audit_library(root: Path, *, section: str = "all", match: str = "", pixels: bool = True) -> dict:
    root = Path(root).resolve()
    catalog = _read(root / "catalog.json")
    report = {"schema": SCHEMA, "rom_sha256": catalog.get("rom_sha256"), "pixels_checked": pixels,
              "sprites": [], "panoramas": [], "missing": []}
    match = match.casefold()
    if section in ("all", "sprites"):
        detail = root / "sprites" / "catalogue.json"
        if detail.is_file():
            for row in _read(detail):
                if match in str(row.get("name", "")).casefold():
                    report["sprites"].append(audit_sprite(detail.parent, row, pixels=pixels))
        else:
            report["missing"].append("sprite catalogue")
    if section in ("all", "panoramas"):
        lp = root / "loops.json"
        loops = _read(lp).get("panoramas", {}) if lp.is_file() else {}
        for e in catalog.get("entries", []):
            if e.get("kind") == "panorama" and match in str(e.get("name", "")).casefold():
                report["panoramas"].append(audit_panorama(root, e, loops, pixels=pixels))
    sprites, panoramas = report["sprites"], report["panoramas"]
    files = [f for s in sprites for seq in s["sequences"] for f in seq["exports"].values() if "file" in f]
    files += [f for p in panoramas for f in p["exports"]]
    report["summary"] = {
        "sprite_entries": len(sprites), "known_poses": sum(s["known_poses"] for s in sprites),
        "export_backed_poses": sum(s["export_backed_pose_count"] for s in sprites),
        "multi_pose_sprites_with_unbacked_poses": sum(s["known_poses"] > 1 and bool(s["poses_without_verified_export"]) for s in sprites),
        "panoramas": len(panoramas), "animation_files": len(files),
        "unreadable_exports": sum("error" in f for f in files),
        "timing_mismatches": sum(any(x in f["flags"] for x in ("duration_mismatch", "frame_timing_mismatch")) for f in files),
        "seam_candidates": sum(any(x in f["flags"] for x in ("seam_pixel_outlier", "seam_anchor_outlier")) for f in files),
        "object_loop_candidates": sum(len(p["objects_for_review"]) for p in panoramas),
        "panoramas_with_better_declared_alignment": sum(bool(p["period_suggestion"]) and p["period_suggestion"]["suggested_scene_frames"] != p["declared_scene_frames"] for p in panoramas),
        "metadata_errors": sum(len(s["errors"]) + sum(len(q["errors"]) for q in s["sequences"]) for s in sprites),
    }
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("library", type=Path)
    p.add_argument("--out", type=Path, required=True, help="New private JSON report outside the library")
    p.add_argument("--section", choices=("all", "sprites", "panoramas"), default="all")
    p.add_argument("--match", default="", help="Case-insensitive name substring")
    p.add_argument("--skip-pixels", action="store_true", help="Decode timing only; skip expensive frame comparisons")
    a = p.parse_args(argv)
    try:
        root, out = a.library.resolve(), a.out.resolve()
        if root == out or root in out.parents:
            raise ValueError("report must be outside the library")
        if out.exists():
            raise FileExistsError(f"refusing to overwrite {out}")
        report = audit_library(root, section=a.section, match=a.match, pixels=not a.skip_pixels)
        with out.open("x", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")
        print(json.dumps(report["summary"], indent=2))
        return int(bool(report["summary"]["unreadable_exports"] or report["summary"]["metadata_errors"]))
    except (OSError, ValueError, TypeError) as exc:
        p.exit(2, f"animation audit: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
