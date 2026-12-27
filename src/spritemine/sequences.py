"""Split captured sprite sequences into coherent cycles, only where the capture's own evidence supports it.

The sprite catalogue stores each captured stretch of play as one list of steps (pose, game frames held, object state). For
Mario that stretch mixes walking, jumping, dying and so on. This module cuts a stretch into segments using evidence the
capture recorded and nothing else:

- Mario: the game's own display-frame number (``Player_Frame``), logged every frame by the capture harness in
  ``player.csv``. A segment ends when a third frame value appears. Its action is named only when the reference's
  ``PF_*`` equates (value, range and suit given there) name one action for every value in the segment; otherwise the
  segment keeps the raw values and the candidate names, and ``action`` is null.
- Everything else: the object state recorded with each step (normal, killed, shelled...).
- Mario, when the run's ``player.csv`` has the ``flipbits``, ``xvel`` and ``inair`` columns: facing from
  ``Player_FlipBits`` (the reference documents $00 as facing left and $40 as facing right) and whether Mario was moving
  (``Player_XVel`` not zero). A walk base frame with no movement is ``stand``, not ``walk``.
- Otherwise orientation is ``native`` or ``mirrored`` from the pose's sprite flip flags, which is a hardware flip, not
  proof of which way the character faced.

Entries with no captured sequence, and stretches without a Player_Frame log, are reported, not guessed.
The table of Player_Frame values below restates the numeric equates of the reference disassembly (values only, no source).
"""
from __future__ import annotations

import csv
import statistics
from collections import Counter
from pathlib import Path

SCHEMA = 1
MAX_STEPS = 240            # steps kept per exported sequence (it was 24, which cut 15 player cycles mid-cycle)
PF_LAG = 1                 # Player_Frame is logged one frame before the pose it names is drawn (checked on the capture)
S, B, X = {"small"}, {"big", "fire", "hammer"}, {"raccoon", "frog", "tanooki"}
NS = B | X
ANY = S | NS


def _r(a: int, b: int) -> set[int]:
    return set(range(a, b + 1))


