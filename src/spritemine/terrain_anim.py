"""Animated level terrain: the picture of a level once per background animation page, as a closed loop.

The game animates background tiles (coins, question blocks, and in some tilesets water, lava, muncher plants) by swapping a
CHR page into the second background half every few frames (prg030 animation code; see ``asset_enemies.animation_pages``).
This module turns the pictures rendered for each page into a ScummBucket scene (format version 5) with one full-picture
entity that steps through them with the game's own timing; the loop closes because the page cycle repeats exactly.
Nothing here reads the ROM: the pictures and the page cycle come in as arguments. Label: ``rendered`` (decoded tiles drawn with
the game's CHR pages), never ``captured``.
"""
from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageChops

from .enemy_loops import FPS, Members, ms

CELL = 16


def animated_cells(images: list[Image.Image]) -> int:
    """Number of 16 x 16 pixel cells whose pixels differ between any picture and the first."""
    base = images[0].convert("RGB")
    cells: set = set()
    for image in images[1:]:
        diff = ImageChops.difference(base, image.convert("RGB")).convert("L").point(lambda v: 255 if v else 0)
        if diff.getbbox() is None:
            continue
        width, height = diff.size
        px = diff.load()
        for cy in range(0, height, CELL):
            for cx in range(0, width, CELL):
                if (cx, cy) in cells:
                    continue
                if any(px[x, y] for y in range(cy, min(cy + CELL, height)) for x in range(cx, min(cx + CELL, width))):
                    cells.add((cx, cy))
    return len(cells)


def compose(level: str, pages: list[Image.Image], ticks: int, *, still: Image.Image | None = None):
    """``pages``: one picture per step of the game's page cycle in order (the same picture may repeat), each shown for ``ticks``
    game frames. ``still``: the library's static picture, to check that it is one of the pages.
    Returns ``(scene, data files, report)``; ``scene`` is ``None`` when no picture differs (nothing animates)."""
    if not pages or ticks < 1:
        raise ValueError("terrain animation needs at least one page and a positive tick count")
    size = pages[0].size
    if any(p.size != size for p in pages):
        raise ValueError("animation pages differ in size")
    rgb = [p.convert("RGB") for p in pages]
    distinct = {p.tobytes() for p in rgb}
    report = {"level": level, "size": list(size), "steps": len(pages), "ticks_per_step": ticks, "distinct_pictures": len(distinct),
              "cycle_game_frames": len(pages) * ticks, "cycle_ms": ms(len(pages) * ticks), "animated": len(distinct) > 1}
    if still is not None:
        report["still_matches_a_page"] = any(still.convert("RGB").tobytes() == p.tobytes() for p in rgb) if still.size == size else False
    if len(distinct) < 2:
        report["animated_cells"] = 0
        return None, {}, report
    report["animated_cells"] = animated_cells(rgb)
    members = Members()
    frames, spent = [], 0
    for n, page in enumerate(rgb):
        refs = members.png(page.convert("RGBA"))
        end = ms((n + 1) * ticks)                   # cumulative rounding: the loop is exactly the cycle length
        frames.append({**refs, "offset": [0, 0], "duration_ms": end - spent})
        spent = end
    background = members.png(rgb[0].convert("RGBA"))
    report["png_bytes"] = {path: len(payload) for path, payload in members.files.items()}
    report["frames"] = len(frames)
    spec = {
        "version": 5, "size": list(size), "camera": [0, 0], "palettes": {}, "occlusion_masks": {}, "motion": {},
        "background": background, "duration_ms": spent,
        "sequences": {"terrain": {"frames": frames, "provenance": {
            "kind": "rendered", "label": "decoded level tiles drawn with the game's background animation pages; not captured",
            "part": "terrain-animated", "level": level, "ticks_per_step": ticks, "steps": len(pages), "fps": FPS}}},
        "entities": [{"id": "foreground-terrain", "states": [{"at_ms": 0, "sequence": "terrain", "position": [0, 0], "phase_ms": 0,
                                                                  "loop": True, "visible": True, "draw_order": 0}]}],
        "source": {"kind": "terrain-animation"},
    }
    return spec, members.files, report


def picture_bytes(image: Image.Image) -> bytes:
    buf = BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()
