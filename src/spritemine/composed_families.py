"""Composed-room plans for objects that are neither walkers nor plants: hoppers, fliers, swimmers, jumpers, platforms.

Every plan is built from the game's own recording of the object (its routine run on ``spritemine.cpu6502`` over the decoded
level, with the authored Mario path of the panoramas). Nothing here invents a path. Three rules, tried in this order:

``cycle``   the recording closes by itself (the last frame is followed by the first like any other step): it is the cycle.
            Fixed-path fliers, Roto-Discs, platforms, jumpers that leave from and return to their start. Decoded.
``stride``  the recording repeats a *stride*: the same picture at the same height with the same vertical speed after
            ``L`` frames, moved sideways by ``dx`` (a hop, a swim stroke, a wing beat). The stride is repeated from one
            end of the object's region to the other and back, the picture mirrored on the way back, like the walkers.
            Region: the ground it hops on, the liquid it swims or jumps in, or the free air around its start.
            The stride and its speed are decoded; the turns, the region limits and the return are authored.
``pingpong`` the recording plays forward and then backward (pictures turned to face the way they travel when the picture
            shows that): authored closure of a path that does not repeat, such as a Boo following the authored Mario.
Anything else: a still (the first drawn picture, authored) or nothing, with the reason.

The functions take plain data (frames with ``x``, ``y``, ``image``, ``offset`` and a picture ``key``), so they run on
synthetic pictures in tests.
"""
from __future__ import annotations

import collections
from typing import Callable

from PIL import Image

# families by object name: (family, words). The first word list that matches wins.
EXCLUDED = (
    ("boss", ("BOSS_", "BOOMBOOM", "BOWSER")),
    ("controller or spawner (not drawn, or draws only through other objects)",
     ("AUTOSCROLL", "PIPEWAYCONTROLLER", "BONUSCONTROLLER", "CANCELEVENT", "CLOUDSINBG", "TREASURE", "TOADANDKING",
      "WARPHIDE", "WATERCURRENT", "CHEEPCHEEPBEGIN", "GREENCHEEPBEGIN", "LAKITUFLEE", "BIGBERTHABIRTHER", "ENDLEVELCARD",
      "PSWITCHDOOR", "AIRSHIPANCHOR", "BIGQBLOCK", "TORNADO", "CFIRE_GOOMBAPIPE")),
)
FAMILIES = (
    ("cannon", ("CFIRE_",)),
    ("jumper", ("PODOBOO", "CHEEPCHEEPHOPPER", "CHEEPCHEEPPOOL2POOL", "LAVALOTUS")),
    ("swimmer", ("GREENCHEEP", "BLOOPER", "CHARGINGCHEEPCHEEP", "BIGBERTHA")),
    ("hopper", ("PARATROOPAGREENHOP", "NIPPERHOPPING", "BIGGREENHOPPER", "PARAGOOMBA", "BOBOMB", "HOTFOOT", "NIPPER")),
    ("chaser", ("BOO", "PARABEETLE", "LAKITU", "FIRECHOMP", "BUSTERBEATLE", "ROCKYWRENCH", "ENEMYSUN", "CHAINCHOMP", "PATOOIE")),
    ("platform", ("PLATFORM", "OSCILLATING", "TWIRLING", "BOLTLIFT", "WOODENPLAT", "INVISIBLELIFT", "CLOUDPLATFORM")),
    ("fixed flier", ("FLYING", "ROTODISC", "THWOMP", "FIREJET", "PILEDRIVER", "AIRSHIPPROP", "BOOSTRETCH", "FIRESNAKE", "SPIKE")),
    ("thrower", ("HAMMERBRO", "BOOMERANGBRO", "HEAVYBRO", "FIREBRO")),
)


def classify(name: str | None) -> tuple[str, str | None]:
    """``(family, reason it stays out)``; the reason is ``None`` for families that are composed."""
    n = name or ""
    for reason, words in EXCLUDED:
        if any(w in n for w in words):
            return ("excluded", reason)
    for family, words in FAMILIES:
        if any(w in n for w in words):
            return (family, None)
    return ("other", None)


# ---------------------------------------------------------------- geometry

