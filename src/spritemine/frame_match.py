"""Measure a rendered map against captured native 256x240 RGB frames.

For each frame the camera position is searched, then every playfield pixel is
compared. Sprite rectangles from the matching OAM dump, when present, give a
second figure that leaves those pixels out.
"""
from __future__ import annotations

import hashlib
import random
from pathlib import Path

from PIL import Image, ImageChops

WIDTH, PLAYFIELD = 256, 192      # rows below 192 are the status bar
LEFT = 8                         # leftmost column can be clipped by the PPU
LEFT_FRINGE = 16                 # the same lag shows on this side when scrolling back to the left
FRINGE = 240                     # horizontal scrolling updates palette attributes late right of this
ACCEPT = 0.90                    # below this a frame is "not this level"


def load_frames(folders) -> list[dict]:
    """Unique frames; duplicates (replays) are counted once."""
    seen: dict[str, dict] = {}
    for folder in folders:
        for path in sorted(Path(folder).rglob("*screen_rgb.bin")):
            data = path.read_bytes()
            if len(data) != WIDTH * 240 * 3:
                raise ValueError(f"Not a 256x240 RGB24 frame: {path}")
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen:
                continue
            oam_path = path.with_name(path.name.replace("screen_rgb.bin", "oam.bin"))
            oam = oam_path.read_bytes() if oam_path.is_file() else None
            seen[digest] = {"sha256": digest, "data": data, "oam": oam, "name": path.name}
    return list(seen.values())


def sprite_mask(oam: bytes) -> set:
    """Pixels inside any on-screen 8x16 sprite rectangle."""
    mask = set()
    for i in range(0, min(len(oam), 256), 4):
        y, x = oam[i], oam[i + 3]
        if y >= 0xEF:
            continue
        mask.update((px, py) for py in range(y + 1, y + 17) for px in range(x, x + 8))
    return mask


def locate(image: Image.Image, data: bytes, samples: int = 160, near=()) -> tuple[int, int, int]:
    """Best camera offset as (mismatching samples, x, y).

    ``near`` lists earlier (x, y) positions; a good hit beside one skips the full search.
    """
    width, height = image.size
    pixels = image.tobytes()
    rng = random.Random(0)
    points = [(rng.randrange(LEFT, WIDTH), rng.randrange(0, PLAYFIELD)) for _ in range(samples)]
    wanted = [((y * width + x) * 3, data[(y * WIDTH + x) * 3:(y * WIDTH + x) * 3 + 3]) for x, y in points]
    max_x, max_y = max(0, width - WIDTH), max(0, height - PLAYFIELD)

    def search(offsets, best):
        for ox, oy in offsets:
            shift = (oy * width + ox) * 3
            misses = 0
            for at, color in wanted:
                if pixels[at + shift:at + shift + 3] != color:
                    misses += 1
                    if misses >= best[0]:
                        break
            else:
                best = (misses, ox, oy)
        return best

    best = (samples + 1, 0, 0)
    for nx, ny in near:
        best = search([(x, ny) for x in range(max(0, nx - 24), min(max_x, nx + 24) + 1)], best)
    if best[0] <= samples // 20:
        return best
    return search(((x, y) for y in range(max_y + 1) for x in range(max_x + 1)), best)


