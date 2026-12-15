"""Replay a captured World 1-1 run as an animation: decoded terrain plus the sprites the game drew.

Input is the capture folder written by ``world11_objects.py`` (a scripted normal-play run in headless
MesenCE). For every recorded frame it draws

* the decoded terrain (the level builder's map image) cropped at the camera the game had on that frame;
* every hardware sprite the game had in sprite memory on that frame, rebuilt from CHR ROM tiles with
  the palettes of that frame, first sprite in memory on top, eight per line, behind-background flag
  honoured. That includes Mario and run-time effects as well as enemies.

Movement is **captured from one scripted run**. Nothing here is a decoded movement rule: each object's
position and pose on each frame is what the game drew in that run. Enemies that were stomped, hit or
killed by the run's star power show that.

On the frames where the capture also saved the emulator's screen (every 24th), the rebuilt picture is
compared with it, so the accuracy of the replay is measured rather than assumed.

Everything written is game data and stays private.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
import tarfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "m4_levels"))
sys.path.insert(0, str(HERE.parent / "m4_sprites"))
sys.path.insert(0, str(HERE))

import sprite_run  # noqa: E402
import world11_objects as w11  # noqa: E402
from PIL import Image  # noqa: E402

from spritemine import inventory, object_check as oc, sprite_capture as sp  # noqa: E402

VIEW_H = 192            # playfield lines; the status bar below them is not rebuilt
COMPARE_H = sp.COMPARE_PLAYFIELD
LEFT, RIGHT = 16, 240   # columns compared: the outer 16 lag while the game scrolls


def render(record, chr_rom: bytes, rgb: bytes, base: Image.Image) -> tuple[Image.Image, set]:
    """The camera view with the frame's sprites drawn on it. Also the set of (x, y) covered by sprites."""
    won: dict = {}
    on_line = [0] * 512
    for i in sp.visible(record.oam):
        y, tile, attributes, x = record.oam[4 * i:4 * i + 4]
        rows = sp.sprite_pixels(sp._tiles(chr_rom, sp.tile_offsets(record.banks, tile, len(chr_rom))), attributes)
        for r, row in enumerate(rows):
            line = y + 1 + r
            on_line[line] += 1
            if on_line[line] > sp.SPRITES_PER_LINE or line >= VIEW_H:
                continue
            for c, value in enumerate(row):
                if value and 0 <= x + c < 256:
                    won.setdefault((x + c, line), (value, attributes))
    image = base.copy()
    pixels, backdrop = image.load(), tuple(rgb[(record.palette[0] & 0x3F) * 3:(record.palette[0] & 0x3F) * 3 + 3])
    for (x, y), (value, attributes) in won.items():
        if attributes & 0x20 and pixels[x, y][:3] != backdrop:
            continue                                    # behind the background
        colour = record.palette[16 + 4 * (attributes & 3) + value] & 0x3F
        pixels[x, y] = (*rgb[colour * 3:colour * 3 + 3], 255)
    return image, set(won)


def compare(rendered: Image.Image, screen: bytes, covered: set) -> dict:
    """Pixels of the playfield (columns 16 to 239, lines 0 to 175) equal to the emulator's screen."""
    pixels = rendered.load()
    out = {"sprite_pixels": 0, "sprite_equal": 0, "terrain_pixels": 0, "terrain_equal": 0}
    for y in range(COMPARE_H):
        for x in range(LEFT, RIGHT):
            same = pixels[x, y][:3] == tuple(screen[(y * 256 + x) * 3:(y * 256 + x) * 3 + 3])
            kind = "sprite" if (x, y) in covered else "terrain"
            out[kind + "_pixels"] += 1
            out[kind + "_equal"] += same
    return out


def play_range(rows: list, after_end: int = 180) -> tuple[int, int]:
    """First recorded frame, and the frame ``after_end`` frames after the camera first reaches its far end.

    The scripted run keeps hopping at the end card until its script runs out, which is not shown.
    """
    top = max(r.camera_x for r in rows)
    far = next(i for i, r in enumerate(rows) if r.camera_x == top)
    return rows[0].frame, rows[min(far + after_end, len(rows) - 1)].frame


