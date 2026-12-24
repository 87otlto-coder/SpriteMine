"""Per-asset loop settings for the enemy panoramas, kept as data so that a UI can edit them later.

A spec is a plain dict (JSON friendly), one per object-list entry of a level:

    mode      "cut" | "cycle" | "own_life"
                cut       the recorded frames, cut to the loop (no cycle of its own was found)
                cycle     a repeating part of the recording, found by measuring it (start and length)
                own_life  the whole recording of one life that closes by itself (the Dry Bones walks back to its start)
    start     first recorded frame of the loop (frames since the object was first drawn well inside the view)
    length    number of recorded frames in the loop (0 = to the end of the recording)
    pad_to    hold the last frame until the loop is this long (0 = no hold)
    hold_at   index in the loop of the frame that is held for ``hold`` extra frames (authored: lengthens a wait so that the
              cycle divides the loop); hold 0 = none
    pad_blank hold nothing instead of the last frame: the object is gone until the loop restarts (authored)
    reverse   play the loop backwards (authored)
    phase     start this many frames into the loop, to put objects out of step (authored)
    flip_x    mirror the movement and the picture about the spawn point, so it moves the other way (authored)
    stomp_at  own_life only: life frame of the authored stomp that makes a Dry Bones collapse (null = tuned to fit)

`source` says which part is the game's and which is authored; the tool writes it, a UI only reads it.
"""
from __future__ import annotations

import json
from math import lcm
from pathlib import Path

MODES = ("cut", "cycle", "own_life")
DEFAULTS = {"mode": "cut", "start": 0, "length": 0, "pad_to": 0, "reverse": False, "phase": 0, "flip_x": False,
            "stomp_at": None, "pad_blank": False, "hold_at": 0, "hold": 0}
SCHEMA = 1


def merge(auto: dict, override: dict | None) -> dict:
    """The measured spec with the user's overrides laid over it; unknown keys and modes are refused."""
    spec = {**DEFAULTS, **auto}
    for key, value in (override or {}).items():
        if key in ("source", "object"):
            continue
        if key not in DEFAULTS:
            raise ValueError(f"unknown loop setting {key!r}")
        spec[key] = value
    if spec["mode"] not in MODES:
        raise ValueError(f"unknown loop mode {spec['mode']!r}")
    for key in ("start", "length", "pad_to", "phase", "hold_at", "hold"):
        if not isinstance(spec[key], int) or spec[key] < 0:
            raise ValueError(f"loop setting {key} must be a whole number >= 0")
    return spec


def mirror_frame(frame: dict, pivot_x: int) -> dict:
    """Mirror one recorded frame about a vertical line at world x = pivot_x.

    The view is mirrored with it (camera and sprite positions), so every sprite stays a byte-sized screen position. A sprite
    only partly inside the view cannot be mirrored in a byte and is hidden for that frame."""
    oam = bytearray(frame["oam"])
    for k in range(64):
        if oam[4 * k] >= 0xEF:
            continue
        x = 248 - oam[4 * k + 3]
        if x < 0:
            oam[4 * k] = 0xF0
            continue
        oam[4 * k + 3] = x
        oam[4 * k + 2] ^= 0x40
    out = dict(frame, oam=bytes(oam), camera_x=2 * pivot_x - frame["camera_x"] - 256, x=2 * pivot_x - frame["x"] - 16)
    return out


