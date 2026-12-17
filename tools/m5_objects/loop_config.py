"""Per-asset loop settings for the enemy panoramas, kept as data so that a UI can edit them later.

A spec is a plain dict (JSON friendly), one per object-list entry of a level:

    mode      "cut" | "cycle" | "own_life"
                cut       the recorded frames, cut to the loop (no cycle of its own was found)
                cycle     a repeating part of the recording, found by measuring it (start and length)
                own_life  the whole recording of one life that closes by itself (the Dry Bones walks back to its start)
    start     first recorded frame of the loop (frames since the object was first drawn well inside the view)
    length    number of recorded frames in the loop (0 = to the end of the recording)
    pad_to    make the loop this long (0 = leave it as it is)
    pad       "hold": hold the last frame to pad_to; "repeat": repeat the whole loop as many times as fit in pad_to, then hold
              the last frame for the remainder (a plant's natural cycle, played again and again)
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
DEFAULTS = {"mode": "cut", "start": 0, "length": 0, "pad_to": 0, "pad": "hold", "reverse": False, "phase": 0, "flip_x": False,
            "stomp_at": None}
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
    if spec["pad"] not in ("hold", "repeat"):
        raise ValueError(f"unknown pad mode {spec['pad']!r}")
    for key in ("start", "length", "pad_to", "phase"):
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
    if spec["pad"] == "repeat" and spec["pad_to"] >= len(loop):
        loop = loop * (spec["pad_to"] // len(loop))
    while len(loop) < spec["pad_to"]:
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


def loop_length(lengths: list, requested: int = 0, cap: int = 2400) -> tuple[int, list]:
    """The length of the whole loop: the requested one, or the smallest that every cycle divides (up to cap).

    Returns it with the indexes of cycles that do not divide it (they restart with a seam)."""
    total = requested or min(lcm(*lengths), cap) if lengths else requested or 1
    return total, [i for i, n in enumerate(lengths) if total % n]


def load(path: Path) -> dict:
    data = json.loads(Path(path).read_text("utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"unsupported loop config schema {data.get('schema')!r}")
    return data


def dump(path: Path, level: str, total: int, entries: dict) -> None:
    Path(path).write_text(json.dumps({"schema": SCHEMA, "level": level, "loop_frames": total, "entries": entries},
                                     indent=1) + "\n", "utf-8")