def run(rom_path: Path, levels: Path, library: Path, capture: Path, output: Path, report: Path, files: dict,
        rgb_profile: Path, step: int) -> dict:
    for target in (output, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    worker = sprite_run.Worker(rom_path, output.parent / "_unused", files, Path(sys.executable), rgb_profile)
    rgb = rgb_profile.read_bytes()
    level_json = next(p for p in sorted(levels.glob("world*/*.json"))
                      if json.loads(p.read_text("utf-8"))["name"] == w11.LEVEL)
    terrain = Image.open(level_json.with_suffix(".png")).convert("RGBA")
    rows = oc.parse_rows((capture / "objects.csv").read_text())
    by_frame = {r.frame: r for r in rows}
    first, last = play_range(rows)
    known = w11.library_poses(json.loads((library / "catalogue.json").read_text("utf-8")), worker.rom.chr)
    names = {value: name[4:] for name, value in sorted(worker.assembly.constants.items(), reverse=True)
             if name.startswith("OBJ_") and 0 <= value <= 0xD6}
    output.mkdir(parents=True)
    report.mkdir(parents=True)

    frames, delays, data = [], [], []
    totals = {"sprite_pixels": 0, "sprite_equal": 0, "terrain_pixels": 0, "terrain_equal": 0}
    compared = 0
    recorded = 0
    for record in sp.parse((capture / "sprites.bin").read_bytes()):
        row = by_frame.get(record.frame)
        if row is None or not first <= record.frame <= last:
            continue
        recorded += 1
        cx = max(0, min(row.camera_x, terrain.width - 256))
        cy = max(0, min(row.camera_y, terrain.height - VIEW_H))
        base = terrain.crop((cx, cy, cx + 256, cy + VIEW_H))
        image, covered = render(record, worker.rom.chr, rgb, base)
        if record.screen is not None:
            result = compare(image, record.screen, covered)
            for k, v in result.items():
                totals[k] += v
            compared += 1
        objects = []
        for owner, pose, entries in sp.poses(record, worker.rom.chr, worker.routines, worker.needed):
            if owner[0] != "object":
                continue
            slot = record.owners[entries[0]][0]
            state, ident, x, y = row.slots[slot]
            library_pose = known.get((owner[1], sp.shape(pose, worker.rom.chr)))
            objects.append({"slot": slot, "id": owner[1], "name": names.get(owner[1], str(owner[1])),
                            "state": state, "x": x, "y": y,
                            "library_pose": library_pose[2] if library_pose else None})
        data.append({"frame": record.frame, "camera_x": row.camera_x, "camera_y": row.camera_y,
                     "mario_x": row.mario_x, "mario_y": row.mario_y, "objects": objects})
        if (recorded - 1) % step == 0:
            frames.append(image.convert("RGB"))
            delays.append(round(step * 1000 / sp.FRAME_RATE))
    gif, apng = output / "world11_playback.gif", output / "world11_playback.png"
    frames[0].save(apng, format="PNG", save_all=True, append_images=frames[1:], duration=delays, loop=0)
    frames[0].save(gif, format="GIF", save_all=True, append_images=frames[1:],
                   duration=sp.gif_delays(delays), loop=0, optimize=False)
    (output / "frames.json").write_text(json.dumps(data, separators=(",", ":")), "utf-8")
    sprite_total, terrain_total = totals["sprite_pixels"], totals["terrain_pixels"]
    summary = {
        "schema": 1, "level": w11.LEVEL, "tool_git_commit": inventory.tool_commit(),
        "labels": {"terrain": "decoded (level builder map, fixed background palette)",
                   "sprites": "captured hardware sprites per frame, tiles raw from CHR ROM",
                   "movement": "captured from one scripted run, not decoded movement rules"},
        "first_frame": first, "last_frame": last, "frames_rebuilt": recorded,
        "frames_in_animation": len(frames), "every_nth_frame": step,
        "frames_compared_with_screen": compared,
        "pixels_compared": sprite_total + terrain_total,
        "sprite_pixels_compared": sprite_total, "sprite_pixels_equal": totals["sprite_equal"],
        "terrain_pixels_compared": terrain_total, "terrain_pixels_equal": totals["terrain_equal"],
        "gif_bytes": gif.stat().st_size, "apng_bytes": apng.stat().st_size,
    }
    (report / "world11_playback.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
    (output / "index.html").write_text(
        "<!doctype html><meta charset=\"utf-8\"><title>World 1-1 playback (private)</title>"
        "<style>body{font:14px sans-serif;background:#789;color:#fff}img{image-rendering:pixelated;zoom:3}</style>"
        "<h1>SMB3 World 1-1: replay of one scripted run</h1>"
        "<p><b>Labels.</b> Terrain: decoded from the ROM, drawn with a fixed background palette (animated tiles, "
        "broken blocks and collected coins are not shown). Sprites: captured from the game on every frame, including "
        "Mario and effects. <b>Movement is captured from one scripted run (with star power), not decoded movement "
        "rules.</b></p>"
        f"<p>{recorded} frames from {first} to {last}. Compared with {compared} emulator screens: "
        f"{totals['sprite_equal']}/{sprite_total} sprite pixels and {totals['terrain_equal']}/{terrain_total} "
        "terrain pixels equal.</p><img src=\"world11_playback.gif\">", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="levels folder written by spritemine.level_build")
    p.add_argument("library", type=Path, help="sprite library folder (catalogue.json)")
    p.add_argument("capture", type=Path, help="w101_natural folder written by world11_objects.py")
    p.add_argument("output", type=Path, help="New private directory")
    p.add_argument("report", type=Path, help="New private directory")
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--every", type=int, default=1, help="Keep every Nth frame in the animation (default all)")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.library, a.capture, a.output, a.report, files, a.rgb_profile, a.every)
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(f"world11_playback: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