# (action, {suits}, values, only_in_water, reference equate)
_TABLE = [
    ("walk", S, {0x3E, 0x3F}, False, "PF_WALKSMALL_BASE"), ("walk", B, _r(0x0C, 0x0E), False, "PF_WALKBIG_BASE"),
    ("walk", X, _r(0x00, 0x02), False, "PF_WALKSPECIAL_BASE"),
    ("run", S, {0x4C, 0x4D}, False, "PF_RUNSMALL_BASE"), ("run", NS, _r(0x39, 0x3B), False, "PF_RUNBIG_BASE"),
    ("jump", S, {0x40, 0x4E}, False, "PF_JUMPFALLSMALL/PF_FASTJUMPFALLSMALL"),
    ("jump", NS, {0x4F, 0x38, 0x06}, False, "PF_JUMPBIG/PF_FASTJUMPBIG/PF_FALLBIG"), ("jump", {"raccoon"}, {0x50}, False, "PF_JUMPRACCOON"),
    ("skid", S, {0x41}, False, "PF_SKID_SMALL"), ("skid", NS, {0x30}, False, "PF_SKID_BIG"),
    ("kick", S, {0x42}, False, "PF_KICK_SMALL"), ("kick", NS, {0x2D}, False, "PF_KICK_BIG"),
    ("die", ANY, {0x4B}, False, "PF_DIE"),
    ("slide", S, {0x33}, False, "PF_SLIDE_SMALL"), ("slide", NS, {0x31}, False, "PF_SLIDE_BIG"),
    ("climb", S, {0x4A}, False, "PF_CLIMB_SMALL"), ("climb", {"frog"}, {0x28}, False, "PF_CLIMB_FROG"),
    ("climb", B | {"raccoon", "tanooki"}, {0x2C}, False, "PF_CLIMB_BIG"),
    ("statue", {"tanooki"}, {0x1E}, False, "PF_STATUE"),
    ("duck", NS - {"raccoon"}, {0x0F}, False, "PF_DUCK_NOTRACCOON"), ("duck", {"raccoon"}, {0x07}, False, "PF_DUCK_RACCOON"),
    ("swim", S, {0x46, 0x47, 0x48, 0x49}, True, "PF_SWIMACTIVE_SMALL/PF_SWIMIDLE_SMALL"),
    ("swim", NS - {"frog"}, {0x34, 0x35, 0x36, 0x3C, 0x3D}, True, "PF_SWIMACTIVE_BIG/PF_SWIMIDLE_BIG"),
    ("swim", {"frog"}, _r(0x12, 0x14) | _r(0x1F, 0x26), True, "PF_FROGSWIM_*"),
    ("tail-attack", {"raccoon", "tanooki"}, {0x03, 0x04, 0x05, 0x09}, False, "PF_TAILATKGROUND/INAIR"),
    ("tail-wag", {"raccoon", "tanooki"}, {0x08, 0x0A, 0x36, 0x37, 0x38}, False, "PF_TAILWAGFALL/FLY"),
    ("frog-hop", {"frog"}, {0x15, 0x16, 0x17}, False, "PF_FROGHOP_BASE"),
    ("enter-pipe", S, {0x32}, False, "PF_INPIPE_SMALL"), ("enter-pipe", NS, {0x05}, False, "PF_INPIPE_BIG"),
    ("kuribo-shoe", S, {0x43}, False, "PF_KURIBO_SMALL/PF_INPIPE_SMALLKURIBO"), ("kuribo-shoe", NS, {0x18}, False, "PF_KURIBO_BIG"),
    ("grow", ANY, {0x0B, 0x27}, False, "PF_MIDGROW_*"),
    ("hold-object", S, {0x2E, 0x2F}, False, "PF_HOLDSMALL_BASE"), ("hold-object", NS, _r(0x29, 0x2B), False, "PF_HOLDBIG_BASE"),
    ("throw", {"fire", "hammer"}, {0x0E, 0x10, 0x11, 0x34, 0x35, 0x36}, False, "PF_THROWONGROUND/INAIR"),
    ("somersault", ANY, _r(0x1A, 0x1D), False, "PF_SOMERSAULT_BASE"),
]


def value_actions(value: int, suit: str, water: bool) -> dict[str, str]:
    """{action: equate} the reference allows for this Player_Frame value, suit and place (swim values only in water runs)."""
    out = {}
    for action, suits, values, only_water, equate in _TABLE:
        if value in values and suit in suits and (water or not only_water):
            out.setdefault(action, equate)
    return out


def pose_orientation(pose: dict) -> str:
    flips = [bool(s.get("flip_h")) for s in pose.get("sprites", [])]
    return "mirrored" if flips and sum(flips) * 2 > len(flips) else "native"


def read_player_log(path: Path) -> dict[int, int]:
    with open(path, newline="", encoding="utf-8") as f:
        return {int(r["frame"]): int(r["player_frame"]) for r in csv.DictReader(f)}


def read_player_motion(path: Path) -> dict[int, tuple[int, int, int]] | None:
    """{frame: (Player_FlipBits, signed Player_XVel, Player_InAir)}, or None for an older log without those columns."""
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows or "flipbits" not in rows[0]:
        return None
    return {int(r["frame"]): (int(r["flipbits"]), int(r["xvel"]) - 256 if int(r["xvel"]) > 127 else int(r["xvel"]),
                              int(r["inair"])) for r in rows}


def facing_of(flip_bits: int) -> str:
    """The reference: Player_FlipBits is $00 for facing left and $40 for facing right."""
    return "right" if flip_bits & 0x40 else "left"


def _dominant(values: list) -> tuple[int | None, float]:
    vals = [v for v in values if v is not None]
    if not vals:
        return None, 0.0
    v, n = Counter(vals).most_common(1)[0]
    return v, n / len(values)


