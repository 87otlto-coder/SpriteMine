"""Replay a captured World 1-1 run as an animation: decoded terrain plus the sprites the game drew.

Input is the capture folder written by ``world11_objects.py`` (a scripted normal-play run in headless
MesenCE). For every recorded frame it draws

* the decoded terrain, drawn with the background pattern pages the game had on that frame (this is
  what animates the question blocks) and the tile memory of the latest snapshot at or before the frame
  (tiles.bin when the capture has it: tile memory on every change, applied one frame later than it is written, as measured;
  older captures saved it every 150 frames, so blocks Mario hit showed up to 150 frames late);
* the hardware sprites the game had in sprite memory on that frame, rebuilt from CHR ROM tiles with
  that frame's palettes, first sprite in memory on top, behind-background flag honoured.

Views: ``camera`` is the game's 256-pixel window scrolling over the map; ``panorama`` is the whole
map with a fixed camera, so enemies are seen moving across the level. ``--hide-mario`` leaves out the
sprites drawn by the player routine; the panorama draws only sprites owned by object slots (enemies,
items, plants, block bounces), so Mario, score popups and other effects are not in it.

Movement is **captured from one scripted run**. Nothing here is a decoded movement rule: each object's
position and pose on each frame is what the game's own code produced in that run. It still depends on
what Mario did in the run: stomped or star-killed enemies, and plants that hide when he stands near.

With ``--drive sim_positions.json`` (written by ``enemy_check.py``) the enemies are instead moved to the
positions the game's own object routines give when run on the 6502 from the ROM, free-running (no
resynchronisation) while Mario, scroll, other objects and tiles are replayed from the capture. Sprite shapes
and poses are still the captured hardware sprites; only their positions are simulated.

On the frames where the capture also saved the emulator's screen (every 24th), the camera view is
rebuilt and compared with it, so the accuracy is measured rather than assumed.

Everything written is game data and stays private.
"""
from __future__ import annotations

import argparse
import copy
import csv
import json
import shutil
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "m4_levels"))
sys.path.insert(0, str(HERE.parent / "m4_sprites"))
sys.path.insert(0, str(HERE))

import native_check  # noqa: E402
import sprite_run  # noqa: E402
import world11_objects as w11  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from spritemine import inventory, object_check as oc, sprite_capture as sp  # noqa: E402

TERRAIN_LAG = int(__import__("os").environ.get("SM_TERRAIN_LAG", "1"))   # frames between tile memory and picture
VIEW_H = 192            # playfield lines; the status bar below them is not rebuilt
COMPARE_H = sp.COMPARE_PLAYFIELD
LEFT, RIGHT = 16, 240   # columns compared: the outer 16 lag while the game scrolls
ROWS, TILE_MEM = 27, native_check.TILE_MEM


class Terrain:
    """The decoded map drawn for a frame: tile snapshot and background pattern pages."""

    def __init__(self, checker, level: dict, capture: Path, rows: list):
        self.checker, self.level = checker, level
        self.columns = len(level["tiles"][0])
        self.snapshots = [(-1, self.grid((capture / "tile_mem.bin").read_bytes()))]
        if (capture / "tiles.bin").exists():
            # every change of tile memory with its frame (SM_TILELOG): blocks change on the frame the game changes them
            data, size = (capture / "tiles.bin").read_bytes(), 4 + 0x1950
            for at in range(0, len(data) - size + 1, size):
                self.snapshots.append((int.from_bytes(data[at:at + 4], "little"), self.grid(data[at + 4:at + size])))
        else:
            with (capture / "frames.csv").open(newline="") as handle:
                for record in csv.DictReader(handle):
                    data = (capture / f"{record['capture']}_mem.bin").read_bytes()
                    self.snapshots.append((int(record["frame"]), self.grid(data)))
        self.cache: dict = {}
        self.override: dict = {}     # frame -> second background page to use instead of the one recorded

    def grid(self, memory: bytes):
        if len(memory) != TILE_MEM:
            raise ValueError("short tile memory dump")
        return native_check.grid_from_tile_mem(memory, False, ROWS, self.columns, None)

    def at(self, frame: int, banks: bytes) -> Image.Image:
        index = max(i for i, (f, _) in enumerate(self.snapshots) if f <= frame - TERRAIN_LAG)
        second = self.override.get(frame, banks[1])
        pages = (banks[0], banks[0] + 1, second, second + 1)
        key = (index, pages)
        if key not in self.cache:
            shown = dict(self.level, grid=self.snapshots[index][1])
            self.cache[key] = self.checker.renderer.image(shown, self.level["tileset"], pages).convert("RGBA")
        return self.cache[key]