def body_box(image: Image.Image | None, offset, x: int, y: int):
    """World box ``(x0, y0, x1, y1)`` (x1, y1 exclusive) of the pixels drawn, or ``None``."""
    if image is None:
        return None
    box = image.getchannel("A").getbbox() if image.mode == "RGBA" else image.getbbox()
    if box is None:
        return None
    return (x + offset[0] + box[0], y + offset[1] + box[1], x + offset[0] + box[2], y + offset[1] + box[3])


def liquid_cells(grid, tileset: int, tables: dict) -> set:
    """Cells ``(column, row)`` of a decoded level grid whose tile is liquid in this tileset (``tables``: tileset -> tile ids;
    the string ``"all"`` makes every cell liquid, the underwater tileset)."""
    ids = tables.get(tileset)
    if ids is None:
        return set()
    if ids == "all":
        return {(c, r) for r, row in enumerate(grid) for c in range(len(row))}
    return {(c, r) for r, row in enumerate(grid) for c, t in enumerate(row) if t in ids}


def liquid_span(liquid: set, column: int, row: int, columns: int) -> tuple[int, int] | None:
    """Columns ``(first, last)`` of the unbroken run of liquid cells in ``row`` that contains ``column``, else ``None``."""
    if (column, row) not in liquid:
        return None
    a = b = column
    while a > 0 and (a - 1, row) in liquid:
        a -= 1
    while b < columns - 1 and (b + 1, row) in liquid:
        b += 1
    return a, b


# ---------------------------------------------------------------- closure tests

def step_size(frames: list) -> float:
    xs = [abs(b["x"] - a["x"]) + abs(b["y"] - a["y"]) for a, b in zip(frames, frames[1:])
          if a["x"] < 0xFF00 and b["x"] < 0xFF00]
    return max(xs) if xs else 0


def wrap_closes(frames: list, keys: list, slack: int = 2) -> bool:
    """The last frame is followed by the first like an ordinary step: the jump is no larger than the largest step of the loop
    plus ``slack`` px, and the picture pair (last, first) occurs inside the loop (or is the same picture)."""
    if len(frames) < 2:
        return False
    if keys[-1] == "empty" and keys[0] == "empty":      # out of sight across the wrap (a jumper under the surface): no jump to see
        return True
    a, b = frames[-1], frames[0]
    jump = abs(a["x"] - b["x"]) + abs(a["y"] - b["y"])
    if jump > step_size(frames) + slack:
        return False
    pairs = set(zip(keys, keys[1:]))
    return keys[-1] == keys[0] or (keys[-1], keys[0]) in pairs


def moves(frames: list, minimum: int = 3) -> bool:
    """Whether the object's position changes (a picture that changes in place is not movement)."""
    xs = [f["x"] for f in frames if f["x"] < 0xFF00]
    ys = [f["y"] for f in frames]
    return bool(xs) and (max(xs) - min(xs) >= minimum or max(ys) - min(ys) >= minimum)


def find_stride(frames: list, keys: list, min_len: int = 6, max_len: int = 320, min_dx: int = 2):
    """The most common stride ``(a, b)`` of the recording: frames ``a`` and ``b`` show the same picture at the same height
    with the same vertical speed, ``b - a`` frames apart, and x only moves one way between them (by ``min_dx`` px or more).
    ``None`` when no such pair exists. Returns ``{"a", "b", "length", "dx", "sign", "count"}``."""
    n = len(frames)
    xs, ys = [f["x"] for f in frames], [f["y"] for f in frames]
    index: dict = collections.defaultdict(list)
    for i in range(n - 1):
        if keys[i] != "empty" and xs[i] < 0xFF00:
            index[(keys[i], ys[i], ys[i + 1] - ys[i])].append(i)
    found = collections.defaultdict(list)
    for occurrences in index.values():
        for a, b in zip(occurrences, occurrences[1:]):
            length, dx = b - a, xs[b] - xs[a]
            if not (min_len <= length <= max_len) or abs(dx) < min_dx:
                continue
            sign = 1 if dx > 0 else -1
            if any((xs[i + 1] - xs[i]) * sign < 0 or xs[i + 1] >= 0xFF00 for i in range(a, b)):
                continue
            found[(length, dx)].append(a)
    if not found:
        return None
    (length, dx), starts = max(found.items(), key=lambda kv: (len(kv[1]), -kv[0][0]))
    return {"a": starts[0], "b": starts[0] + length, "length": length, "dx": dx, "sign": 1 if dx > 0 else -1, "count": len(starts)}