def segment(keys: list, max_values: int = 2) -> list[tuple[int, int]]:
    """[start, end) step ranges: the longest runs of consecutive steps whose keys hold at most ``max_values`` distinct values."""
    out, i = [], 0
    while i < len(keys):
        seen, j = {keys[i]}, i + 1
        while j < len(keys) and (keys[j] in seen or len(seen) < max_values):
            seen.add(keys[j])
            j += 1
        out.append((i, j))
        i = j
    return out


def segment_actions(sets: list[frozenset]) -> list[tuple[int, int, frozenset]]:
    """[start, end, shared actions): runs of steps whose allowed-action sets keep a non-empty common part."""
    out, i = [], 0
    while i < len(sets):
        running, j = sets[i], i + 1
        while j < len(sets) and running & sets[j]:
            running = running & sets[j]
            j += 1
        out.append((i, j, running))
        i = j
    return out


# Actions the game turns round inside on purpose: the tail attack flips Mario's facing twice (Player_TailAttackAnim, at counters $0B and $03),
# so splitting its 18 frames at each facing change cuts one attack into three pieces.
KEEP_WHOLE = {"tail-attack"}


def _orient_split(ranges, orients, whole=()):
    out = []
    for a, b in ranges:
        if (a, b) in whole:
            out.append((a, b))
            continue
        start = a
        for k in range(a + 1, b):
            if orients[k] != orients[k - 1]:
                out.append((start, k))
                start = k
        out.append((start, b))
    return out


def split_animation(record: dict, anim: dict, log: dict[int, int] | None, water: bool, suit: str | None = None,
                    motion: dict | None = None) -> tuple[list[dict], str | None]:
    """Segments of one captured stretch as dicts, plus a reason when it could not be split by Player_Frame."""
    steps, poses = anim["steps"], record["poses"]
    orient = [pose_orientation(poses[s["pose"]]) for s in steps]
    player = record["owner"] == "player"
    keys, pf, why = [], [], None
    if player and log is None:
        why = "no Player_Frame log for this run, so the stretch is only split by orientation"
    f = anim["first_frame"]
    spans = []
    for s in steps:
        spans.append((f, s["frames"]))
        f += s["frames"]
    for (start, n), s in zip(spans, steps):
        if player and log is not None:
            v, share = _dominant([log.get(t) for t in range(start - PF_LAG, start - PF_LAG + n)])
            pf.append(v)
            keys.append(v)
        else:
            pf.append(None)
            keys.append(s.get("object_state"))
    facing, moving = [None] * len(steps), [None] * len(steps)
    if player and log is not None and motion:
        for k, (start, n) in enumerate(spans):
            window = [motion.get(t) for t in range(start - PF_LAG, start - PF_LAG + n)]
            window = [w for w in window if w]
            if window:
                facing[k] = facing_of(Counter(w[0] & 0x40 for w in window).most_common(1)[0][0])
                moving[k] = sum(1 for w in window if w[1] != 0) * 2 >= len(window)
        orient = [facing[k] or orient[k] for k in range(len(steps))]
    shared = {}
    if player and log is not None:
        sets = [frozenset(value_actions(v, suit or "", water)) or frozenset({f"?0x{v:02X}" if v is not None else "?"}) for v in pf]
        sets = [frozenset("stand" if (a == "walk" and moving[k] is False) else a for a in st) for k, st in enumerate(sets)]
        triples = segment_actions(sets)
        whole = {(a, b) for a, b, r in triples if r and set(r) <= KEEP_WHOLE}
        ranges = _orient_split([(a, b) for a, b, _ in triples], orient, whole)
        shared = {(a, b): r for a, b, r in triples}
    else:
        ranges = _orient_split(segment(keys, 1), orient)
    segs = []
    for a, b in ranges:
        seg_steps = steps[a:b]
        vals = sorted({pf[k] for k in range(a, b) if pf[k] is not None})
        segs.append({"facing": facing[a], "moving": moving[a],
                     "steps": [{"pose": s["pose"], "frames": s["frames"], "object_state": s.get("object_state")} for s in seg_steps], "orientation": orient[a],
                     "player_frames": vals, "object_states": sorted({s.get("object_state") for s in seg_steps if s.get("object_state")}),
                     "shared_actions": sorted(next((r for (x, y), r in shared.items() if x <= a < y), ())),
                     "run": anim["run"], "first_frame": spans[a][0], "frames": sum(s["frames"] for s in seg_steps)})
    return segs, why