def apply(frames: list, spec: dict, pivot_x: int | None = None) -> list:
    """The loop of one object: slice, hold, reverse, rotate, mirror (in that order)."""
    spec = merge(spec, None)
    start = spec["start"]
    loop = frames[start:start + spec["length"]] if spec["length"] else frames[start:]
    if not loop:
        raise ValueError("loop is empty: start is past the end of the recording")
    if spec["hold"]:
        at = min(spec["hold_at"], len(loop) - 1)
        loop = loop[:at + 1] + [loop[at]] * spec["hold"] + loop[at + 1:]
    while len(loop) < spec["pad_to"]:
        if spec["pad_blank"]:
            gone = dict(loop[-1], oam=bytes([0xF8, 0, 0, 0] * 64))
            loop = loop + [gone]
        else:
            loop = loop + [loop[-1]]
    if spec["reverse"]:
        loop = loop[::-1]
    if spec["phase"]:
        p = spec["phase"] % len(loop)
        loop = loop[p:] + loop[:p]
    if spec["flip_x"]:
        pivot = frames[0]["x"] + 8 if pivot_x is None else pivot_x
        loop = [mirror_frame(f, pivot) for f in loop]
    return loop


def _pose(frame: dict) -> tuple:
    oam, cx, cy = frame["oam"], frame.get("camera_x", 0), frame.get("camera_y", 0)
    return tuple((oam[4 * k + 1], oam[4 * k + 2], oam[4 * k + 3] + cx - frame["x"], oam[4 * k] + cy - frame["y"])
                 for k in range(64) if oam[4 * k] < 0xEF)


def best_cut(frames: list, length: int, pose_weight: int = 6) -> tuple[int, int]:
    """Start of the ``length`` frame window of a recording whose end meets its start best: the loop plays frames
    ``s .. s+length-1`` and then restarts at ``s``, so the frame that would have come next (``s+length``) should equal frame
    ``s``. Cost: pixels the object is out of place (x, y) plus ``pose_weight`` for each sprite whose tile, attribute or place relative
    to the object differs.
    Returns ``(start, cost)``; ties keep the earliest start, a recording of ``length`` frames or fewer cannot move."""
    if len(frames) <= length:
        return 0, -1
    poses = [_pose(f) for f in frames]

    def cost(s: int) -> int:
        a, b = frames[s], frames[s + length]
        pa, pb = poses[s], poses[s + length]
        mismatch = abs(len(pa) - len(pb)) + sum(u != v for u, v in zip(pa, pb))
        return abs(a["x"] - b["x"]) + abs(a["y"] - b["y"]) + pose_weight * mismatch

    best = min(range(len(frames) - length), key=lambda s: (cost(s), s))
    return best, cost(best)


def cycle_lengths(loops: list, span: int) -> list[int]:
    """The lengths that decide how long the whole loop is, from (mode, length) per object.

    A cut object whose recording ran out early (it walked off, or the game removed it) has no cycle to keep: it starts
    over whenever it ends. Counting it would stretch the loop and cut every other object mid-cycle."""
    lengths = [n for mode, n in loops if mode != "cut" or n >= span]
    return lengths or ([span] if loops else [])


def loop_length(lengths: list, requested: int = 0, cap: int = 2400) -> tuple[int, list]:
    """The length of the whole loop: the requested one, or the smallest that every cycle divides (up to cap).

    Returns it with the indexes of cycles that do not divide it (they restart with a seam)."""
    total = requested or min(lcm(*lengths), cap) if lengths else requested or 1
    return total, [i for i, n in enumerate(lengths) if total % n]


def hidden_cycle(showing: list[int], loop: int) -> dict | None:
    """The loop of an enemy that goes completely out of sight, such as a plant in its pipe.

    ``showing`` is the number of pixels of it on screen in each recorded frame. The loop starts where it first
    disappears and ends at the latest later disappearance that fits in ``loop`` frames, so it holds whole appearances
    only; the rest of the loop it stays out of sight (authored). ``phase`` keeps the recorded frame at the same frame of
    the panorama, so objects keep their timing against each other. None when no whole appearance fits."""
    gone = [i for i, n in enumerate(showing) if n == 0 and (i == 0 or showing[i - 1])]
    ends = [i for i in gone[1:] if i - gone[0] < loop]
    if not ends:
        return None
    start = gone[0]
    return {"mode": "cycle", "start": start, "length": ends[-1] + 1 - start, "pad_to": loop, "phase": -start % loop,
            "source": f"decoded; {len(ends)} whole appearance(s), measured from out of sight to out of sight; "
                      f"authored: it stays out of sight until the loop of {loop} frames ends"}