MAX_LEG_PX = 320          # authored: a stride patrol covers at most this much ground each way (about one screen and a quarter)
PING_FRAMES = 360         # authored: a forward-and-backward path uses at most this many recorded frames each way
MIN_CYCLE = 24            # a repeat shorter than this is a coincidence of two frames, not a cycle


def best_window(frames: list, keys: list, tol: int = 1, min_len: int = MIN_CYCLE, max_len: int = 480, share: float = 0.9):
    """``(s, t)``: the shortest repeat of the recording. Frame ``t`` is in the state of frame ``s`` (same picture, position
    within ``tol`` px, same vertical speed) and at least ``share`` of the loop repeats itself after ``t - s`` frames."""
    n = len(frames)
    xs, ys = [f["x"] for f in frames], [f["y"] for f in frames]
    best = None
    for length in range(min_len, min(max_len, n - 1) + 1):
        same = 0
        total = n - length
        for i in range(total):
            same += (keys[i] == keys[i + length] and abs(xs[i] - xs[i + length]) <= tol and abs(ys[i] - ys[i + length]) <= tol)
        if same >= share * total and total >= min_len:
            return 0, length
    return best


# ---------------------------------------------------------------- plans

def mirror_frame(f: dict, mirror: Callable) -> dict:
    """The frame turned around (picture and its front and behind parts); its key gets an ``m:`` prefix."""
    out = dict(f)
    if f.get("image") is not None:
        out["image"], out["offset"] = mirror(f["image"], tuple(f["offset"]))
    for part in ("front", "behind"):
        if f.get(part) is not None:
            out[part], out[part + "_offset"] = mirror(f[part], tuple(f[part + "_offset"]))
    out["key"] = "m:" + f["key"]
    return out


def _pose(frame: dict):
    return (frame["image"], tuple(frame["offset"]))


def cycle_plan(frames: list, keys: list) -> dict:
    """The whole loop as the cycle (positions and pictures of every frame)."""
    return {"kind": "cycle", "frames": [dict(f, key=k) for f, k in zip(frames, keys)]}


def still_plan(frames: list, keys: list, reason: str) -> dict | None:
    i = next((t for t, k in enumerate(keys) if k != "empty"), None)
    if i is None:
        return None
    return {"kind": "still", "frame": dict(frames[i], key=keys[i]), "reason": reason}


def pingpong_plan(frames: list, keys: list, mirror: Callable) -> dict:
    """Forward then backward. The backward half uses the mirrored pictures, so a picture turned to face the way it moves
    still does (a flier that is symmetric looks the same either way)."""
    frames, keys = frames[:PING_FRAMES], keys[:PING_FRAMES]
    fwd = [dict(f, key=k) for f, k in zip(frames, keys)]
    back = [mirror_frame(dict(f, key=k), mirror) for f, k in zip(reversed(frames[1:-1]), reversed(keys[1:-1]))]
    return {"kind": "cycle", "frames": fwd + back, "pingpong": True}


def has_hops(frames: list, amplitude: int = 4, minimum: int = 2) -> bool:
    """The height goes up and comes down at least ``minimum`` times by ``amplitude`` px or more: something under gravity (a hopper, a
    Fire Snake). Played backwards, such a path lands on the wrong end, so it is never reversed."""
    ys = [f["y"] for f in frames if f["x"] < 0xFF00]
    turns, last, ref = 0, 0, ys[0] if ys else 0
    for y in ys:
        if last >= 0 and y <= ref - amplitude:
            turns += last >= 0 and ref != y and last == 1
            last, ref = -1, y
        elif last <= 0 and y >= ref + amplitude:
            last, ref = 1, y
            turns += 1
        elif (last == -1 and y < ref) or (last == 1 and y > ref):
            ref = y
    return turns >= minimum


def turnaround_cuts(frames: list, keys: list, min_len: int = MIN_CYCLE, max_len: int = PING_FRAMES) -> list:
    """Every ``c``, longest first, with frame ``c`` in the state of frame 0 (same picture, height within a pixel, same vertical direction),
    so the recording's first ``c`` frames can be followed by a mirrored copy of themselves that moves the other way."""
    n = len(frames)
    out = []
    for c in range(min_len, min(max_len, n - 2) + 1):
        if keys[c] != keys[0] or frames[c]["x"] >= 0xFF00 or abs(frames[c]["y"] - frames[0]["y"]) > 1:
            continue
        if (frames[c + 1]["y"] - frames[c]["y"]) * (frames[1]["y"] - frames[0]["y"]) < 0:
            continue
        out.append(c)
    return out[::-1]


