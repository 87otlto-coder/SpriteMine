"""Composed enemy loops: walkers patrol their platform, plants repeat a closed cycle, each as its own scene entity.

Everything here is AUTHORED (label ``composed``), never captured behaviour. What is measured from the game's own recording
of an enemy (its walk cycle, its walking speed, the art of every pose) is kept; what is authored is where it walks (the
whole platform it stands on, turning at walls and ledges), that it never falls, is never removed and never respawns, and
how long one cycle lasts.

The module is pure: no emulator, no ROM. The caller supplies, per level entry, the recorded frames (object position and the
already rendered art of each frame) and the decoded terrain; the result is a ScummBucket compiled-scene ``dict`` (format
version 5: one entity per enemy, ``foreground-`` names, position tracks) plus the data files, and a report.

Rules (see docs/ENEMY_LOOPS.md):

* walkers: GOOMBA, KOOPA, TROOPA, DRYBONES, BUZZY, SPINY, without PARA, FLY, WING, FIRE, EGG, BIG, TWIRL, KOOPALING, CEIL,
  FLIPPED in the name. The platform is the run of ground under the middle of the 12x16 body box, with no wall in the body box.
  A platform narrower than 32 px is a standing pose.
* plants: PIRANHA and VENUSFIRETRAP, only when a window of the recording starts and ends on the same position and picture.
* every cycle is stretched by at most a few percent to a whole divisor of the scene length, so the Workbench wrapping the
  scene at its end is an ordinary step, and every entity starts at its own phase.
"""

from __future__ import annotations

import collections
import hashlib
import json
from io import BytesIO
from typing import Callable

from PIL import Image, ImageChops

FPS = 60.0988                       # NES frames per second (NTSC)
WALK_BOUNDS = (2, 0, 12, 16)        # body box from the object anchor: x offset, y offset, width, height
MIN_PLATFORM = 32                   # narrower platforms stand still
SCENE_VERSION = 5
WALKER_WORDS = ("GOOMBA", "KOOPA", "TROOPA", "DRYBONES", "BUZZY", "SPINY")
WALKER_NOT = ("PARA", "FLY", "WING", "FIRE", "EGG", "BIG", "TWIRL", "KOOPALING", "CEIL", "FLIPPED")
PLANT_WORDS = ("PIRANHA", "VENUSFIRETRAP")
OFF_SCREEN_X = 0xFF00               # a wrapped position the game writes when it removes an object


def is_walker(name: str | None) -> bool:
    name = name or ""
    return any(w in name for w in WALKER_WORDS) and not any(w in name for w in WALKER_NOT)


def is_plant(name: str | None) -> bool:
    return any(w in (name or "") for w in PLANT_WORDS)


def object_list_for(level: dict) -> dict | None:
    """The object list to show against a decoded layout. A layout can be reached from several map nodes with different object lists
    (the ROM's map tables: W707L is reached by World 7 with its own list and by 18 World 8 nodes with the list of another level). The list
    whose objects fall inside the decoded map wins (fewest objects beyond the last column, an end card aside); a tie keeps the first."""
    lists = level.get("object_lists") or []
    if not lists:
        return None
    width = len(level["tiles"][0]) if level.get("tiles") else None

    def beyond(entry_list: dict) -> int:
        if width is None or level.get("vertical"):
            return 0
        return sum(1 for o in entry_list["objects"] if o["x"] >= width and o.get("name") != "OBJ_ENDLEVELCARD")
    return min(lists, key=beyond)          # min keeps the first of equals


def undecoded_spot(entry: dict, tiles: list) -> str | None:
    """Why an object list entry cannot be shown against the decoded map (``None`` when it can): it stands beyond the last decoded column
    (the game loads objects only inside the level's width, so the decode and the object list disagree about this level), or a plant
    stands on an empty tile where every other plant of the game stands on a pipe. The object is left out, not moved."""
    x, y = entry.get("x"), entry.get("y")
    if x is None or y is None or not tiles:
        return None
    if x >= len(tiles[0]) and entry.get("name") != "OBJ_ENDLEVELCARD":
        return f"column {x} is beyond the decoded map ({len(tiles[0])} columns)"
    if is_plant(entry.get("name")) and "CEIL" not in (entry.get("name") or "") and 0 <= y < len(tiles) and tiles[y][x] == 0:
        return f"plant on an empty tile at column {x}, row {y} (no pipe in the decoded map)"
    return None


def ms(frames: float) -> int:
    return round(frames * 1000 / FPS)


# ---------------------------------------------------------------- pictures

def picture_key(image: Image.Image | None, offset: tuple[int, int]) -> str:
    if image is None:
        return "empty"
    return hashlib.sha1(image.tobytes() + repr((image.size, tuple(offset))).encode()).hexdigest()[:12]


def normalise_offsets(renders: list) -> list[str]:
    """Fix the one pixel jitter of the recording and return a key per frame.

    The recorded sprite x relative to the object x moves by a pixel from frame to frame (the object advances half a
    pixel a frame while the camera follows one). Equal art always takes the x offset it has most often. ``renders`` is a
    list of ``[image or None, (ox, oy)]`` and is changed in place."""
    seen: dict[bytes, collections.Counter] = collections.defaultdict(collections.Counter)
    for image, offset in renders:
        if image is not None:
            seen[image.tobytes() + repr(image.size).encode()][offset[0]] += 1
    for row in renders:
        image, offset = row
        if image is not None:
            common = seen[image.tobytes() + repr(image.size).encode()].most_common(1)[0][0]
            if abs(common - offset[0]) <= 1:
                row[1] = (common, offset[1])
    return [picture_key(i, o) for i, o in renders]


def mirror_pose(image: Image.Image, offset: tuple[int, int], width: int = 16) -> tuple[Image.Image, tuple[int, int]]:
    """The picture turned around the middle of the object's ``width`` pixel box."""
    return image.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (width - (offset[0] + image.width), offset[1])


