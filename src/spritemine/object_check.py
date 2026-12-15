"""Compare a level's decoded object list with where the game itself puts objects.

All functions work on plain data: the rows of an object log written by ``capture_level.lua`` and
the decoded list of a level. Nothing here touches a ROM or an emulator.

An *instance* is one run of an object slot, from the frame its state becomes nonzero until the
slot empties or takes another object id.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from statistics import median

SLOTS = 8
TILE = 16


@dataclass
class Row:
    frame: int
    camera_x: int
    camera_y: int
    mario_x: int
    mario_y: int
    slots: list          # (state, id, x, y) per slot


@dataclass
class Instance:
    slot: int
    ident: int
    first_frame: int
    x: int               # position on the first frame the slot was in use
    y: int
    normal_frame: int | None = None      # first frame in state 2 (normal), if any
    normal_x: int | None = None
    normal_y: int | None = None
    last_frame: int = 0
    states: Counter = field(default_factory=Counter)


def parse_rows(text: str) -> list[Row]:
    """Rows of objects.csv: frame, camera x and y, Mario x and y, then 8 ``state:id:x:y`` groups."""
    rows = []
    for line in text.splitlines()[1:]:
        if not line.strip():
            continue
        parts = line.split(",")
        if len(parts) != 5 + SLOTS:
            raise ValueError(f"object log row has {len(parts)} fields")
        slots = [tuple(int(v) for v in group.split(":")) for group in parts[5:]]
        if any(len(s) != 4 for s in slots):
            raise ValueError("object log slot needs state:id:x:y")
        rows.append(Row(int(parts[0]), *(int(v) for v in parts[1:5]), slots))
    return rows


def instances(rows: list[Row]) -> list[Instance]:
    """Every object the game put in a slot, with the position it first had."""
    found: list[Instance] = []
    current: list[Instance | None] = [None] * SLOTS
    for row in rows:
        for slot, (state, ident, x, y) in enumerate(row.slots):
            now = current[slot]
            if state == 0:
                current[slot] = None
                continue
            if now is None or now.ident != ident:
                now = Instance(slot, ident, row.frame, x, y)
                current[slot] = now
                found.append(now)
            now.last_frame = row.frame
            now.states[state] += 1
            if state == 2 and now.normal_frame is None:
                now.normal_frame, now.normal_x, now.normal_y = row.frame, x, y
    return found


def match(decoded: list[dict], seen: list[Instance], max_x: int = 2 * TILE, max_y: int = 2 * TILE) -> dict:
    """Pair decoded list entries with instances of the same id.

    ``decoded`` entries have ``id``, ``x`` and ``y`` in tiles, as written by the level builder.
    An instance matches an entry when it has the same id and first appeared within ``max_x`` and
    ``max_y`` pixels of the tile corner (x * 16, y * 16). The game spawns an object again when it
    scrolls back into range, so an entry can match several instances; each instance matches one
    entry, the nearest. Anything else is reported as unmatched, not discarded.
    """
    pairs: dict[int, list[Instance]] = {i: [] for i in range(len(decoded))}
    unmatched = []
    for inst in seen:
        best, distance = None, None
        for index, entry in enumerate(decoded):
            if entry["id"] != inst.ident:
                continue
            dx, dy = inst.x - entry["x"] * TILE, inst.y - entry["y"] * TILE
            if abs(dx) > max_x or abs(dy) > max_y:
                continue
            d = abs(dx) + abs(dy)
            if distance is None or d < distance:
                best, distance = index, d
        if best is None:
            unmatched.append(inst)
        else:
            pairs[best].append(inst)
    return {"pairs": pairs, "unmatched": unmatched}


def spawn_offsets(decoded: list[dict], pairs: dict) -> dict[int, tuple[int, int]]:
    """Per object id, the median (dx, dy) in pixels from the tile corner to the first position seen."""
    deltas: dict[int, list] = {}
    for index, found in pairs.items():
        for inst in found:
            deltas.setdefault(decoded[index]["id"], []).append(
                (inst.x - decoded[index]["x"] * TILE, inst.y - decoded[index]["y"] * TILE))
    return {i: (int(median(d[0] for d in v)), int(median(d[1] for d in v))) for i, v in deltas.items()}


def stationary(rows: list[Row], slot: int) -> set[int]:
    """Frames in which a slot's object had the same position as on the frames before and after.

    Sprite memory and object positions are read at different moments of a frame, so only a
    stationary object gives a reliable offset between its position and its sprites.
    """
    frames = set()
    for before, now, after in zip(rows, rows[1:], rows[2:]):
        a, b, c = before.slots[slot], now.slots[slot], after.slots[slot]
        if b[0] != 0 and a[0] != 0 and c[0] != 0 and a[1] == b[1] == c[1] and a[2:] == b[2:] == c[2:]:
            frames.add(now.frame)
    return frames


def mode_anchor(samples: list[tuple[int, int]]) -> tuple[tuple[int, int], int] | None:
    """The most common (dx, dy) and how many samples had it."""
    if not samples:
        return None
    (value, count), = Counter(samples).most_common(1)
    return value, count


def track(rows: list[Row], inst: Instance) -> list[tuple[int, int, int, int]]:
    """(frame, x, y, state) of one instance on each frame it was in use."""
    out = []
    for row in rows:
        if inst.first_frame <= row.frame <= inst.last_frame:
            state, ident, x, y = row.slots[inst.slot]
            if state and ident == inst.ident:
                out.append((row.frame, x, y, state))
    return out


def resting_position(points: list[tuple[int, int, int, int]]) -> tuple[int, int] | None:
    """Where an object that falls and then walks stood: the most common y in normal state.

    Returns (x, y) taken on the first normal-state frame with that y, so x is not the spawn column
    after a long walk. None when the object was never in normal state.
    """
    normal = [p for p in points if p[3] == 2]
    if not normal:
        return None
    y = Counter(p[2] for p in normal).most_common(1)[0][0]
    first = next(p for p in normal if p[2] == y)
    return first[1], y


def raised_y(points: list[tuple[int, int, int, int]]) -> int | None:
    """The smallest y (highest point) an object reached in normal state: a plant fully out of its pipe."""
    normal = [p[2] for p in points if p[3] == 2]
    return min(normal) if normal else None
