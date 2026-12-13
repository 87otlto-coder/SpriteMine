"""Measure a rendered map against captured native 256x240 RGB frames.

For each frame the camera position is searched, then every playfield pixel is
compared. Sprite rectangles from the matching OAM dump, when present, give a
second figure that leaves those pixels out.
"""
from __future__ import annotations

import hashlib
import random
from pathlib import Path

from PIL import Image

WIDTH, PLAYFIELD = 256, 192      # rows below 192 are the status bar
LEFT = 8                         # leftmost column can be clipped by the PPU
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


def measure(image: Image.Image, frame: dict, ox: int, oy: int) -> dict:
    width = image.size[0]
    pixels, data = image.tobytes(), frame["data"]
    mask = sprite_mask(frame["oam"]) if frame["oam"] else set()
    total = same = clear_total = clear_same = core_total = core_same = 0
    for y in range(PLAYFIELD):
        for x in range(LEFT, WIDTH):
            a = ((y + oy) * width + x + ox) * 3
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
    return {"pixels": total, "equal": same, "pixels_outside_sprites": clear_total,
            "equal_outside_sprites": clear_same, "core_pixels": core_total, "core_equal": core_same,
            "sprite_mask": bool(frame["oam"])}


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