def won_pixels(record, chr_rom: bytes, keep, limit_lines: bool) -> dict:
    """(x, line) -> (colour index, attributes) of the sprite pixel that wins, as on the hardware."""
    won: dict = {}
    on_line = [0] * 512
    for i in sp.visible(record.oam):
        if not keep(record, i):
            continue
        y, tile, attributes, x = record.oam[4 * i:4 * i + 4]
        rows = sp.sprite_pixels(sp._tiles(chr_rom, sp.tile_offsets(record.banks, tile, len(chr_rom))), attributes)
        for r, row in enumerate(rows):
            line = y + 1 + r
            on_line[line] += 1
            if line >= VIEW_H or (limit_lines and on_line[line] > sp.SPRITES_PER_LINE):
                continue
            for c, value in enumerate(row):
                if value and 0 <= x + c < 256:
                    won.setdefault((x + c, line), (value, attributes))
    return won


def driven(record, simulated: dict, rows_by_frame: dict):
    """A copy of ``record`` whose object sprites are moved from the captured position of their slot to the
    position the game's own routines give (``enemy_check.py``). Returns (record, largest shift in pixels)."""
    slots = simulated.get(str(record.frame))
    if not slots:
        return record, 0
    row = rows_by_frame[record.frame]
    oam = bytearray(record.oam)
    biggest = 0
    for i in range(64):
        slot = record.owners[i][0]
        if slot < 8 and str(slot) in slots and row.slots[slot][0] == 2:
            sx, sy = slots[str(slot)]
            dx, dy = sx - row.slots[slot][2], sy - row.slots[slot][3]
            oam[4 * i] = (oam[4 * i] + dy) & 0xFF
            oam[4 * i + 3] = (oam[4 * i + 3] + dx) & 0xFF
            biggest = max(biggest, abs(dx), abs(dy))
    clone = copy.copy(record)
    clone.oam = bytes(oam)
    return clone, biggest


def load_poof(library: Path, chr_rom: bytes) -> list[list]:
    """The 31 frames of the library's SObj_Poof routine, each a list of (dx, dy, 16 rows of RGB-index) sprites.
    Colours are NES palette indexes the capture recorded; pixel 0 is transparent."""
    entry = next(e for e in json.loads((library / "catalogue.json").read_text("utf-8")) if e.get("name") == "SObj_Poof")
    poses = entry["poses"]
    steps = max(entry["animations"], key=lambda a: a["frames"])["steps"]
    out = []
    for step in steps:
        pose = poses[step["pose"]]
        sprites = []
        for sprite in pose["sprites"]:
            tiles = chr_rom[sprite["chr_offset_top"]:sprite["chr_offset_top"] + 16] + \
                chr_rom[sprite["chr_offset_bottom"]:sprite["chr_offset_bottom"] + 16]
            rows = sp.sprite_pixels(tiles, (0x40 if sprite["flip_h"] else 0) | (0x80 if sprite["flip_v"] else 0))
            sprites.append((sprite["dx"], sprite["dy"], rows, sprite["colours"]))
        out.extend([sprites] * step["frames"])
    return out


def draw_poof(image: Image.Image, sprites: list, x: int, y: int, rgb: bytes) -> None:
    """One frame of the library's SObj_Poof puff, centred on world position (x, y)."""
    for dx, dy, pixels, cols in sprites:
        for r, row in enumerate(pixels):
            for c, colour in enumerate(row):
                if colour:
                    n = cols[colour - 1] & 0x3F
                    px, py = x - 8 + dx + c, y - 8 + dy + r
                    if 0 <= px < image.width and 0 <= py < image.height:
                        image.putpixel((px, py), tuple(rgb[3 * n:3 * n + 3]) + (255,))