def measure(image: Image.Image, frame: dict, ox: int, oy: int, skip_cells=(), pinned=None) -> dict:
    """Count equal playfield pixels. ``skip_cells`` are 16x16 map cells to leave out entirely.

    ``pinned`` is (first, resume, camera y) for a split screen: from screen line ``resume`` down
    the picture shows the map as if the camera were at ``camera y``, whatever ``oy`` is. Lines
    from ``first`` up to ``resume`` are drawn while the screen is being switched and are not counted.

    Screen pixels that fall outside the map are not counted. ``core`` leaves out the right scroll
    fringe; ``inner`` leaves out both side fringes, for
    captures that scroll in both directions.
    """
    width, height = image.size
    pixels, data = image.tobytes(), frame["data"]
    mask = sprite_mask(frame["oam"]) if frame["oam"] else set()
    total = same = clear_total = clear_same = core_total = core_same = inner_total = inner_same = 0
    for y in range(PLAYFIELD):
        if pinned and pinned[0] <= y < pinned[1]:
            continue
        top = pinned[2] if pinned and y >= pinned[1] else oy
        for x in range(LEFT, WIDTH):
            if not (0 <= x + ox < width and 0 <= y + top < height):
                continue
            if skip_cells and ((x + ox) // 16, (y + top) // 16) in skip_cells:
                continue
            a = ((y + top) * width + x + ox) * 3
            b = (y * WIDTH + x) * 3
            equal = pixels[a:a + 3] == data[b:b + 3]
            total += 1
            same += equal
            if (x, y) not in mask:
                clear_total += 1
                clear_same += equal
                if x < FRINGE:
                    core_total += 1
                    core_same += equal
                if LEFT_FRINGE <= x < FRINGE:
                    inner_total += 1
                    inner_same += equal
    return {"pixels": total, "equal": same, "pixels_outside_sprites": clear_total,
            "equal_outside_sprites": clear_same, "core_pixels": core_total, "core_equal": core_same,
            "inner_pixels": inner_total, "inner_equal": inner_same,
            "sprite_mask": bool(frame["oam"])}


def match_near(variants: list, frame: dict, x: int, y: int, slack_x: int = 8, slack_y: int = 4,
               skip_cells=(), pinned=None) -> tuple[dict, int, int, int]:
    """Measure a frame whose camera position is already roughly known.

    ``x, y`` come from the emulator's scroll registers, which can be a few pixels ahead of the
    picture. Every offset within the slack is compared over the whole playfield between the two
    scroll fringes, so repeating backgrounds cannot pull the match to a wrong position.
    Returns (measurement, x, y, variant index).
    """
    width, height = variants[0].size
    # The camera can sit a few pixels past an edge of the map; those pixels are not compared.
    low_x, high_x = 0, max(0, width - FRINGE)
    low_y, high_y = -slack_y, max(0, height - PLAYFIELD) + slack_y
    x, y = min(max(x, low_x), high_x), min(max(y, 0), max(0, height - PLAYFIELD))
    box = (LEFT_FRINGE, 0, FRINGE, PLAYFIELD)
    picture = Image.frombytes("RGB", (WIDTH, 240), frame["data"]).crop(box)
    hidden = Image.new("L", (WIDTH, 240), 0)
    for px, py in (sprite_mask(frame["oam"]) if frame["oam"] else ()):
        if px < WIDTH and py < 240:
            hidden.putpixel((px, py), 255)
    hidden = hidden.crop(box)

    def differing(image, ox, oy):
        expected = image.crop((ox + box[0], oy, ox + box[2], oy + box[3]))
        if pinned:
            _, resume, top = pinned
            expected.paste(image.crop((ox + box[0], top + resume, ox + box[2], top + box[3])), (0, resume))
        delta = ImageChops.difference(picture, expected)
        red, green, blue = delta.split()
        worst = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        worst.paste(0, mask=hidden)
        if pinned:
            worst.paste(0, (0, pinned[0], worst.width, pinned[1]))
        # Blank whatever hangs over the edge of the map (crop fills it with black).
        over_right, over_top = ox + box[2] - width, -oy
        over_bottom = 0 if pinned else oy + PLAYFIELD - height
        if over_right > 0:
            worst.paste(0, (worst.width - over_right, 0, worst.width, worst.height))
        if over_top > 0:
            worst.paste(0, (0, 0, worst.width, over_top))
        if over_bottom > 0:
            worst.paste(0, (0, worst.height - over_bottom, worst.width, worst.height))
        for first, last, camera in (((0, pinned[0], oy), (pinned[1], PLAYFIELD, pinned[2])) if pinned
                                    else ((0, PLAYFIELD, oy),)):
            for cx, cy in skip_cells:
                left, top = cx * 16 - ox - box[0], cy * 16 - camera
                if -16 < left < worst.width and first - 16 < top < last:
                    worst.paste(0, (left, max(top, first), left + 16, min(top + 16, last)))
        return worst.width * worst.height - worst.histogram()[0]

    # Nearest offsets first, so that featureless frames stay at the reported position.
    offsets = sorted(((ox, oy) for ox in range(max(low_x, x - slack_x), min(high_x, x + slack_x) + 1)
                      for oy in range(max(low_y, y - slack_y), min(high_y, y + slack_y) + 1)),
                     key=lambda o: abs(o[0] - x) + abs(o[1] - y))
    best = (None, x, y, 0)
    for index, image in enumerate(variants):
        for ox, oy in offsets:
            count = differing(image, ox, oy)
            if best[0] is None or count < best[0]:
                best = (count, ox, oy, index)
            if not count:
                break
        if not best[0]:
            break
    _, ox, oy, index = best
    return measure(variants[index], frame, ox, oy, skip_cells, pinned), ox, oy, index


def compare_folders(variants: list[Image.Image], folders) -> dict:
    """``variants`` are renders of one level, one per background animation frame."""
    matched, unmatched = [], 0
    previous: list = []
    for frame in load_frames(folders):
        found = None
        # Neighbouring captures usually share a camera position: try known ones first.
        for ox, oy, v in previous:
            result = measure(variants[v], frame, ox, oy)
            if result["equal_outside_sprites"] >= 0.999 * result["pixels_outside_sprites"]:
                found = (result, ox, oy, v)
                break
        if found is None:
            misses, ox, oy = locate(variants[0], frame["data"], near=[p[:2] for p in previous[:3]])
            if misses <= 40:
                options = [(measure(image, frame, ox, oy), ox, oy, v) for v, image in enumerate(variants)]
                found = max(options, key=lambda o: o[0]["equal_outside_sprites"])
        if found is None or found[0]["equal_outside_sprites"] < ACCEPT * found[0]["pixels_outside_sprites"]:
            unmatched += 1
            continue
        result, ox, oy, v = found
        if (ox, oy, v) not in previous:
            previous.insert(0, (ox, oy, v))
        matched.append({"frame_sha256": frame["sha256"], "camera_x": ox, "camera_y": oy,
                        "animation_frame": v, **result})

    def total(key):
        return sum(m[key] for m in matched)

    covered = set()
    for m in matched:
        covered.update(range(m["camera_x"] + LEFT, m["camera_x"] + WIDTH))
    return {
        "frames_unique": len(matched) + unmatched,
        "frames_matched": len(matched),
        "frames_not_this_level": unmatched,
        "pixels_equal": total("equal"), "pixels_compared": total("pixels"),
        "pixels_equal_outside_sprites": total("equal_outside_sprites"),
        "pixels_compared_outside_sprites": total("pixels_outside_sprites"),
        "pixels_equal_columns_8_to_239_outside_sprites": total("core_equal"),
        "pixels_compared_columns_8_to_239_outside_sprites": total("core_pixels"),
        "level_columns_covered_px": len(covered), "level_width_px": variants[0].size[0],
        "frames": matched,
    }