def merge_equal(keys_images: list) -> list:
    """``[(key, image, offset)]`` one per game frame -> ``[(image, offset, frames)]`` with equal neighbours merged."""
    out: list = []
    for key, image, offset in keys_images:
        if out and out[-1][0] == key:
            out[-1][3] += 1
        else:
            out.append([key, image, offset, 1])
    return [(image, offset, n) for _, image, offset, n in out]


def stretch(durations: list[int], total: int) -> list[int]:
    """Scale integer durations so they sum to exactly ``total`` (each at least 1)."""
    whole, out, done, run = sum(durations), [], 0, 0
    for d in durations:
        run += d
        end = round(run * total / whole)
        out.append(max(1, end - done))
        done = end
    out[-1] += total - sum(out)
    return out


# ---------------------------------------------------------------- walkers

def moving_run(xs: list[int], ys: list[int], sign: int, min_len: int = 10, min_travel: int = 8):
    """Longest stretch ``[a, b)`` where x moves only one way (``sign`` -1 left, +1 right), y is constant and x moves at
    least ``min_travel`` pixels. ``None`` when there is none."""
    best, a = None, 0
    for b in range(1, len(xs) + 1):
        bad = (b == len(xs) or ys[b] != ys[a] or xs[b] >= OFF_SCREEN_X or (xs[b] - xs[b - 1]) * sign < 0)
        if bad:
            if b - a > min_len and abs(xs[b - 1] - xs[a]) >= min_travel and (best is None or b - a > best[1] - best[0]):
                best = (a, b)
            a = b
    return best