def puff_events(rows: list, routine_ids, edge: int = 24) -> list[dict]:
    """Authored: walking enemies that the game despawned or spawned at the edge of its 256 pixel view. A panorama
    has no view edge, so these get a puff of smoke instead of a pop. Returns {frame, x, y, kind}."""
    events = []
    previous = None
    for row in rows:
        if previous is not None:
            for slot in range(len(row.slots)):
                (ps, pid, px, py), (cs, cid, cx_, cy_) = previous.slots[slot], row.slots[slot]
                if ps == 2 and pid in routine_ids and cs == 0 and not (previous.camera_x + edge <= px <= previous.camera_x + 256 - edge):
                    events.append({"frame": previous.frame, "x": px, "y": py, "kind": "leaves"})
                if cs == 2 and cid in routine_ids and (ps != 2 or pid != cid) and not (row.camera_x + edge <= cx_ <= row.camera_x + 256 - edge):
                    events.append({"frame": row.frame, "x": cx_, "y": cy_, "kind": "enters"})
        previous = row
    return events


def draw(image: Image.Image, record, won: dict, rgb: bytes, origin: tuple[int, int]) -> None:
    """Paint winning sprite pixels onto ``image``; ``origin`` is where screen (0, 0) lies on it."""
    pixels = image.load()
    backdrop = tuple(rgb[(record.palette[0] & 0x3F) * 3:(record.palette[0] & 0x3F) * 3 + 3])
    for (x, line), (value, attributes) in won.items():
        dest = (x + origin[0], line + origin[1])
        if dest[0] >= image.width or dest[1] >= image.height:
            continue
        if attributes & 0x20 and pixels[dest][:3] != backdrop:
            continue                                    # behind the background
        colour = record.palette[16 + 4 * (attributes & 3) + value] & 0x3F
        pixels[dest] = (*rgb[colour * 3:colour * 3 + 3], 255)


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


def clamp(row, terrain_size: tuple[int, int]) -> tuple[int, int]:
    """Camera of a frame. ``row`` must be the previous frame's log row: the picture on screen was drawn
    from the scroll registers the game had latched before the frame's own update (measured: one frame
    behind)."""
    return (max(0, min(row.camera_x, terrain_size[0] - 256)), max(0, min(row.camera_y, terrain_size[1] - VIEW_H)))


def tracks(rows: list, poses: dict, names: dict, first: int, last: int) -> list[dict]:
    """One track per object instance: what the game did with it, frame by frame."""
    out = []
    for inst in oc.instances([r for r in rows if first <= r.frame <= last]):
        points = oc.track(rows, inst)
        out.append({"slot": inst.slot, "id": inst.ident, "name": names.get(inst.ident, str(inst.ident)),
                    "first_frame": inst.first_frame, "last_frame": inst.last_frame,
                    "frames": [[f, x, y, s, poses.get((f, inst.slot))] for f, x, y, s in points]})
    return out


def trail_image(terrain: Image.Image, found: list[dict]) -> Image.Image:
    """The map with each object's path: a line through its positions, a dot where it first appeared."""
    image = terrain.copy()
    marks = ImageDraw.Draw(image)
    palette = [(255, 0, 0), (255, 255, 0), (255, 0, 255), (0, 255, 255), (255, 128, 0), (0, 0, 255)]
    for n, track in enumerate(found):
        spots = [(x + 8, y + 8) for _, x, y, state, _ in track["frames"] if state == 2]
        if len(spots) > 1:
            marks.line(spots, fill=palette[n % len(palette)] + (255,), width=1)
        if spots:
            marks.ellipse([spots[0][0] - 3, spots[0][1] - 3, spots[0][0] + 3, spots[0][1] + 3],
                          outline=(255, 255, 255, 255))
    return image


class Lazy:
    """A sequence of frames drawn only when saving reaches them (a full-map frame is 3.6 MB, and Pillow's PNG writer
    needs a sequence with a length, not a generator)."""

    def __init__(self, count: int, make):
        self.count, self.make = count, make

    def __len__(self) -> int:
        return self.count

    def __iter__(self):
        return (self.make(n) for n in range(self.count))


