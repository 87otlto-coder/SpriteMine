"""Read-only catalogue coverage and timing evidence for creative editors."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from PIL import Image, ImageChops
from .. import creative_loop


def repeated_clips(steps: list[dict]) -> list[dict]:
    """Find exact repeated pose/hold cycles within one observed state, not across joins.

    Require three repeats and two distinct poses. This is a candidate loop, not
    a semantic action name or proof of spatial closure.
    """
    result = []
    offset = 0
    i = 0
    while i < len(steps):
        state = steps[i].get("object_state")
        j = i + 1
        while j < len(steps) and steps[j].get("object_state") == state:
            j += 1
        tokens = [(x["pose"], x["frames"]) for x in steps[i:j]]
        best = None
        for start in range(len(tokens)):
            for period in range(2, (len(tokens) - start) // 3 + 1):
                motif = tokens[start:start + period]
                if len({p for p, _ in motif}) < 2:
                    continue
                if tokens[start:start + 3 * period] != motif * 3:
                    continue
                repeats = 3
                while tokens[start + repeats * period:start + (repeats + 1) * period] == motif:
                    repeats += 1
                frames = sum(t for _, t in motif)
                score = (repeats * frames, -frames, -start)
                if best is None or score > best[0]:
                    best = (score, {"state": state, "start_frame": offset + sum(t for _, t in tokens[:start]),
                                    "period_frames": frames, "repeats": repeats,
                                    "steps": [{"pose": p, "frames": t} for p, t in motif]})
                break  # prefer shortest observed repeating motif at this start
        if best:
            result.append(best[1])
        offset += sum(t for _, t in tokens)
        i = j
    return result


def changed_fraction(a, b):
    d = ImageChops.difference(a, b)
    channels = d.split()
    mask = channels[0]
    for channel in channels[1:]:
        mask = ImageChops.lighter(mask, channel)
    return (a.width * a.height - mask.histogram()[0]) / (a.width * a.height)


def seam_metrics(path: Path) -> dict:
    """Read an animation; compare its last-to-first change with internal frame changes."""

    with Image.open(path) as im:
        first = im.convert("RGBA")
        prev = first
        changes = []
        for i in range(1, getattr(im, "n_frames", 1)):
            im.seek(i)
            current = im.convert("RGBA")
            changes.append(changed_fraction(prev, current))
            prev = current
        boundary = changed_fraction(prev, first)
    return {"frames": len(changes) + 1, "boundary_changed_fraction": boundary,
            "max_internal_changed_fraction": max(changes, default=0),
            "boundary_exceeds_all_internal_changes": bool(changes and boundary > max(changes)),
            "note": "Pixel-change heuristic only; does not establish visual or temporal continuity."}


def audit(library: Path, seam_levels: list[str] | None = None) -> dict:
    def read(relative, default):
        path = library / relative
        return json.loads(path.read_text("utf-8")) if path.is_file() else default

    catalog = read("catalog.json", {})
    if not isinstance(catalog, dict) or not isinstance(catalog.get("entries"), list):
        raise ValueError("Missing or invalid catalogue entries")
    entries = catalog["entries"]
    worlds = {n: [] for n in range(1, 9)}
    for e in entries:
        if e["id"].startswith("map:"):
            for n in worlds:
                if f"world {n}" in e.get("tags", []):
                    worlds[n].append(e["id"])
    panoramas = read("loops.json", {}).get("panoramas", {})
    risks = []
    creative = []
    for level, rec in panoramas.items():
        length = rec.get("loop_frames") or 0
        if rec.get('mode') == 'creative':
            actors = list(rec.get('entries', {}).values())
            try:
                if not length:
                    raise ValueError('Missing creative scene duration')
                creative_loop.scene_period(actors, rec['background_period'], rec['export_step'], length)
                phase = rec.get('scene_phase', 0)
                if type(phase) is not int or not 0 <= phase < length or phase % rec['export_step']:
                    raise ValueError('Creative scene phase is outside its export samples')
                closed = all(creative_loop.actor_state(actor, phase) == creative_loop.actor_state(actor, phase + length)
                             for actor in actors)
                creative.append({'level': level, 'actors': len(actors), 'clock_closure': closed})
            except (ValueError, TypeError, KeyError) as exc:
                creative.append({'level': level, 'actors': len(actors), 'clock_closure': False, 'problem': str(exc)})
            continue
        cuts, misaligned = [], []
        for key, obj in rec.get("entries", {}).items():
            if obj.get("mode") == "cut":
                cuts.append(key)
            else:
                period = max(obj.get("length") or 0, obj.get("pad_to") or 0)
                if period and length % period:
                    misaligned.append(key)
        if cuts or misaligned:
            risks.append({"level": level, "unverified_cut_tracks": cuts, "misaligned_measured_tracks": misaligned})
    scores = {}
    for level in seam_levels or []:
        matches = [e for e in entries if e.get("kind") == "panorama" and e.get("meta", {}).get("level") == level]
        if len(matches) != 1:
            raise ValueError(f"No unique panorama: {level}")
        rel = next((f["path"] for f in matches[0]["files"] if f["path"].endswith("_enemies_panorama.gif")), None)
        if rel is None:
            raise ValueError(f"No panorama GIF: {level}")
        file = (library / rel).resolve()
        if not file.is_relative_to(library.resolve()):
            raise ValueError(f"Path outside library: {rel}")
        scores[level] = seam_metrics(file)
    sprites = read("sprites/catalogue.json", [])
    clips = []
    for s in sprites:
        for item in s.get("animations", []):
            for clip in repeated_clips(item.get("steps", [])):
                clips.append({"owner": s["owner"], "id": s["id"], "name": s["name"],
                              "run": item["run"], "slot": item["slot"],
                              "first_frame": item["first_frame"], **clip})
    counts = Counter(len((s.get("animation") or {}).get("stretches", [])) for s in sprites)
    return {"map_entries_by_world": worlds, "missing_map_worlds": [n for n, ids in worlds.items() if not ids],
            "panoramas_with_loop_metadata": len(panoramas), "panorama_loop_risks": risks,
            "creative_loop_closure": creative,
            "seam_metrics": scores, "sprite_owners": len(sprites),
            "joined_reels": sum(n for k, n in counts.items() if k > 1),
            "observed_pose_cycle_candidates": clips,
            "notes": ["Map presence is not map completeness.", "Cut tracks are unverified, not necessarily visible seams.",
                      "Pose cycles are observed candidates, not named actions or complete animations."]}