def pose_cycle(keys: list[str], run: tuple[int, int], period: int | None = None):
    """``(period, start)`` of the repeating pose sequence inside ``run`` (after a settling start), or ``None``.

    A known ``period`` (measured on another entry of the same object) is accepted when the run holds one full cycle."""
    a, b = run
    a += min(16, (b - a) // 4)
    window = keys[a:b]
    if period is None:
        period = next((p for p in range(1, 65) if len(window) >= 2 * p
                       and all(window[t] == window[t + p] for t in range(len(window) - p))), None)
    if period is None or len(window) < period:
        return None
    return period, a


def supported(terrain, x: int, y: int, bounds=WALK_BOUNDS) -> bool:
    """Body box free of walls and solid ground under the middle of the body (the game's walkers keep walking until
    the middle of the body has left the ground)."""
    bx, by, w, h = bounds
    return (not terrain.intersects(x + bx, y + by, w, h)) and terrain.intersects(x + bx + w // 2, y + by + h, 1, 1)


def find_platform(terrain, x: int, y: int, width: int, bounds=WALK_BOUNDS):
    """``(left, right)`` anchor x range of the platform around ``x``, clamped to the level; ``None`` if ``x`` is unsupported."""
    if not supported(terrain, x, y, bounds):
        return None
    left = x
    while left > 0 and supported(terrain, left - 1, y, bounds):
        left -= 1
    right = x
    while right < width - bounds[2] - 4 and supported(terrain, right + 1, y, bounds):
        right += 1
    return left, right


def divisors_near(scene_ms: int, cycle_ms: float, tolerance: float = 0.25) -> int:
    """The whole divisor of ``scene_ms`` nearest to ``cycle_ms`` (within ``tolerance``), else the rounded cycle."""
    cands = [d for d in range(max(1, int(cycle_ms * (1 - tolerance))), int(cycle_ms * (1 + tolerance)) + 2) if scene_ms % d == 0]
    return min(cands, key=lambda d: abs(d / cycle_ms - 1)) if cands else round(cycle_ms)


def choose_scene_ms(cycles: list[float], low: int = 120_000, high: int = 300_000, step: int = 100) -> tuple[int, float]:
    """Scene length in ms whose divisors fit every cycle best: ``(scene_ms, worst relative stretch)``."""
    if not cycles:
        return low, 0.0
    best = None
    for scene in range(low, high + 1, step):
        worst = 0.0
        for c in cycles:
            d = divisors_near(scene, c)
            worst = max(worst, abs(d / c - 1) if scene % d == 0 else 9.0)
        if best is None or worst < best[1] - 1e-12:
            best = (scene, worst)
    return best


PATROL_CAP_MS = 50_000


def choose_scene_policy(cycles: list[float], step: int, low: int = 4_000, long: int = 60_000, limit: float = 0.08) -> tuple[int, float]:
    """Scene length, a multiple of ``step`` (the terrain cycle) between ``low`` and ``long`` ms: the shortest in which every loop
    stays within ``limit`` of its natural speed, else the one with the smallest worst stretch. Returns ``(scene_ms, worst relative
    stretch)``; a worst stretch of 9 means some loop has no whole divisor of the scene near its natural cycle."""
    best = None
    for scene in range(max(step, -(-low // step) * step), long + 1, step):
        worst = 0.0
        for c in cycles:
            d = divisors_near(scene, c)
            worst = max(worst, abs(d / c - 1) if scene % d == 0 else 9.0)
        if worst <= limit:
            return scene, worst
        if best is None or worst < best[1] - 1e-12:
            best = (scene, worst)
    return best or (max(step, low), 9.0)


def patrol_track(left: int, right: int, y: int, cycle_ms: int, scene_ms: int, phase: float) -> dict:
    """Back and forth between ``left`` and ``right``: ``cycle_ms`` for both ways, starting ``phase`` (0..1) into the cycle.

    Returns ``times``/``positions`` (a position track from 0 to ``scene_ms``, equal at both ends because ``cycle_ms``
    divides ``scene_ms``) and ``legs``: ``(at_ms, direction)`` for each leg, direction -1 walking left. The first leg
    carries ``offset_ms``, how far into it the scene starts."""
    if scene_ms % cycle_ms:
        raise ValueError("The cycle must divide the scene length")
    leg = cycle_ms / 2
    # Whole half-milliseconds, so every leg start of the same parity differs by exactly one cycle and rounds the same way.
    first_half = -round(phase * cycle_ms * 2)
    t0 = first_half / 2
    legs, i = [], 0
    while (first_half + i * cycle_ms) / 2 < scene_ms:
        legs.append({"start": (first_half + i * cycle_ms) / 2, "half": first_half + i * cycle_ms, "direction": -1 if i % 2 == 0 else 1})
        i += 1

    def position(t: float) -> float:
        j = int((t - t0) // leg)
        a, b = (right, left) if legs[j]["direction"] < 0 else (left, right)
        return a + (b - a) * (t - legs[j]["start"]) / leg

    times, positions, out = [], [], []
    for n, item in enumerate(legs):
        at = max(0, (item["half"] + 1) // 2)
        if n == 0 or at == 0:
            if times and times[-1] == 0:
                times.pop(), positions.pop(), out.pop()
            times.append(0)
            positions.append([round(position(0)), y])
            out.append({"at_ms": 0, "direction": item["direction"], "offset_ms": -((item["half"] + 1) // 2) if item["half"] < 0 else 0})
        else:
            start_x = right if item["direction"] < 0 else left
            times.append(at)
            positions.append([start_x, y])
            out.append({"at_ms": at, "direction": item["direction"], "offset_ms": 0})
    times.append(scene_ms)
    positions.append([round(position(0)), y])
    return {"times": times, "positions": positions, "legs": out}


# ---------------------------------------------------------------- plants

def closed_window(keys: list[str], positions: list[tuple[int, int]], min_len: int = 20, max_len: int = 700):
    """Shortest window ``(s, t)`` whose first and last frame have the same picture and object position and that shows at
    least two pictures, else ``None``. The loop plays frames ``s .. t-1`` and frame ``t`` equals frame ``s``."""
    seen: dict = {}
    best = None
    for t, key in enumerate(keys):
        if key == "empty":
            continue
        k = (positions[t], key)
        for s in seen.get(k, ()):
            if min_len <= t - s <= max_len and len(set(keys[s:t])) >= 2 and (best is None or t - s < best[1] - best[0]):
                best = (s, t)
        seen.setdefault(k, []).append(t)
    return best


# ---------------------------------------------------------------- scene

class Members:
    """Data files of a scene, named by their hash."""

    def __init__(self):
        self.files: dict[str, bytes] = {}

    def png(self, image: Image.Image | None) -> dict:
        if image is None:                      # nothing drawn that frame: one transparent pixel
            image = Image.new("RGBA", (1, 1))
        buf = BytesIO()
        image.save(buf, format="PNG")
        payload = buf.getvalue()
        digest = hashlib.sha256(payload).hexdigest()
        self.files.setdefault(f"data/{digest}", payload)
        return {"path": f"data/{digest}", "sha256": digest}


def provenance(kind: str, entry: int, name: str, **extra) -> dict:
    return {"kind": "composed", "label": "composed/authored loop, not captured", "part": kind, "entry": entry, "object": name, **extra}


def _abs_offset(offset, frame, first):
    return (offset[0] + frame["x"] - first["x"], offset[1] + frame["y"] - first["y"])


def _plant_art(frame, first):
    """(front image, behind image, behind offset in world terms) of a plant frame; frames without a split are all front."""
    if "front" not in frame:
        return (frame["image"], None, (0, 0))
    return (frame["front"], frame["behind"], _abs_offset(frame["behind_offset"], frame, first))


def bid_exists(spec, eid):
    return (eid + "-behind") in spec["sequences"]


def cover_mask(background: Image.Image, backdrop: tuple) -> Image.Image:
    """Opaque where the terrain pixel is not the backdrop colour (what a behind-background sprite hides under)."""
    rgb = background.convert("RGB")
    same = ImageChops.difference(rgb, Image.new("RGB", rgb.size, tuple(backdrop))).convert("L").point(lambda v: 0 if v == 0 else 255)
    out = Image.new("RGBA", rgb.size, (0, 0, 0, 0))
    out.putalpha(same)
    return out


def compose_level(level: str, entries: list[dict], terrain, width: int, background: Image.Image, *, scene_ms: int | None = None,
                  backdrop: tuple | None = None, terrain_pages: list | None = None, world: dict | None = None):
    """Compose one level.

    ``entries``: ``[{"entry": n, "name": str, "frames": [{"x", "y", "image", "offset"}]}]`` — the recorded life of each
    level entry (``image`` is the RGBA art of that frame relative to the object anchor, ``None`` when nothing was drawn).
    ``terrain`` has ``intersects(x, y, w, h)``; ``None`` when the tileset has no floor table (walkers are then skipped).
    A plant frame may also carry ``front``/``front_offset`` and ``behind``/``behind_offset``: the art split by the sprite
    attribute "behind the background" (0x20). The behind part becomes its own entity with an occlusion mask: the game hides
    those pixels wherever the background pixel is not the backdrop colour ``backdrop`` (the pipe in front of a plant).
    Plant offsets are world offsets from the first frame of the loop: the object moves (a plant rises) but the pipe cover does not.
    ``terrain_pages``: ``[(RGBA picture, duration_ms)]``, the level once per background animation page (``terrain_anim``). The
    scene then also plays the terrain's own cycle under the actors and its length is a multiple of that cycle, 30 s or less
    where every loop fits within 8 % of its natural speed, else up to 60 s (``choose_scene_policy``).
    Returns ``(scene dict, data files, report dict)``."""
    plans, report = [], []
    periods: dict[str, int] = {}
    for item in entries:
        name = item["name"] or ""
        row = {"entry": item["entry"], "object": name, "recorded_frames": len(item["frames"])}
        report.append(row)
        walker, plant = is_walker(name), is_plant(name)
        if not (walker or plant):
            if world is None:
                row.update(verdict="skipped", reason=_skip_reason(name))
                continue
            plan_ = _plan_family(item, row, world)
            if plan_:
                plans.append(plan_)
            continue
        frames = item["frames"]
        renders = [[f["image"], tuple(f["offset"])] for f in frames]
        keys = normalise_offsets(renders)
        if all(k == "empty" for k in keys):
            row.update(verdict="skipped", reason="never drawn in the recording")
            continue
        if plant:
            window = closed_window(keys, [(f["x"], f["y"]) for f in frames])
            if window is None:
                row.update(verdict="skipped", reason="no window of the recording starts and ends on the same picture and position")
                continue
            s, t = window
            fs = frames[s]
            cyc = merge_equal([((keys[u], frames[u]["x"] - fs["x"], frames[u]["y"] - fs["y"]),
                                _plant_art(frames[u], fs), _abs_offset(renders[u][1], frames[u], fs)) for u in range(s, t)])
            natural = sum(ms(n) for _, _, n in cyc)
            row.update(kind="plant", window=[s, t], window_frames=t - s, natural_cycle_ms=natural, distinct_pictures=len(cyc))
            plans.append(("plant", item, row, cyc, natural))
            continue
        plan = _plan_walker(item, row, renders, keys, terrain, width, periods)
        if plan:
            plans.append(plan)
    for n_, p_ in enumerate(plans):
        if p_[0] not in ("plant", "cycle", "stride") and p_[4] > PATROL_CAP_MS:          # a patrol of over 50 s would force a scene of minutes: sped up (authored)
            p_[2]["capped_from_ms"] = p_[4]
            plans[n_] = p_[:4] + (PATROL_CAP_MS,) + p_[5:]
    # The scene length comes from the walkers and plants alone (as it always did), so their loops are unchanged; the hoppers,
    # fliers and the rest are fitted to it, or to a whole multiple of it. A stride patrol adapts its length to the scene, below.
    cycles = [p[4] for p in plans if p[4] > 0 and p[0] in ("walker", "plant")]
    fixed_new = [p[4] for p in plans if p[4] > 0 and p[0] == "cycle"]
    terrain_ms = sum(d for _, d in terrain_pages) if terrain_pages else None
    worst, terrain_closes = None, True
    if scene_ms is None:
        low = 4_000
        scene_ms, worst = choose_scene_policy(cycles, terrain_ms or 100, low=low)
        if terrain_ms and worst >= 1:
            # no scene up to 60 s is a multiple of the terrain cycle and fits the loops (the 3461 ms plant levels): fit the loops
            # and let the terrain restart with a seam
            scene_ms, worst = choose_scene_policy(cycles, 100, low=low)
            terrain_closes = False
        if worst >= 1:                      # still no divisor fits: the old 120-300 s search always finds one
            scene_ms, worst = choose_scene_ms(cycles)
            terrain_closes = terrain_closes and not terrain_ms
    base_ms = scene_ms
    strides = [p for p in plans if p[0] == "stride"]
    if fixed_new or strides:
        # the walkers and plants keep their loops exactly: the scene is a whole multiple of the length they were composed at,
        # so that scene is the first part of the longer one; the other loops are fitted to the shortest multiple (up to 60 s)
        # in which all of them stay within 8 percent
        unit = base_ms
        best = None
        for k in range(1, max(1, 60_000 // unit) + 1):
            trial = unit * k
            w = max([_fit_cost(trial, nat) for nat in fixed_new] + [_stride_fit(p, trial)[0] for p in strides] + [0.0])
            if best is None or w < best[0] - 1e-9:
                best = (w, trial)
            if w <= 0.08 and trial >= 4_000:
                break
        scene_ms = best[1]
    for n_, p_ in enumerate(plans):
        if p_[0] == "stride":
            plans[n_] = _fit_stride(p_, scene_ms)
    members = Members()
    spec = {"version": SCENE_VERSION, "size": list(background.size), "camera": [0, 0],
            "source": {"kind": "composed-enemy-loops", "level": level, "label": "composed/authored enemy loops over decoded terrain; not captured"},
            "palettes": {}, "sequences": {}, "entities": [], "occlusion_masks": {}, "motion": {}, "duration_ms": scene_ms,
            "background": members.png(background.convert("RGBA"))}
    order = 0
    if terrain_pages:
        spec["sequences"]["terrain"] = {"frames": [{**members.png(im), "offset": [0, 0], "duration_ms": d} for im, d in terrain_pages],
                                        "provenance": {"kind": "rendered", "label": "decoded level tiles drawn with the game's background animation pages; not captured",
                                                       "part": "terrain-animated", "level": level, "cycle_ms": terrain_ms}}
        spec["entities"].append({"id": "foreground-terrain", "states": [{"at_ms": 0, "sequence": "terrain", "position": [0, 0], "phase_ms": 0,
                                                                          "loop": True, "visible": True, "draw_order": 0}]})
        order = 1
    for plan in plans:
        kind, item, row = plan[0], plan[1], plan[2]
        eid = f"foreground-{item['entry']:02d}-{(item['name'] or 'object').replace('OBJ_', '').lower()}"
        phase = (item["entry"] * 0.37) % 1.0
        if kind == "standing":
            still = row.pop("_standing")
            spec["sequences"][eid] = {"frames": [{**members.png(still["image"]), "offset": list(still["offset"]), "duration_ms": 1000}],
                                      "provenance": provenance("standing pose", item["entry"], item["name"], reason=row.get("reason"))}
            spec["entities"].append({"id": eid, "states": [{"at_ms": 0, "sequence": eid, "position": [still["x"], still["y"]],
                                                             "loop": True, "visible": True, "draw_order": order}]})
            order += 1
            continue
        if kind == "plant":
            _, _, _, cyc, natural = plan
            target = divisors_near(base_ms, natural)
            durations = stretch([ms(n) for _, _, n in cyc], target)
            spec["sequences"][eid] = {"frames": [{**members.png(art[0]), "offset": list(off), "duration_ms": d}
                                                 for (art, off, _), d in zip(cyc, durations)],
                                      "provenance": provenance("closed window", item["entry"], item["name"], window=row["window"],
                                                               offsets="world offsets from the first frame of the loop")}
            behind = [(art[1], art[2], d) for (art, _, _), d in zip(cyc, durations)]
            if backdrop is not None and any(b is not None for b, _, _ in behind):
                if "terrain-cover" not in spec["occlusion_masks"]:
                    spec["occlusion_masks"]["terrain-cover"] = members.png(cover_mask(background, backdrop))
                bid = eid + "-behind"
                spec["sequences"][bid] = {"frames": [{**members.png(b), "offset": list(bo), "duration_ms": d} for b, bo, d in behind],
                                          "provenance": provenance("closed window, behind-background sprites", item["entry"], item["name"],
                                                                   window=row["window"])}
            first = item["frames"][row["window"][0]]
            spec["entities"].append({"id": eid, "states": [{"at_ms": 0, "sequence": eid, "position": [first["x"], first["y"]],
                                                             "phase_ms": round(phase * target), "loop": True, "visible": True, "draw_order": order}]})
            if backdrop is not None and bid_exists(spec, eid):
                spec["entities"].append({"id": eid + "-behind", "states": [{"at_ms": 0, "sequence": eid + "-behind", "position": [first["x"], first["y"]],
                                                                            "phase_ms": round(phase * target), "loop": True, "visible": True,
                                                                            "draw_order": order + 1, "occlusion_mask": "terrain-cover"}]})
                order += 1
                row["behind_layer"] = "occluded by terrain pixels that are not the backdrop colour"
            row.update(verdict="loop", cycle_ms=target, cycles_in_scene=scene_ms // target, stretch_percent=round((target / natural - 1) * 100, 2),
                       phase=round(phase, 3))
        elif kind in ("cycle", "stride"):
            if _emit_family(kind, plan[3], plan[4], item, row, eid, spec, members, scene_ms, order, phase, background, backdrop):
                order += 1
            row["natural_cycle_ms"] = row.get("capped_from_ms", plan[4])
            order += 1
            continue
        else:
            _, _, _, poses, natural = plan
            left, right, y, x0 = row["platform_px"][0], row["platform_px"][1], row["_y"], row["_x0"]
            cycle = divisors_near(base_ms, natural)
            track = patrol_track(left, right, y, cycle, scene_ms, phase)
            for tag, frames_ in (("l", poses["left"]), ("r", poses["right"])):
                spec["sequences"][f"{eid}-{tag}"] = {
                    "frames": [{**members.png(im), "offset": list(off), "duration_ms": max(1, ms(n))} for im, off, n in frames_],
                    "provenance": provenance("walk cycle", item["entry"], item["name"], art=row["art"])}
            states = [{"at_ms": leg["at_ms"], "sequence": f"{eid}-{'l' if leg['direction'] < 0 else 'r'}",
                       "position": track["positions"][n] if n < len(track["positions"]) - 1 else [x0, y],
                       "phase_ms": leg["offset_ms"], "loop": True, "visible": True, "draw_order": order}
                      for n, leg in enumerate(track["legs"])]
            spec["entities"].append({"id": eid, "states": states})
            spec["motion"][eid] = {"times": track["times"], "positions": track["positions"]}
            row.update(verdict="patrol", cycle_ms=cycle, cycles_in_scene=scene_ms // cycle, speed_change_percent=round((row.get("capped_from_ms", natural) / cycle - 1) * 100, 2),
                       phase=round(phase, 3), turns=len(track["legs"]))
        row["natural_cycle_ms"] = row.get("capped_from_ms", natural)
        order += 1
    for row in report:
        row.pop("_y", None), row.pop("_x0", None), row.pop("_standing", None)
    summary = {"level": level, "scene_ms": scene_ms, "terrain_cycle_ms": terrain_ms, "terrain_loop_closes": terrain_closes, "worst_stretch": None if worst is None else round(worst, 4),
               "cycles": sum(r.get("verdict") == "cycle" for r in report), "strides": sum(r.get("verdict") == "stride" for r in report),
               "patrols": sum(r.get("verdict") == "patrol" for r in report), "plants": sum(r.get("verdict") == "loop" for r in report),
               "standing": sum(r.get("verdict") == "standing" for r in report), "skipped": sum(r.get("verdict") == "skipped" for r in report)}
    return spec, members.files, {"summary": summary, "entries": report}


MIN_LEG_PX = 48


def _fit_cost(scene_ms: int, natural: float) -> float:
    """Relative speed change of a loop of ``natural`` ms when it must divide ``scene_ms`` (9 when no whole divisor is near)."""
    d = divisors_near(scene_ms, natural, 0.99)
    return abs(d / natural - 1) if scene_ms % d == 0 else 9.0


def _stride_fit(plan_, scene_ms: int):
    """``(stretch, n, natural_ms)``: how many strides each leg has so the out-and-back cycle divides the scene with the least
    speed change (at least ``MIN_LEG_PX`` px each way where the region allows)."""
    plan = plan_[3]
    nmax = plan["strides"]
    nmin = min(nmax, max(1, -(-MIN_LEG_PX // int(plan["dx"]))))
    best = None
    for n in range(nmin, nmax + 1):
        natural = ms(2 * n * plan["length"])
        stretch_ = _fit_cost(scene_ms, natural)
        if best is None or stretch_ < best[0] - 1e-9:
            best = (stretch_, n, natural)
    return best


def _fit_stride(plan_, scene_ms: int):
    """The plan tuple with the number of strides per leg that fits the scene best."""
    kind, item, row, plan, _ = plan_
    _, n, natural = _stride_fit(plan_, scene_ms)
    row["strides_per_leg"] = n
    row["strides_possible"] = plan["strides"]
    return (kind, item, row, dict(plan, strides=n), natural)


def _merge_ms(items: list) -> list:
    """``[(key, image, offset, ms)]`` with equal neighbouring pictures merged."""
    out: list = []
    for key, image, offset, d in items:
        if out and out[-1][0] == key and out[-1][2] == offset:
            out[-1][3] += d
        else:
            out.append([key, image, offset, d])
    return out


def _parts(f):
    """(front image, front offset, behind image or None, behind offset): frames without a split are all front."""
    if "behind" not in f:
        return f["image"], tuple(f["offset"]), None, (0, 0)
    return f["front"], tuple(f["front_offset"]), f["behind"], tuple(f["behind_offset"])


def _seq_frames(members, items, which):
    """Sequence frames of the front (0) or behind (1) art from ``[(frame, ms)]`` with equal neighbours merged."""
    out = []
    for f, d in items:
        im, off = (_parts(f)[0], _parts(f)[1]) if which == 0 else (_parts(f)[2], _parts(f)[3])
        key = (f["key"], im is None)
        if out and out[-1][0] == key and out[-1][2] == off:
            out[-1][3] += d
        else:
            out.append([key, im, off, d])
    return out


def _add_sequences(spec, members, name, items, total, prov, background, backdrop):
    """Add the front sequence ``name`` and, when some frame has art that sits behind the background, ``name-behind`` (with its
    occlusion mask). ``items``: ``[(frame, ms)]``. Returns True when a behind sequence was added."""
    front = _seq_frames(members, items, 0)
    front[-1][3] += total - sum(x[3] for x in front)
    spec["sequences"][name] = {"frames": [{**members.png(im), "offset": list(off), "duration_ms": d} for _, im, off, d in front],
                               "provenance": prov}
    if not any(_parts(f)[2] is not None for f, _ in items) or backdrop is None:
        return False
    behind = _seq_frames(members, items, 1)
    behind[-1][3] += total - sum(x[3] for x in behind)
    if "terrain-cover" not in spec["occlusion_masks"]:
        spec["occlusion_masks"]["terrain-cover"] = members.png(cover_mask(background, backdrop))
    spec["sequences"][name + "-behind"] = {"frames": [{**members.png(im), "offset": list(off), "duration_ms": d} for _, im, off, d in behind],
                                           "provenance": dict(prov, part=prov["part"] + ", behind-background sprites")}
    return True


def _emit_family(kind, plan, natural, item, row, eid, spec, members, scene_ms, order, phase, background=None, backdrop=None):
    from . import composed_families as cf
    target = divisors_near(scene_ms, natural, 0.99)
    reasons = {k: row.get(k) for k in ("family", "rule", "reason", "region", "stride_frames", "strides_per_leg", "authored")}
    behind_ids = []
    if kind == "cycle":
        frames = plan["frames"]
        b = cf.boundaries(len(frames), target)
        items = [(f, max(1, b[k + 1] - b[k])) for k, f in enumerate(frames)]
        prov = provenance("recorded cycle", item["entry"], item["name"], **reasons, pingpong=bool(plan.get("pingpong")))
        has_behind = _add_sequences(spec, members, eid, items, target, prov, background, backdrop)
        times, pos = cf.track_points(frames, target, scene_ms)
        spec["entities"].append({"id": eid, "states": [{"at_ms": 0, "sequence": eid, "position": pos[0], "phase_ms": 0, "loop": True,
                                                         "visible": True, "draw_order": order}]})
        spec["motion"][eid] = {"times": times, "positions": pos}
        if has_behind:
            spec["entities"].append({"id": eid + "-behind", "states": [{"at_ms": 0, "sequence": eid + "-behind", "position": pos[0], "phase_ms": 0,
                                                                        "loop": True, "visible": True, "draw_order": order + 1,
                                                                        "occlusion_mask": "terrain-cover"}]})
            spec["motion"][eid + "-behind"] = {"times": times, "positions": pos}
            row["behind_layer"] = "occluded by terrain pixels that are not the backdrop colour"
        row.update(verdict="cycle", cycle_ms=target, cycles_in_scene=scene_ms // target, speed_change_percent=round((natural / target - 1) * 100, 2),
                   turns=0)
        return has_behind
    frames = cf.cycle_frames(plan)
    n_leg = plan["strides"] * plan["length"]
    F = len(frames)
    b = cf.boundaries(F, target)
    shift_strides = int(phase * 2 * plan["strides"])
    shift = shift_strides * plan["length"]
    has_behind = False
    for leg, lo, hi in (("r", 0, n_leg), ("l", n_leg, F)):
        items = [(frames[k], max(1, b[k + 1] - b[k])) for k in range(lo, hi)]
        prov = provenance("stride leg", item["entry"], item["name"], **reasons, mirrored_back=plan["mirrored_back"])
        has_behind = _add_sequences(spec, members, f"{eid}-{leg}", items, b[hi] - b[lo], prov, background, backdrop) or has_behind
    times, pos = cf.track_points(frames, target, scene_ms, shift)
    states = []
    for rep in range(-1, scene_ms // target + 1):
        for leg, lo, hi in (("r", 0, n_leg), ("l", n_leg, F)):
            start = rep * target + b[lo] - b[shift]
            end = start + (b[hi] - b[lo])
            if end <= 0 or start >= scene_ms:
                continue
            at = max(0, start)
            states.append({"at_ms": at, "sequence": f"{eid}-{leg}", "position": pos[0] if not states else [0, 0], "phase_ms": at - start,
                           "loop": True, "visible": True, "draw_order": order})
    for st in states[1:]:
        st["position"] = pos[min(bisect_right_(times, st["at_ms"]) - 1, len(pos) - 1)]
    spec["entities"].append({"id": eid, "states": states})
    spec["motion"][eid] = {"times": times, "positions": pos}
    if has_behind:
        spec["entities"].append({"id": eid + "-behind", "states": [dict(st, sequence=st["sequence"] + "-behind", draw_order=order + 1,
                                                                        occlusion_mask="terrain-cover") for st in states]})
        spec["motion"][eid + "-behind"] = {"times": times, "positions": pos}
        row["behind_layer"] = "occluded by terrain pixels that are not the backdrop colour"
    row.update(verdict="stride", cycle_ms=target, cycles_in_scene=scene_ms // target, speed_change_percent=round((natural / target - 1) * 100, 2),
               turns=2 * (scene_ms // target), phase_strides=shift_strides)
    return has_behind


def bisect_right_(a, x):
    import bisect
    return bisect.bisect_right(a, x)


def _plan_family(item, row, world):
    """Hoppers, fliers, swimmers, jumpers and platforms (see ``composed_families``): a plan tuple, or ``None`` with the reason in ``row``."""
    from . import composed_families as cf
    family, why = cf.classify(item["name"])
    row["family"] = family
    if item.get("authored"):
        row["authored"] = item["authored"]
    if why:
        row.update(verdict="skipped", reason=f"stays out: {why}")
        return None
    frames = item["frames"]
    if not frames:
        row.update(verdict="skipped", reason="no recording of this object (the game never spawned it in the walk, or it is out of the level width)")
        return None
    renders = [[f["image"], tuple(f["offset"])] for f in frames]
    before = [r[1] for r in renders]
    keys = normalise_offsets(renders)
    out_frames = []
    for f, r, o in zip(frames, renders, before):
        g = dict(f, image=r[0], offset=r[1])
        shift = r[1][0] - o[0]                     # the same pixel of jitter fixed in the front and behind parts
        for part in ("front", "behind"):
            if f.get(part + "_offset") is not None:
                g[part + "_offset"] = (f[part + "_offset"][0] + shift, f[part + "_offset"][1])
        out_frames.append(g)
    frames = out_frames
    plan, info = cf.plan_object(item, frames, keys, family, world, mirror_pose)
    row.update({k: v for k, v in info.items() if k != "family"})
    if plan is None:
        row.update(verdict="skipped")
        return None
    if plan["kind"] == "still":
        f = plan["frame"]
        row.update(verdict="standing", reason=row.get("reason"), _standing={"x": f["x"], "y": f["y"], "image": f["image"], "offset": f["offset"]})
        return ("standing", item, row, None, 0)
    if plan["kind"] == "cycle":
        return ("cycle", item, row, plan, ms(len(plan["frames"])))
    return ("stride", item, row, plan, ms(2 * plan["strides"] * plan["length"]))


def _skip_reason(name: str) -> str:
    if any(w in name for w in WALKER_WORDS) and "BIG" in name:
        return "large enemy: its body box is not modelled"
    if any(w in name for w in WALKER_WORDS):
        return "not a ground walker (hops, flies, twirls or is a boss)"
    return "not a walker or plant (hoppers, fliers, water and other objects are not part of this export)"


def _plan_walker(item, row, renders, keys, terrain, width, periods):
    name = item["name"]
    frames = item["frames"]
    xs, ys = [f["x"] for f in frames], [f["y"] for f in frames]
    if terrain is None:
        row.update(verdict="skipped", reason="this tileset has no validated floor table")
        return None
    runs = {-1: moving_run(xs, ys, -1), 1: moving_run(xs, ys, 1)}
    cycles = {}
    for sign, run in runs.items():
        if run:
            found = pose_cycle(keys, run, periods.get(name))
            if found:
                cycles[sign] = (found[0], found[1], run)
    if not cycles:
        row.update(verdict="standing", reason="no clean walk cycle in the recording")
        return _standing(item, row, renders)
    periods.setdefault(name, next(iter(cycles.values()))[0])

    def poses(sign):
        period, start, _ = cycles[sign]
        return merge_equal([(keys[t], renders[t][0], renders[t][1]) for t in range(start, start + period)])

    mirrored = lambda seq: [(*mirror_pose(im, off), n) for im, off, n in seq]
    if -1 in cycles and 1 in cycles:
        left, right, art = poses(-1), poses(1), "native left and right"
    elif -1 in cycles:
        left, art = poses(-1), "right is the mirrored left"
        right = mirrored(left)
    else:
        right, art = poses(1), "left is the mirrored right"
        left = mirrored(right)
    sign = -1 if -1 in cycles else 1
    period, _, (a, b) = cycles[sign][0], cycles[sign][1], cycles[sign][2]
    speed = abs(xs[b - 1] - xs[a]) / (b - 1 - a)
    y, x0 = frames[(a + b) // 2]["y"], frames[(a + b) // 2]["x"]
    good = [x for x in xs if x < OFF_SCREEN_X]
    row.update(kind="walker", speed_px_per_frame=round(speed, 4), pose_period_frames=period, art=art, recorded_x_range=[min(good), max(good)])
    platform = find_platform(terrain, x0, y, width)
    if platform is None:
        row.update(verdict="standing", reason="the recorded position is not on continuous solid ground (slope, one-way tile or moving platform)")
        return _standing(item, row, renders)
    row.update(platform_px=list(platform), platform_width_px=platform[1] - platform[0], _y=y, _x0=x0)
    if platform[1] - platform[0] < MIN_PLATFORM:
        row.update(verdict="standing", reason=f"platform only {platform[1] - platform[0]} px wide")
        return _standing(item, row, renders)
    natural = ms(2 * (platform[1] - platform[0]) / speed)
    return ("walker", item, row, {"left": left, "right": right}, natural)


def _standing(item, row, renders):
    """A standing walker: the first recorded picture, in place."""
    index = next((t for t, (im, _) in enumerate(renders) if im is not None), None)
    if index is None:
        return None
    f = item["frames"][index]
    row["_standing"] = {"x": f["x"], "y": f["y"], "image": renders[index][0], "offset": renders[index][1]}
    return ("standing", item, row, None, 0)


# ---------------------------------------------------------------- seam test

def seam_test(signature: Callable[[int], tuple], scene_ms: int, cycle_ms: int, samples: int = 400) -> dict:
    """Seam test for one looping entity.

    ``signature(t)`` returns ``(picture key, offset, (x, y))`` of the entity at scene time ``t`` ms. Passes when the state
    at ``t`` equals the state one cycle later for ``samples`` times (position within a pixel), and the wrap from
    ``scene_ms - 1`` to ``0`` looks like an ordinary step one cycle earlier."""
    def same(a, b):
        return a[0] == b[0] and tuple(a[1]) == tuple(b[1]) and max(abs(a[2][0] - b[2][0]), abs(a[2][1] - b[2][1])) <= 1

    span = scene_ms - cycle_ms
    if span <= 0:                  # one turn in the scene: there is no earlier turn to compare with, so the wrap itself is checked
        a, b = signature(scene_ms - 1), signature(0)      # the object must not jump (the picture may turn: that is the walk's own turn)
        closes = max(abs(a[2][0] - b[2][0]), abs(a[2][1] - b[2][1])) <= 2
        return {"samples": 0, "fails": 0, "wrap_is_an_ordinary_step": closes, "passed": closes, "single_cycle": True}
    step = max(1, span // samples)
    tested = fails = 0
    for t in range(0, span, step):
        tested += 1
        fails += not same(signature(t), signature(t + cycle_ms))
    last_ok = same(signature(scene_ms - 1), signature(scene_ms - 1 - cycle_ms))
    first_ok = same(signature(0), signature(scene_ms - cycle_ms))
    return {"samples": tested, "fails": fails, "wrap_is_an_ordinary_step": last_ok and first_ok,
            "passed": fails == 0 and last_ok and first_ok}


def entity_signature(spec: dict, entity_id: str) -> Callable[[int], tuple]:
    """``signature(t)`` for :func:`seam_test`, evaluated from the scene dict with the ScummBucket compiled-scene rules:
    the last state at or before ``t`` picks the sequence, a ``motion`` track moves the entity in straight lines (rounded),
    and a looping sequence plays ``t - state start + phase_ms`` modulo its length."""
    import bisect
    entity = next(e for e in spec["entities"] if e["id"] == entity_id)
    states = entity["states"]
    starts = [s["at_ms"] for s in states]
    track = spec["motion"].get(entity_id)
    ends = {}
    for name, seq in spec["sequences"].items():
        total, acc = 0, []
        for f in seq["frames"]:
            total += f["duration_ms"]
            acc.append(total)
        ends[name] = acc

    def signature(t: int):
        state = states[bisect.bisect_right(starts, t) - 1]
        position = state["position"]
        if track:
            times, pts = track["times"], track["positions"]
            i = max(0, bisect.bisect_right(times, t) - 1)
            if i + 1 == len(times):
                position = pts[i]
            else:
                f = (t - times[i]) / (times[i + 1] - times[i])
                position = [round(a + (b - a) * f) for a, b in zip(pts[i], pts[i + 1])]
        seq = spec["sequences"][state["sequence"]]
        acc = ends[state["sequence"]]
        at = t - state["at_ms"] + state.get("phase_ms", 0)
        at = at % acc[-1] if state.get("loop") else min(at, acc[-1] - 1)
        frame = seq["frames"][bisect.bisect_right(acc, at)]
        return frame["sha256"], tuple(frame["offset"]), tuple(position)

    return signature


def run_seam_tests(spec: dict, report: dict) -> None:
    """Run :func:`seam_test` on every looping entity of ``spec`` and store the result in its report row."""
    by_id = {f"foreground-{r['entry']:02d}-{(r['object'] or 'object').replace('OBJ_', '').lower()}": r for r in report["entries"]}
    passed = failed = 0
    for entity in spec["entities"]:
        row = by_id.get(entity["id"])
        if not row or "cycle_ms" not in row:
            continue
        row["seam"] = seam_test(entity_signature(spec, entity["id"]), spec["duration_ms"], row["cycle_ms"])
        passed += row["seam"]["passed"]
        failed += not row["seam"]["passed"]
    report["summary"].update(seam_passed=passed, seam_failed=failed)


def write_composed_bundle(folder, level: str, spec: dict, files: dict, terrain_png: bytes, source: dict, label: str = "composed",
                          note: str | None = None) -> None:
    """Write a bridge bundle folder for a composed room: an animbundle/1 ``bundle.json`` whose single frame is the decoded
    terrain picture, plus ``scene/scene.json`` and ``scene/data/*`` (the scene with the enemies as entities).
    The bridge builds the room from the scene and shows the picture only as the bundle's frame."""
    from pathlib import Path
    folder = Path(folder)
    (folder / "frames").mkdir(parents=True)
    (folder / "scene").mkdir()
    (folder / "frames" / "0000.png").write_bytes(terrain_png)
    for rel, payload in files.items():
        target = folder / "scene" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    (folder / "scene" / "scene.json").write_text(json.dumps(spec, indent=2, sort_keys=True), encoding="utf-8")
    image = Image.open(BytesIO(terrain_png))
    bundle = {
        "schema": "animbundle/1", "id": f"smb3:{source['catalog_entry']}:pic0", "name": level,
        "source": source, "label": label,
        "note": note or ("Composed room: the decoded level terrain with walkers patrolling their platforms and plants repeating a closed cycle, "
                         "each its own scene entity. Authored loops; not captured behaviour. Hoppers, fliers and water enemies are not shown."),
        "canvas": {"width": image.width, "height": image.height, "transparency": "alpha",
                   "palette": "baked colours of the library picture (never re-paletted)"},
        "timebase": {"hz_num": 1000, "hz_den": 1, "unit": "millisecond"},
        "frames": [{"file": "frames/0000.png", "sha256": hashlib.sha256(terrain_png).hexdigest(), "ticks": 100, "anchor": [0, 0]}],
        "playback": {"loop": {"enabled": False, "start_frame": 0, "end_frame": 0, "verified": False},
                     "direction": "forward", "phase_ticks": 0, "flip_x": False},
        "extra": {"anchor": "top-left", "composed_scene": "scene/scene.json", "scene_ms": spec["duration_ms"], "entities": len(spec["entities"])},
    }
    (folder / "bundle.json").write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