def run(rom_path: Path, levels: Path, library: Path, capture: Path, output: Path, report: Path, files: dict,
        rgb_profile: Path, step: int, view: str, hide_mario: bool, drive: Path | None = None,
        all_sprites: bool = False, persist: bool = False) -> dict:
    for target in (output, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    scratch = Path(tempfile.mkdtemp(prefix="playback-"))
    try:
        checker = native_check.Checker(rom_path, scratch, files, Path(sys.executable), rgb_profile)
        worker = sprite_run.Worker(rom_path, scratch, files, Path(sys.executable), rgb_profile)
        rgb = rgb_profile.read_bytes()
        level_json = next(p for p in sorted(levels.glob("world*/*.json"))
                          if json.loads(p.read_text("utf-8"))["name"] == w11.LEVEL)
        level = json.loads(level_json.read_text("utf-8"))
        rows = oc.parse_rows((capture / "objects.csv").read_text())
        by_frame = {r.frame: r for r in rows}
        simulated = json.loads(drive.read_text("utf-8")) if drive else {}
        largest = {"shift": 0}
        scrolled = {f + 1: r for f, r in by_frame.items()}      # the row whose scroll the screen shows
        first, last = play_range(rows)
        terrain = Terrain(checker, level, capture, rows)
        catalogue = json.loads((library / "catalogue.json").read_text("utf-8"))
        known = w11.library_poses(catalogue, worker.rom.chr)
        names = {value: name[4:] for name, value in sorted(worker.assembly.constants.items(), reverse=True)
                 if name.startswith("OBJ_") and 0 <= value <= 0xD6}
        routines = worker.routines

        def is_mario(record, i):
            slot, _, where = record.owners[i]
            return slot == sp.NOT_AN_OBJECT and routines.at(where) == "Player_Draw"

        suppress: dict = {}          # frame -> slots whose captured sprites persist.py replaces with the full picture
        if view == "panorama" and all_sprites:
            def keep(record, i):
                return record.owners[i][0] not in suppress.get(record.frame, ())   # everything as captured
        elif view == "panorama":
            def keep(record, i):
                return record.owners[i][0] < 8             # sprites owned by an object slot only
        elif hide_mario:
            def keep(record, i):
                return not is_mario(record, i)
        else:
            def keep(record, i):
                return True

        records = [r for r in sp.parse((capture / "sprites.bin").read_bytes())
                   if first <= r.frame <= last and r.frame in by_frame]
        picked = records[::step]
        by_record = {r.frame: r for r in records}
        # The game swaps the animated background page for the level clear screen (card, black fade). That page holds
        # other tiles, so coins and bricks showed a placeholder picture at the end. On those frames use the page the
        # game's own rule gives, PT2_Anim[(Counter_1 & $18) >> 3], with Counter_1 from the capture's RAM log.
        anim = [worker.rom.prg[worker.assembly.label_offsets["PT2_Anim"] + i] for i in range(4)]
        odd = [r.frame for r in records if r.banks[1] not in anim]
        if odd:
            import enemy_check
            ram = enemy_check.read_ram_log(capture / "ram.bin")
            counter = worker.assembly.labels["Counter_1"]
            for f in odd:
                if f in ram:
                    terrain.override[f] = anim[(ram[f][counter] & 0x18) >> 3]
        size = terrain.at(records[0].frame, records[0].banks).size
        quant = Image.new("P", (1, 1))
        quant.putpalette(list(rgb[:192]) + [0] * 576)

        puffs = puff_events([by_frame[f] for f in sorted(by_frame) if first <= f <= last], set(__import__("enemy_check").ROUTINES)) \
            if view == "panorama" and all_sprites and not persist else []
        poof_poses = load_poof(library, worker.rom.chr) if puffs else []
        layers = None
        if persist and view == "panorama" and all_sprites:
            import persist as persist_mod
            labels = {**worker.assembly.constants, **worker.assembly.labels}
            snaps = [(-1, (capture / "sram.bin").read_bytes())]
            with (capture / "frames.csv").open(newline="") as handle:
                for rec in csv.DictReader(handle):
                    snaps.append((int(rec["frame"]), (capture / f"{rec['capture']}_sram.bin").read_bytes()))
            layers = persist_mod.build(worker, level, capture, rows, first, last, labels, worker.assembly.label_offsets,
                                       snaps, size[0], by_record)
            suppress.update(layers.suppress)
        totals = {"sprite_pixels": 0, "sprite_equal": 0, "terrain_pixels": 0, "terrain_equal": 0}
        compared = 0
        poses: dict = {}
        data = []

        def frame_image(record):
            row = by_frame[record.frame]
            base = terrain.at(record.frame, record.banks)
            cx, cy = clamp(scrolled.get(record.frame, row), size)
            if view == "panorama":
                image = base.copy()
                if layers:
                    for oam, banks, lx, ly, pf in layers.by_frame.get(record.frame, []):
                        under = SimpleNamespace(oam=oam, banks=banks, palette=by_record.get(pf, record).palette)
                        draw(image, under, won_pixels(under, worker.rom.chr, lambda r, i: True, False), rgb, (lx, ly))
                shown, shift = driven(record, simulated, by_frame) if drive else (record, 0)
                largest["shift"] = max(largest["shift"], shift)
                draw(image, shown, won_pixels(shown, worker.rom.chr, keep, False), rgb, (cx, cy))
                for ev in puffs:                       # authored puffs at the edge of the game's view
                    n = record.frame - ev["frame"] - 1 if ev["kind"] == "leaves" else record.frame - ev["frame"] + len(poof_poses)
                    if 0 <= n < len(poof_poses):
                        draw_poof(image, poof_poses[n], ev["x"] + 8, ev["y"] + 8, rgb)
            else:
                image = base.crop((cx, cy, cx + 256, cy + VIEW_H))
                draw(image, record, won_pixels(record, worker.rom.chr, keep, True), rgb, (0, 0))
            return image.convert("RGB").quantize(palette=quant, dither=Image.Dither.NONE)

        # Accuracy: the camera view with every sprite, on the frames that have the emulator's screen.
        for record in records:
            if record.screen is None:
                continue
            row = by_frame[record.frame]
            cx, cy = clamp(scrolled.get(record.frame, row), size)
            image = terrain.at(record.frame, record.banks).crop((cx, cy, cx + 256, cy + VIEW_H))
            won = won_pixels(record, worker.rom.chr, lambda r, i: True, True)
            draw(image, record, won, rgb, (0, 0))
            for k, v in compare(image, record.screen, set(won)).items():
                totals[k] += v
            compared += 1

        for record in records:
            row = by_frame[record.frame]
            objects = []
            for owner, pose, entries in sp.poses(record, worker.rom.chr, routines, worker.needed):
                if owner[0] != "object":
                    continue
                slot = record.owners[entries[0]][0]
                state, ident, x, y = row.slots[slot]
                library_pose = known.get((owner[1], sp.shape(pose, worker.rom.chr)))
                number = library_pose[2] if library_pose else None
                poses[(record.frame, slot)] = number
                objects.append({"slot": slot, "id": owner[1], "name": names.get(owner[1], str(owner[1])),
                                "state": state, "x": x, "y": y, "library_pose": number})
            data.append({"frame": record.frame, "camera_x": row.camera_x, "camera_y": row.camera_y,
                         "mario_x": row.mario_x, "mario_y": row.mario_y, "objects": objects})

        output.mkdir(parents=True)
        report.mkdir(parents=True)
        delay = round(step * 1000 / sp.FRAME_RATE)
        delays = [delay] * len(picked)
        stem = f"world11_{view}" + ("_mario" if all_sprites and view == "panorama" else "") + ("_persist" if persist else "") + ("_no_mario" if hide_mario and view == "camera" else "")
        gif, apng = output / f"{stem}.gif", output / f"{stem}.png"
        frames = (frame_image(r) for r in picked)
        head = next(frames)
        head.save(gif, format="GIF", save_all=True, append_images=frames, duration=sp.gif_delays(delays),
                  loop=0, optimize=False)
        rest = Lazy(len(picked) - 1, lambda n: frame_image(picked[n + 1]).convert("RGB"))
        frame_image(picked[0]).convert("RGB").save(apng, format="PNG", save_all=True, append_images=rest,
                                                   duration=delays, loop=0)
        (output / "frames.json").write_text(json.dumps(data, separators=(",", ":")), "utf-8")
        found = tracks(rows, poses, names, first, last)
        (output / "tracks.json").write_text(json.dumps(found, separators=(",", ":")), "utf-8")
        trail_image(terrain.at(records[0].frame, records[0].banks), found).save(output / "enemy_tracks.png")
        sprite_total, terrain_total = totals["sprite_pixels"], totals["terrain_pixels"]
        summary = {
            "schema": 1, "level": w11.LEVEL, "tool_git_commit": inventory.tool_commit(), "view": view,
            "hide_mario": (hide_mario or view == "panorama") and not all_sprites, "all_sprites": all_sprites, "authored_puffs": len(puffs), "terrain_page_overrides": {"frames": len(terrain.override), "first": min(terrain.override, default=None), "pages": sorted(set(terrain.override.values()))}, "persisting_enemies": layers.report if layers else None,
            "labels": {"terrain": "decoded (level builder; tile memory from the capture; pattern pages per frame)",
                       "sprites": "captured hardware sprites per frame, tiles raw from CHR ROM",
                       "movement": ("simulated by the game's own object routines run on the 6502 (enemy_check.py); Mario, scroll, "
                                    "other objects and tiles replayed from the capture" if drive else
                                    "captured from one scripted run, not decoded movement rules")},
            "first_frame": first, "last_frame": last, "frames_rebuilt": len(records),
            "frames_in_animation": len(picked), "every_nth_frame": step,
            "terrain_variants_rendered": len(terrain.cache), "tile_memory_snapshots": len(terrain.snapshots),
            "object_tracks": len(found),
            "driven_by_routines": bool(drive), "largest_shift_from_capture_px": largest["shift"],
            "frames_compared_with_screen": compared, "pixels_compared": sprite_total + terrain_total,
            "sprite_pixels_compared": sprite_total, "sprite_pixels_equal": totals["sprite_equal"],
            "terrain_pixels_compared": terrain_total, "terrain_pixels_equal": totals["terrain_equal"],
            "gif_bytes": gif.stat().st_size, "apng_bytes": apng.stat().st_size,
        }
        (report / f"{stem}.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
        write_page(output, stem, summary, view)
        return summary
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def write_page(output: Path, stem: str, s: dict, view: str) -> None:
    (output / "index.html").write_text(
        "<!doctype html><meta charset=\"utf-8\"><title>World 1-1 playback (private)</title>"
        "<style>body{font:14px sans-serif;background:#789;color:#fff}img{image-rendering:pixelated}"
        ".wide{overflow-x:auto;background:#000}.wide img{display:block}</style>"
        f"<h1>SMB3 World 1-1: replay of one scripted run ({view})</h1>"
        "<p><b>Labels.</b> Terrain: decoded from the ROM, drawn with the background pattern pages the game had on each "
        "frame (animated question blocks) and tile memory on every change (blocks Mario hit change on the frame the game changes them; one frame lag measured). Sprites: captured from the game on every frame. "
        + ("<b>Enemy positions are simulated by the game's own routines (run from the ROM on a 6502 core); Mario, scroll and "
           f"tiles are replayed from the capture; largest shift from the captured position: "
           f"{s['largest_shift_from_capture_px']} px.</b>" if s["driven_by_routines"] else
           "<b>Movement is captured from one scripted run, not decoded movement rules.</b>")
        + " " + ("Mario and effects are drawn as captured." if s.get("all_sprites") else "Mario and effects are not in the panorama.") + "</p>"
        f"<p>{s['frames_rebuilt']} frames from {s['first_frame']} to {s['last_frame']}, every {s['every_nth_frame']} "
        f"shown. The camera view compared with {s['frames_compared_with_screen']} emulator screens: "
        f"{s['sprite_pixels_equal']}/{s['sprite_pixels_compared']} sprite pixels and "
        f"{s['terrain_pixels_equal']}/{s['terrain_pixels_compared']} terrain pixels equal.</p>"
        f"<div class=\"wide\"><img src=\"{stem}.gif\"></div>"
        "<h2>Paths of every object the game created (line: positions in normal state; ring: first position)</h2>"
        "<div class=\"wide\"><img src=\"enemy_tracks.png\"></div>", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="levels folder written by spritemine.level_build")
    p.add_argument("library", type=Path, help="sprite library folder (catalogue.json)")
    p.add_argument("capture", type=Path, help="w101_natural folder written by world11_objects.py")
    p.add_argument("output", type=Path, help="New private directory")
    p.add_argument("report", type=Path, help="New private directory")
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--view", choices=("camera", "panorama"), default="panorama")
    p.add_argument("--hide-mario", action="store_true", help="Camera view: leave out the player routine's sprites")
    p.add_argument("--all-sprites", action="store_true", help="Panorama: draw every captured sprite (Mario, effects), not just objects")
    p.add_argument("--persist", action="store_true", help="With --all-sprites: authored idle/persisting enemies (persist.py)")
    p.add_argument("--drive", type=Path, help="sim_positions.json from enemy_check.py: draw enemies where the game's routines put them")
    p.add_argument("--every", type=int, default=2, help="Keep every Nth frame in the animation (default 2)")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.library, a.capture, a.output, a.report, files, a.rgb_profile, a.every,
                      a.view, a.hide_mario, a.drive, a.all_sprites, a.persist)
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(f"world11_playback: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