def label(seg: dict, suit: str | None, water: bool) -> tuple[str | None, dict]:
    """(action, evidence). The action is set only when every Player_Frame value allows exactly one shared action."""
    if not seg["player_frames"]:
        return None, {}
    per = {v: value_actions(v, suit or "", water) for v in seg["player_frames"]}
    ev = {f"0x{v:02X}": sorted(a.values()) for v, a in per.items()}
    common = {a for a in seg.get("shared_actions", []) if not a.startswith("?")}
    return (sorted(common)[0] if len(common) == 1 else None), ev


def _tiles(record: dict, poses) -> set:
    out = set()
    for n in poses:
        for sp in record["poses"][n].get("sprites", []):
            out.add((sp.get("chr_offset_top"), sp.get("chr_offset_bottom")))
    return out


def _name_from_routine(name: str, seq: dict) -> None:
    from . import object_evidence
    ev = object_evidence.name_sequence(name, seq)
    if ev:
        seq["action"], seq["action_basis"] = ev["action"], "routine+capture"
        seq["evidence"] = {"routine": ev["routine"], "rule": ev["rule"], "expected_hold": ev["hold"], "expected_period": ev["period"],
                           "capture_agrees": "pose count and hold length match the routine"}


def _sequence_of(seg: dict, action, ev: dict, key: tuple, items: list, variant: int, min_cycle_steps: int = 4) -> dict:
    n = len(seg["steps"])
    distinct = len({s["pose"] for s in seg["steps"]})
    kind = "cycle" if n >= min_cycle_steps and distinct >= 2 else ("hold" if distinct == 1 else "short")
    holds: dict[int, list] = {}
    for s in seg["steps"]:
        holds.setdefault(s["pose"], []).append(s["frames"])
    return {"kind": kind, "action": action, "variant": variant,
            "action_basis": "reference-equate" if action else "none",
            "player_frames": [f"0x{v:02X}" for v in seg["player_frames"]], "object_states": seg["object_states"],
            "orientation": seg["orientation"], "frame_actions": ev,
            "orientation_basis": "Player_FlipBits" if seg.get("facing") else "sprite-flip",
            "candidate_actions": [a for a in seg["shared_actions"] if not a.startswith("?")],
            "poses": list(dict.fromkeys(s["pose"] for s in seg["steps"])),
            "typical_hold_frames": {str(p): int(statistics.median(h)) for p, h in holds.items()},
            "steps": seg["steps"][:MAX_STEPS], "occurrences": len(items), "runs": sorted({it[0]["run"] for it in items}),
            "exemplar": {"run": seg["run"], "first_frame": seg["first_frame"], "frames": seg["frames"]}}