def load(path: Path) -> dict:
    data = json.loads(Path(path).read_text("utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"unsupported loop config schema {data.get('schema')!r}")
    return data


def dump(path: Path, level: str, total: int, entries: dict) -> None:
    Path(path).write_text(json.dumps({"schema": SCHEMA, "level": level, "loop_frames": total, "entries": entries},
                                     indent=1) + "\n", "utf-8")


def _key(frame: dict) -> int:
    return hash((frame["x"], frame["y"], _pose(frame)))


def find_period(frames: list, t0: int = 200, pmin: int = 100, max_rate: float = 0.055) -> tuple[int, float] | None:
    """The smallest period (``pmin`` or more frames) after which a recording repeats itself, ignoring the first ``t0``
    frames (start-up) and allowing up to ``max_rate`` of the compared frames to differ (a flame flickers a frame or two now
    and then). None when nothing repeats or the object never changes."""
    keys = [_key(f) for f in frames]
    if len(set(keys[t0:])) < 2:
        return None
    for p in range(pmin, len(frames) - t0 - 100):
        n = len(frames) - t0 - p
        bad = sum(1 for t in range(t0, len(frames) - p) if keys[t] != keys[t + p])
        if bad <= max_rate * n:                       # the first period that fits; take the best one right after it
            best = (bad / n, p)
            for q in range(p + 1, min(p + 12, len(frames) - t0 - 100)):
                m = len(frames) - t0 - q
                r = sum(1 for t in range(t0, len(frames) - q) if keys[t] != keys[t + q]) / m
                if r < best[0]:
                    best = (r, q)
            return best[1], best[0]
    return None


def longest_hold(frames: list, start: int, length: int) -> int:
    """Index (within the window) of the last frame of the longest run of identical poses: the wait that can be lengthened."""
    best, run, at = 0, 1, 0
    keys = [_key(f) for f in frames[start:start + length]]
    for i in range(1, len(keys) + 1):
        if i < len(keys) and keys[i] == keys[i - 1]:
            run += 1
            continue
        if run > best:
            best, at = run, i - 1
        run = 1
    return at


def stretch_for(period: int, loop: int, limit: float = 0.08) -> int | None:
    """Extra frames that make a cycle of ``period`` frames divide ``loop``: the largest whole number of turns that fits,
    its length lengthened by at most ``limit``. None when no such length divides the loop."""
    for k in range(loop // period, 0, -1):
        if loop % k == 0:
            extra = loop // k - period
            return extra if extra <= max(2, limit * period) else None
    return None


def choose_loop(periods: list, lengths: list, candidates=(640, 960, 1280)) -> tuple[int, int]:
    """Loop length that every long cycle (``periods``) can be stretched to divide, among ``candidates`` (all multiples of
    the 320-frame authored Mario path). ``lengths`` are the recording lengths: a candidate needs 200 frames of start-up plus
    the loop plus one more. Returns (loop, cycles that still do not close); the first candidate wins ties."""
    best = None
    for loop in candidates:
        if any(n < 200 + loop + 1 for n in lengths):
            continue
        fails = sum(stretch_for(p, loop) is None for p in periods)
        if best is None or fails < best[1]:
            best = (loop, fails)
    return best or (candidates[0], len(periods))


def trigger_starts(watch_x: list, target_x: int, near: int, span: int, settle: int = 260) -> list:
    """Loop frames at which a watched object comes within ``near`` px of ``target_x`` (the first frame of each approach; the
    watched object's x list repeats), leaving ``settle`` frames before the loop ends so the staged object is back at rest."""
    close = [abs(watch_x[g % len(watch_x)] - target_x) <= near for g in range(span)]
    return [g for g in range(span) if close[g] and not close[g - 1] and g <= span - settle]