def turnaround_cut(frames: list, keys: list, min_len: int = MIN_CYCLE, max_len: int = PING_FRAMES):
    cuts = turnaround_cuts(frames, keys, min_len, max_len)
    return cuts[0] if cuts else None


def turnaround_plan(frames: list, keys: list, cut: int, mirror: Callable) -> dict:
    """Forward for ``cut`` frames, then the same ``cut`` frames again in the same time order, mirrored in x about the end point: the
    object turns round and keeps hopping, instead of running its hops backwards."""
    fwd = [dict(frames[t], key=keys[t]) for t in range(cut)]
    x0, xc = frames[0]["x"], frames[cut]["x"]
    back = []
    for t in range(cut):
        f = mirror_frame(dict(frames[t], key=keys[t]), mirror)
        f["x"] = xc - (frames[t]["x"] - x0)
        back.append(f)
    return {"kind": "cycle", "frames": fwd + back, "pingpong": True, "turnaround": True}


def picture_key_safe(image, offset) -> str:
    from .enemy_loops import picture_key
    return picture_key(image, tuple(offset))


def stride_plan(frames: list, keys: list, stride: dict, left: int, right: int, mirror: Callable, other: dict | None = None) -> dict | None:
    """Repeat one stride between the anchor x limits ``left`` and ``right``.

    ``frames[a:b]`` are the stride's pictures; the positions inside the stride are taken relative to its first frame, so the
    arc (height profile) is the recorded one. ``n`` whole strides fit one leg. Returns ``None`` when not even one fits."""
    a, b, dx = stride["a"], stride["b"], abs(stride["dx"])
    n = int((right - left) // dx)
    if n < 1:
        return None
    base = frames[a]
    profile = [(f["x"] - base["x"], f["y"] - base["y"]) for f in frames[a:b]]
    native = [dict(frames[u], key=keys[u]) for u in range(a, b)]
    flipped = [mirror_frame(f, mirror) for f in native]
    if other is not None:             # the recording also has this stride the other way: its own pictures
        flipped = [dict(frames[u], key=keys[u]) for u in range(other["a"], other["b"])]
    forward = native if stride["sign"] > 0 else flipped      # pictures for moving right
    backward = flipped if stride["sign"] > 0 else native
    return {"kind": "stride", "strides": n, "length": b - a, "dx": dx, "profile": profile, "right": forward, "left": backward,
            "left_x": left, "right_x": right, "y": base["y"], "mirrored_back": other is None,
            "count_in_recording": stride["count"]}


def stride_positions(plan: dict, direction: int, start_x: int) -> list:
    """Anchor ``(x, y)`` at each frame of one leg, ``strides * length`` frames, then the frame that follows the last one.
    The stride's recorded height profile is used as it is; its sideways travel is the recorded one, in ``direction``."""
    out = []
    for k in range(plan["strides"]):
        for ox, oy in plan["profile"]:
            out.append((start_x + direction * (k * plan["dx"] + abs(ox)), plan["y"] + oy))
    out.append((start_x + direction * plan["strides"] * plan["dx"], plan["y"] + plan["profile"][0][1]))
    return out


def leg_frames(plan: dict, direction: int) -> list:
    """Frame dicts of one leg, one per frame (pictures only; the positions come from ``stride_positions``)."""
    stride = plan["right"] if direction > 0 else plan["left"]
    return [stride[u % plan["length"]] for u in range(plan["strides"] * plan["length"])]


def cycle_frames(plan: dict) -> list:
    """The whole out-and-back cycle of a stride plan as per-frame dicts (``x``, ``y``, ``image``, ``offset``, ``key``, ``leg``)."""
    out = []
    for leg, direction in (("r", 1), ("l", -1)):
        start = plan["left_x"] if direction > 0 else plan["left_x"] + plan["strides"] * plan["dx"]
        pos = stride_positions(plan, direction, start)
        for f, (x, y) in zip(leg_frames(plan, direction), pos):
            out.append(dict(f, x=x, y=y, leg=leg))
    return out


def boundaries(frames: int, target_ms: int) -> list:
    """Integer times of the frame starts of ``frames`` frames spread over ``target_ms`` ms (and the end)."""
    return [round(k * target_ms / frames) for k in range(frames + 1)]


def track_points(frames: list, target_ms: int, scene_ms: int, shift: int = 0) -> tuple[list, list]:
    """``(times, positions)`` of the motion track over the scene: every frame of the cycle at its time, the cycle repeated
    ``scene_ms // target_ms`` times, starting ``shift`` frames into it. Points on a straight line at equal speed are dropped."""
    n = len(frames)
    times, pos = [], []
    b = boundaries(n, target_ms)
    reps = scene_ms // target_ms
    for r in range(reps):
        for j in range(n):
            k = (j + shift) % n
            t = r * target_ms + (b[k] - b[shift % n] if k >= shift % n else target_ms - b[shift % n] + b[k])
            times.append(t)
            pos.append([frames[k]["x"], frames[k]["y"]])
    times.append(scene_ms)
    pos.append([frames[shift % n]["x"], frames[shift % n]["y"]])
    keep = [0]
    for i in range(1, len(times) - 1):
        j = keep[-1]
        # exact collinearity in (t, x, y) between the last kept point and the next one
        (t0, p0), (t1, p1), (t2, p2) = (times[j], pos[j]), (times[i], pos[i]), (times[i + 1], pos[i + 1])
        if all((p1[c] - p0[c]) * (t2 - t0) == (p2[c] - p0[c]) * (t1 - t0) for c in (0, 1)):
            continue
        keep.append(i)
    keep.append(len(times) - 1)
    return [times[i] for i in keep], [pos[i] for i in keep]


# ---------------------------------------------------------------- the planner

def _inset(box, d=2):
    return (box[0] + d, box[1] + d, box[2] - d, box[3] - d)


def _hits(terrain, box) -> bool:
    x0, y0, x1, y1 = _inset(box)
    return x1 > x0 and y1 > y0 and terrain.intersects(x0, y0, x1 - x0, y1 - y0)


def overlap_rate(terrain, frames: list) -> float:
    """Share of the drawn frames whose body box (2 px smaller each side) touches a solid tile."""
    n = hit = 0
    for f in frames:
        if f["x"] >= 0xFF00:
            continue
        box = body_box(f["image"], f["offset"], f["x"], f["y"])
        if box is None:
            continue
        n += 1
        hit += _hits(terrain, box)
    return hit / n if n else 0.0


def region_limits(family: str, frames: list, stride: dict, world: dict) -> tuple[int, int, str] | None:
    """Anchor x limits ``(left, right, how)`` the stride may travel between, or ``None`` when the family has no region here."""
    a, b = stride["a"], stride["b"]
    drawn = [f for f in frames[a:b] if f["image"] is not None]
    if not drawn:
        return None
    boxes = [body_box(f["image"], f["offset"], f["x"], f["y"]) for f in drawn]
    rel = (min(bx[0] - f["x"] for bx, f in zip(boxes, drawn)), max(bx[2] - f["x"] for bx, f in zip(boxes, drawn)))
    low = max(bx[3] for bx in boxes)
    if family in ("jumper", "swimmer") and world.get("liquid"):
        # the liquid row under the lowest point of the stride (a jumper) or at the middle of the body (a swimmer)
        row = (low + 2) // 16 if family == "jumper" else (low - 4) // 16
        centre = (frames[a]["x"] + (rel[0] + rel[1]) // 2) // 16
        span = None
        for r in (row, row + 1, row - 1):
            span = liquid_span(world["liquid"], centre, r, world["columns"])
            if span:
                break
        if not span:
            return None
        return span[0] * 16 - rel[0], (span[1] + 1) * 16 - rel[1], "the liquid row the stride dips into"
    terrain = world.get("terrain")
    if terrain is None:
        return None
    if family == "hopper":
        from .enemy_loops import find_platform
        lowest = max(range(a, b), key=lambda u: frames[u]["y"])
        platform = find_platform(terrain, frames[lowest]["x"], frames[lowest]["y"], world["width"])
        if platform is None:
            return None
        return platform[0], platform[1], "the ground it lands on"
    # fliers and the rest: the free air along its own height, inside what the recording covers
    xs = [f["x"] for f in frames if f["x"] < 0xFF00]
    lo, hi = min(xs), max(xs)
    mid = frames[a]
    free_l = free_r = mid["x"]
    box = body_box(mid["image"], mid["offset"], mid["x"], mid["y"])
    if box is None:
        return None
    while free_l - 1 >= lo and not _hits(terrain, (box[0] - (mid["x"] - free_l + 1), box[1], box[2] - (mid["x"] - free_l + 1), box[3])):
        free_l -= 1
    while free_r + 1 <= hi and not _hits(terrain, (box[0] + (free_r + 1 - mid["x"]), box[1], box[2] + (free_r + 1 - mid["x"]), box[3])):
        free_r += 1
    return free_l, free_r, "the free air its recording covers"


def clamp_leg(left: int, right: int, centre: int) -> tuple[int, int]:
    """At most ``MAX_LEG_PX`` of the region, around ``centre`` (the object's own start)."""
    if right - left <= MAX_LEG_PX:
        return left, right
    lo = max(left, min(centre - MAX_LEG_PX // 2, right - MAX_LEG_PX))
    return lo, lo + MAX_LEG_PX


def check_cycle(frames: list, world: dict, family: str, baseline: float) -> dict:
    """Automatic checks of a plan's frames. ``baseline`` is the solid-overlap rate of the recording itself."""
    out = {"frames": len(frames)}
    terrain = world.get("terrain")
    if terrain is not None:
        rate = overlap_rate(terrain, frames)
        out["solid_overlap_rate"] = round(rate, 4)
        out["solid_overlap_ok"] = rate <= baseline + 0.02
    liquid = world.get("liquid")
    if liquid and family in ("swimmer", "jumper"):
        bad = 0
        for f in frames:
            box = body_box(f["image"], f["offset"], f["x"], f["y"])
            if box is None:
                continue
            # the bottom-middle of a swimmer is in liquid; a jumper's x range is over liquid columns (it rises from the surface)
            cx = (box[0] + box[2]) // 2 // 16
            rows = range(max(0, (box[3] - 1) // 16), world["rows"])
            if family == "swimmer":
                bad += (cx, (box[3] - 1) // 16) not in liquid
            else:
                bad += not any((cx, r) in liquid for r in rows)
        out["outside_liquid_frames"] = bad
        out["liquid_ok"] = bad == 0
    return out


CLEAN_MIN = 120           # authored: a stretch of a recording kept for being out of the terrain must be at least this many frames


def clean_window(terrain, frames: list, min_len: int = CLEAN_MIN):
    """``(a, b)``: the longest run of frames whose body box touches no solid tile, or ``None`` when no run is ``min_len`` long."""
    best, start = None, None
    for i, f in enumerate(list(frames) + [None]):
        hit = f is None or (f["x"] < 0xFF00 and overlap_rate(terrain, [f]) > 0)
        if hit:
            if start is not None and i - start >= min_len and (best is None or i - start > best[1] - best[0]):
                best = (start, i)
            start = None
        elif start is None:
            start = i
    return best


def plan_object(item: dict, frames: list, keys: list, family: str, world: dict, mirror: Callable, normal: Callable | None = None) -> tuple[dict | None, dict]:
    """The plan of one object and a report row fragment. ``frames``: ``[{"x", "y", "image", "offset"}]`` of the loop."""
    info: dict = {"family": family}
    if all(k == "empty" for k in keys):
        return None, {**info, "reason": "never drawn in the recording"}
    terrain = world.get("terrain")
    baseline = overlap_rate(terrain, frames) if terrain is not None else 0.0
    if not moves(frames) and len(set(keys)) <= 1:
        plan = still_plan(frames, keys, "the object does not move in its recording (the game waits for Mario or for a trigger)")
        return plan, {**info, "rule": "still", "reason": plan["reason"] if plan else "no picture"}
    stride = find_stride(frames, keys)
    window = best_window(frames, keys)
    if window and window[1] < len(frames) // 2 + 1 and not (stride and stride["length"] <= window[1] and abs(stride["dx"]) >= 2):
        plan = cycle_plan(frames[:window[1]], keys[:window[1]])
        info.update(rule="cycle", cycle_frames=window[1], reason=f"the recording repeats itself every {window[1]} frames")
        info["checks"] = check_cycle(plan["frames"], world, family, baseline)
        return plan, info
    if wrap_closes(frames, keys):
        plan = cycle_plan(frames, keys)
        info.update(rule="cycle", cycle_frames=len(frames), reason="the recording closes by itself")
        info["checks"] = check_cycle(plan["frames"], world, family, baseline)
        return plan, info
    if stride:
        limits = region_limits(family, frames, stride, world)
        if limits:
            left, right, how = limits
            left, right = clamp_leg(left, right, item.get("spawn", frames[stride["a"]]["x"]))
            other = None
            plan = None
            for n_cut in range(0, 6):                 # shrink the leg while the checks fail
                trial = stride_plan(frames, keys, stride, left, right - n_cut * abs(stride["dx"]), mirror, other)
                if trial is None:
                    break
                cf = cycle_frames(trial)
                chk = check_cycle(cf, world, family, baseline)
                if chk.get("solid_overlap_ok", True) and chk.get("liquid_ok", True):
                    plan = trial
                    break
            if plan:
                info.update(rule="stride", stride_frames=stride["length"], stride_dx=stride["dx"], strides_per_leg=plan["strides"],
                            region=how, region_px=[left, right], count_in_recording=stride["count"],
                            reason=f"the recording repeats a {stride['length']}-frame stride ({stride['dx']:+d} px) "
                                   f"{stride['count']} time(s); repeated across {how}, turning back at its limits (authored)")
                info["checks"] = chk
                return plan, info
            info["stride_rejected"] = "no stride count passed the solid-overlap and liquid checks"
        else:
            info["stride_rejected"] = "no region found for its family here"
    # a path that never repeats: forward then backward, inside the area it covered
    if terrain is not None and baseline >= 0.2 and family in ("chaser", "fixed flier"):
        win = clean_window(terrain, frames)           # a flier that goes through the wall in its recording (the game lets a Boo)
        if win is not None and win != (0, len(frames)):
            frames, keys = frames[win[0]:win[1]], keys[win[0]:win[1]]
            info.update(trimmed_to_frames=[win[0], win[1]], baseline_overlap=round(baseline, 3))
            baseline = overlap_rate(terrain, frames)
        else:
            info["terrain_note"] = "overlaps solid tiles in its recording and has no clear stretch of 120 frames: kept as recorded"
    xs = [f["x"] for f in frames if f["x"] < 0xFF00]
    for anchor in (range(0, 90) if xs and has_hops(frames) else []):         # the loop may start anywhere in a hop: look for the first state that recurs
        fa, ka = frames[anchor:], keys[anchor:]
        if len(fa) < 2 * MIN_CYCLE:
            break
        for cut in turnaround_cuts(fa, ka):
            plan = turnaround_plan(fa, ka, cut, mirror)
            chk = check_cycle(plan["frames"], world, family, baseline)
            if baseline >= 0.5 and chk.get("liquid_ok", True):      # the recording itself is mostly inside "solid" tiles: the check says nothing
                chk = {**chk, "solid_overlap_ok": True, "solid_overlap_note": f"not informative: the recording overlaps solid tiles in {baseline:.0%} of its frames"}
            if chk.get("solid_overlap_ok", True) and chk.get("liquid_ok", True):
                info.update(rule="turnaround", cycle_frames=len(plan["frames"]), starts_at_recorded_frame=anchor,
                            reason=f"the path does not repeat: its recorded frames {anchor} to {anchor + cut} play forward and again mirrored, "
                                   "so every hop is played forward in time (authored turn at the end)", checks=chk)
                return plan, info
            info.setdefault("turnaround_rejected", []).append({"anchor": anchor, "cut": cut, **chk})
            break                                                           # the longest cut of this anchor failed: try the next anchor
        if info.get("turnaround_rejected") and len(info["turnaround_rejected"]) >= 6:
            break
    if xs and family not in ("hopper",):
        plan = pingpong_plan(frames, keys, mirror)
        chk = check_cycle(plan["frames"], world, family, baseline)
        if chk.get("solid_overlap_ok", True) and chk.get("liquid_ok", True):
            info.update(rule="pingpong", cycle_frames=len(plan["frames"]),
                        reason="the path does not repeat: its recording plays forward and then backward (authored closure)", checks=chk)
            return plan, info
        info["pingpong_rejected"] = chk
    plan = still_plan(frames, keys, "no closed cycle, repeating stride or checked region")
    return plan, {**info, "rule": "still", "reason": info.get("stride_rejected") or "no closed cycle, repeating stride or checked region"}