def build_sequences(record: dict, logs: dict[str, dict[int, int]] | None = None, min_cycle_steps: int = 4,
                    motion: dict[str, dict] | None = None) -> dict:
    """Coherent sequences of one catalogue record, plus what could not be split and why."""
    logs = logs or {}
    suit = record["name"] if record["owner"] == "player" else None
    groups: dict = {}
    notes = []
    for anim in record.get("animations", []):
        water = "water" in anim["run"]
        segs, why = split_animation(record, anim, logs.get(anim["run"]), water, suit, (motion or {}).get(anim["run"]))
        if why:
            notes.append({"run": anim["run"], "reason": why})
        for seg in segs:
            action, ev = label(seg, suit, water)
            key = (tuple(seg["shared_actions"]), tuple(seg["object_states"]), seg["orientation"],
                   tuple(seg["player_frames"]) if not action else ())
            groups.setdefault(key, []).append((seg, action, ev))
    out = []
    for key, items in groups.items():
        seg, action, ev = max(items, key=lambda it: (len(it[0]["steps"]), it[0]["frames"]))
        out.append(_sequence_of(seg, action, ev, key, items, 0, min_cycle_steps))
        if record["owner"] != "player":
            _name_from_routine(record["name"], out[-1])
        # Other captured stretches of the same action/state/facing that show poses the first one does not (the game reuses a
        # state for several animations, or a stretch began part way through): each becomes its own variant, in captured order.
        covered = {s_["pose"] for s_ in seg["steps"]}
        rest = sorted((it for it in items if it[0] is not seg), key=lambda it: (-len({s_["pose"] for s_ in it[0]["steps"]}), it[0]["run"]))
        variant = 0
        while rest:
            best = max(rest, key=lambda it: (len({s_["pose"] for s_ in it[0]["steps"]} - covered), len(it[0]["steps"])))
            poses = {s_["pose"] for s_ in best[0]["steps"]}
            rest.remove(best)
            if len(poses) < 2 or not poses - covered:
                continue
            variant += 1
            covered |= poses
            out.append(_sequence_of(best[0], best[1], best[2], key, [best], variant, min_cycle_steps))
            out[-1]["variant_tiles"] = ("other CHR tiles than the first sequence" if _tiles(record, poses) - _tiles(record, {s_["pose"] for s_ in seg["steps"]})
                                        else "same CHR tiles as the first sequence")
            if record["owner"] != "player":
                _name_from_routine(record["name"], out[-1])
    out.sort(key=lambda s: (-(s["kind"] == "cycle"), -s["occurrences"], -len(s["steps"])))
    for i, s in enumerate(out):
        s["id"] = f"{record['name']}.{i:02d}"
    return {"name": record["name"], "owner": record["owner"], "object_id": record.get("id"), "sequences": out,
            "notes": notes, "stretches": len(record.get("animations", []))}


def build_all(catalogue: list[dict], work: Path | None = None) -> dict:
    """Sequences for every record. ``work`` is the sprite run's work folder (``<run>/player.csv`` logs), optional."""
    logs, motion = {}, {}
    if work:
        for p in Path(work).glob("*/player.csv"):
            logs[p.parent.name] = read_player_log(p)
            m = read_player_motion(p)
            if m:
                motion[p.parent.name] = m
    records, no_seq = [], []
    for r in catalogue:
        if not r.get("animations"):
            no_seq.append({"name": r["name"], "owner": r["owner"], "poses": len(r.get("poses", [])),
                           "reason": "no captured stretch with two or more poses"})
            continue
        records.append(build_sequences(r, logs, motion=motion))
    kinds = Counter(s["kind"] for rec in records for s in rec["sequences"])
    named = sum(1 for rec in records for s in rec["sequences"] if s["action"])
    return {"schema": SCHEMA, "summary": {"records": len(records), "without_sequence": len(no_seq), "sequences": sum(kinds.values()),
                                          "by_kind": dict(kinds), "player_sequences_named_by_reference": named,
                                          "player_logs_used": len(logs),
                                          "player_logs_with_facing": len(motion)},
            "records": records, "without_sequence": no_seq,
            "method": "Segments by Player_Frame (players) or object state (others), then orientation; see sequences.py"}


def closed_loop(steps: list[dict], keep: float = 0.5) -> tuple[int, int] | None:
    """(i, j) such that steps[i:j] ends where it began (steps[j] shows the same pose as steps[i]), the longest by game frames.

    A captured stretch can begin or end part way through a cycle, so played in a loop it jumps at the seam. Cutting to a closed stretch
    keeps the captured order and ticks. None when no such stretch keeps at least ``keep`` of the frames (the stretch is left whole).
    """
    total = sum(x["frames"] for x in steps)
    best = None
    pre = [0]
    for x in steps:
        pre.append(pre[-1] + x["frames"])
    for i in range(len(steps)):
        for j in range(i + 2, len(steps)):
            if steps[j]["pose"] == steps[i]["pose"] and len({x["pose"] for x in steps[i:j]}) >= 2:
                frames = pre[j] - pre[i]
                if best is None or frames > best[0]:
                    best = (frames, i, j)
    if best is None or best[0] < keep * total or (best[1] == 0 and best[2] >= len(steps) - 1):
        return None
    return best[1], best[2]


def exportable(seq: dict, owner: str | None = None) -> bool:
    """A sequence worth exporting as its own animation: a cycle, or anything the reference names that shows two poses or more."""
    return (seq["kind"] == "cycle" or (bool(seq["action"]) and len(seq["poses"]) >= 2)
            or (owner != "player" and seq["kind"] == "short" and len(seq["poses"]) >= 2))


def as_stretches(rec: dict) -> list[dict]:
    """The exportable sequences of one sequences.json record in the shape animbundle reads (``steps``, ``run`` ...)."""
    out = []
    for s in rec["sequences"]:
        if not exportable(s, rec.get("owner")):
            continue
        what = s["action"] or (f"{s['kind']}, {len(s['poses'])} poses" if rec.get("owner") != "player" else "unlabelled")
        title = what + (f" ({s['orientation']})")
        if s.get("variant"):
            title += f" variant {s['variant'] + 1}" + (", other tiles" if s.get("variant_tiles", "").startswith("other") else "")
        if s["object_states"] and s["object_states"] != ["normal"]:
            title += " " + "/".join(s["object_states"])
        steps, trim = s["steps"], None
        if rec.get("owner") != "player" and s["kind"] == "cycle" and steps[0]["pose"] != steps[-1]["pose"]:
            cut = closed_loop(steps)
            if cut:
                steps, trim = steps[cut[0]:cut[1]], {"from_step": cut[0], "to_step": cut[1], "of_steps": len(s["steps"])}
        out.append({"steps": steps, "run": s["exemplar"]["run"], "first_frame": s["exemplar"]["first_frame"],
                    "frames": sum(x["frames"] for x in steps), "slot": None,
                    "_split": {"id": s["id"], "title": title, "kind": s["kind"], "action": s["action"],
                               "action_basis": s["action_basis"], "orientation": s["orientation"],
                               "orientation_basis": s.get("orientation_basis"),
                               "player_frames": s["player_frames"], "object_states": s["object_states"],
                               "occurrences": s["occurrences"], "evidence": s.get("evidence"), "variant": s.get("variant", 0),
                               "variant_tiles": s.get("variant_tiles"), "loop_trim": trim}})
    if rec.get("owner") == "player":
        out += _mirrored_counterparts(out)
    return out


# Actions whose pictures the game makes for the other facing only by setting Player_FlipBits (it has one set of poses for both
# facings). When only one facing was captured, the other is the same steps with every picture mirrored, labelled as derived.
MIRROR_ACTIONS = {"tail-attack", "tail-wag"}
_OPPOSITE = {"left": "right", "right": "left"}


def _mirrored_counterparts(stretches: list[dict]) -> list[dict]:
    have = {(s["_split"]["action"], s["_split"]["orientation"]) for s in stretches}
    out = []
    for s in stretches:
        sp = s["_split"]
        opposite = _OPPOSITE.get(sp["orientation"])
        if sp["action"] in MIRROR_ACTIONS and opposite and (sp["action"], opposite) not in have:
            have.add((sp["action"], opposite))
            out.append({**s, "_mirror": True,
                        "_split": {**sp, "id": sp["id"] + ".mirrored", "title": f"{sp['action']} ({opposite})",
                                   "orientation": opposite, "orientation_basis": "derived: mirrored from the captured " + sp["orientation"],
                                   "derived_from": sp["id"], "occurrences": 0}})
    return out
