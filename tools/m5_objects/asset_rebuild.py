"""Rebuild a World 1-1 run from the ROM's own data and code, without emulator pictures or sprite captures.

What comes from where (labels are printed on the output page):

* terrain: decoded by the level builder (the ROM's level loader on the 6502 core); background pattern pages from the
  ROM's ``Level_BG_Pages`` table and the question-block animation from the ROM's ``PT2_Anim`` rule
  (``PatTable_BankSel+1 = PT2_Anim[(Counter_1 & $18) >> 3]``). Blocks Mario hit or broke are NOT shown (static map).
* objects: the level's object list is copied in by the game's ``LevelLoad_CopyObjectList``; the game's own
  ``Level_SpawnObjsAndBounce`` spawns them as the screen scrolls; the game's own object routines move and draw them
  (``Object_DoStateAction``), writing sprite RAM, which is drawn from the CHR ROM with the palette the game's own
  ``Setup_PalData`` builds. All of it runs on ``spritemine.cpu6502``.
* the one input taken from a run: where the camera and Mario were on each frame (an ``objects.csv`` from a movie or
  scripted replay) plus the starting value of the 8-bit frame counter. Mario's code is NOT run, so nothing Mario does
  to an object (stomps, kicks, star kills, picking up items, block hits) happens here: enemies he killed walk on.

The result is compared with the emulator's object table frame by frame, so the divergence is measured.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
import shutil
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ("m4_levels", "m4_sprites")] + [str(HERE)]

import native_check  # noqa: E402
import sprite_run  # noqa: E402
import world11_objects as w11  # noqa: E402
import world11_playback as pb  # noqa: E402
import enemy_check as ec  # noqa: E402
from PIL import Image  # noqa: E402

from spritemine import cpu6502, inventory, level_build as lb, object_check as oc, sprite_capture as sp  # noqa: E402

BANK = cpu6502.BANK


class Rebuild:
    def __init__(self, prg: bytes, assembly, level: dict, object_offset: int, counter_start: int, seed: bytes):
        self.prg, self.labels, self.offsets = prg, {**assembly.constants, **assembly.labels}, assembly.label_offsets
        keep: list = []
        lb.run_loader(prg, assembly, level["prg_offset"], level["tileset"], max((level["world"] or 1) - 1, 0),
                      seed, keep)
        self.m = keep[0]
        self.stepper = ec.Stepper(prg, self.labels, self.offsets, [], machine=self.m)
        self.stepper.halt_from_next = False
        m, L = self.m, self.labels
        self.tileset = level["tileset"]
        self.vertical = bool(level.get("vertical"))
        address = 0xC000 + object_offset - 6 * BANK
        self.poke("Level_ObjPtr_AddrL", address & 0xFF, 0)
        self.poke("Level_ObjPtr_AddrL", address >> 8, 1)
        self.pages(26, 6)
        m.call(L["LevelLoad_CopyObjectList"])
        self.pages(prg[self.offsets["PAGE_A000_ByTileset"] + self.tileset], 0)   # the tileset's data bank
        m.call(L["Fill_Tile_AttrTable_ByTileset"])
        self.pages(27, 0)
        m.call(L["Setup_PalData"])
        self.palette = bytes(m.ram_or_sram(L["Pal_Data"], 32)) if hasattr(m, "ram_or_sram") else bytes(
            m.read(L["Pal_Data"] + i) for i in range(32))
        self.poke("Counter_1", counter_start)
        self.poke("Level_ChangeReset", 0)
        # prg008 (the level setup) turns slopes on for tilesets 3 (hills) and 14 (underground); this harness does not run
        # that code, and with the flag at 0 objects walk through and fall through slope tiles.
        self.poke("Level_SlopeEn", 1 if level["tileset"] in (3, 14) else 0)
        if self.vertical:          # the game spawns objects by the vertical scroll (Level_ObjectsSpawnByScrollV)
            self.poke("Level_7Vertical", 1)
        self.last_camera = None
        self.c000 = 0                      # in a level the game keeps bank 0 (PRG000, the object code) at $C000

    def poke(self, name: str, value: int, index: int = 0):
        self.m.write(self.labels[name] + index, value)

    def peek(self, name: str, index: int = 0) -> int:
        return self.m.read(self.labels[name] + index)

    def pages(self, a000: int, c000: int):
        self.m.set_banks(a000, c000)
        self.poke("PAGE_A000", a000)
        self.poke("PAGE_C000", c000)

    def frame(self, row, hooks=(None, None)) -> None:
        """One frame of the game's object code with the camera and Mario where the run had them."""
        m = self.m
        cx, cy = row.camera_x, row.camera_y
        self.poke("Horz_Scroll", cx & 0xFF)
        self.poke("Horz_Scroll_Hi", cx >> 8)
        self.poke("Vert_Scroll", cy & 0xFF)
        self.poke("Vert_Scroll_Hi", cy >> 8)
        self.poke("Level_VertScroll", cy & 0xFF)
        if self.vertical:
            self.poke("Level_VertScrollH", cy >> 8)     # the copy the object code measures screen Y from
        # prg008 sets the common sprite pattern bank every frame: 4, or 60 when Level_TilesetIdx is 10 (Giant World). The
        # index is Level_Tileset - 1 (prg008 "Level_TilesetIdx_ByTileset"), so Giant World is tileset 11 here; tileset 10 is
        # the airship, whose real bank is 4 (MesenCE: PatTable_BankSel+3 = 4 in W8BSL). Mario's code is not run here, and
        # the plants' pipe-cover tile lives in that bank, so set it as the game would.
        self.m.write(self.labels["PatTable_BankSel"] + 3, 60 if self.tileset == 11 else 4)
        flip = getattr(row, "mario_flip", None)
        if flip is not None:
            self.poke("Player_FlipBits", flip)
        for name, value in (("Player_X", row.mario_x & 0xFF), ("Player_XHi", row.mario_x >> 8),
                            ("Player_Y", row.mario_y & 0xFF), ("Player_YHi", row.mario_y >> 8)):
            self.poke(name, value)
        along = cy if self.vertical else cx          # the scroll the game looks ahead of
        if self.last_camera is not None:
            if not self.vertical:
                self.poke("Scroll_LastDir", 1 if along < self.last_camera else 0)
            elif along != self.last_camera:          # vertically the game has 1 = scrolled down (prg008)
                self.poke("Scroll_LastDir", 1 if along > self.last_camera else 0)
        self.last_camera = along
        self.poke("Counter_1", (self.peek("Counter_1") + 1) & 0xFF)
        # prg008 counts Level_NoStopCnt once a frame while the game runs; the propellers, fire jets, and about fifty other
        # animations read it. The harness never ran that code, so every one of them stayed on one picture.
        self.poke("Level_NoStopCnt", (self.peek("Level_NoStopCnt") + 1) & 0xFF)
        seven = self.peek("Counter_7to0") - 1
        self.poke("Counter_7to0", 7 if seven < 0 else seven)
        for i in range(256):                      # sprite RAM: everything off screen
            m.write(self.labels["Sprite_RAM"] + i, 0xF8 if i % 4 == 0 else 0)
        self.pages(5, self.c000)
        m.x = 7
        m.call(self.labels["Level_SpawnObjsAndBounce"])
        self.pages(5, self.c000)
        self.stepper.step(*hooks)

    def objects(self) -> list[tuple]:
        L = self.labels
        return [(self.m.read(L["Objects_State"] + s), self.m.read(L["Level_ObjectID"] + s),
                 self.m.read(L["Objects_XHi"] + s) << 8 | self.m.read(L["Objects_X"] + s),
                 self.m.read(L["Objects_YHi"] + s) << 8 | self.m.read(L["Objects_Y"] + s)) for s in range(8)]

    def oam(self) -> bytes:
        return bytes(self.m.read(self.labels["Sprite_RAM"] + i) for i in range(256))

    def banks(self) -> bytes:
        return bytes(self.m.read(self.labels["PatTable_BankSel"] + i) for i in range(8))

    def counter(self) -> int:
        return self.peek("Counter_1")


def compare(sim: list[tuple], captured: tuple) -> Counter:
    """One frame, matched by (object id, x, y) and not by slot (a killed enemy still holds a slot in the rebuild, so
    later objects land in other slots). Only objects that the emulator had in normal state with a World 1-1 routine."""
    out: Counter = Counter()
    left = Counter((i, x, y) for st, i, x, y in sim if st == 2 and i in ec.ROUTINES)
    for st, ident, x, y in captured:
        if st != 2 or ident not in ec.ROUTINES:
            continue
        if left[(ident, x, y)]:
            left[(ident, x, y)] -= 1
            out["exact"] += 1
        else:
            out["missing_in_rebuild"] += 1
    out["extra_in_rebuild"] += sum(left.values())
    return out


def run(rom_path: Path, levels: Path, library: Path, movie_capture: Path, output: Path, report: Path, files: dict,
        rgb_profile: Path, step: int) -> dict:
    for target in (output, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    scratch = Path(tempfile.mkdtemp(prefix="rebuild-"))
    try:
        checker = native_check.Checker(rom_path, scratch, files, Path(sys.executable), rgb_profile)
        worker = sprite_run.Worker(rom_path, scratch, files, Path(sys.executable), rgb_profile)
        rgb = rgb_profile.read_bytes()
        level_json = next(p for p in sorted(levels.glob("world*/*.json"))
                          if json.loads(p.read_text("utf-8"))["name"] == w11.LEVEL)
        level = json.loads(level_json.read_text("utf-8"))
        rows = oc.parse_rows((movie_capture / "objects.csv").read_text())
        first, last = pb.play_range(rows)
        playing = [r for r in rows if first <= r.frame <= last]
        # The game spawns the first screen's objects once the level has faded in; take that frame from the run.
        start = next(i for i, r in enumerate(playing) if r.mario_x < 0x1000 and any(sl[0] for sl in r.slots))
        playing = playing[start:]
        first = playing[0].frame
        ram_log = ec.read_ram_log(movie_capture / "ram.bin")
        counter = ram_log[first - 1][worker.assembly.labels["Counter_1"]]     # the 8-bit frame counter just before
        seed = bytes.fromhex((movie_capture / "seed.txt").read_text().strip())   # RandomN when the run loaded the level
        game = Rebuild(worker.rom.prg, worker.assembly, level, level["object_lists"][0]["prg_offset"], counter, seed)
        grid = lb.run_loader(worker.rom.prg, worker.assembly, level["prg_offset"], level["tileset"],
                             max((level["world"] or 1) - 1, 0), seed)["grid"]
        shown = dict(level, grid=grid)
        pages0 = checker.renderer.pages(shown, level["tileset"])
        anim = [worker.rom.prg[worker.assembly.label_offsets["PT2_Anim"] + i] for i in range(4)]
        cache: dict = {}

        def terrain(bank1: int) -> Image.Image:
            if bank1 not in cache:
                pages = (pages0[0], pages0[1], bank1 & 0x7E, (bank1 & 0x7E) + 1)
                cache[bank1] = checker.renderer.image(shown, level["tileset"], pages).convert("RGBA")
            return cache[bank1]

        quant = Image.new("P", (1, 1))
        quant.putpalette(list(rgb[:192]) + [0] * 576)
        stats: Counter = Counter()
        diverged: dict = {}
        frames_data = []
        sims = []
        for row in playing:
            game.frame(row)
            sim = game.objects()
            result = compare(sim, tuple(row.slots))
            stats.update(result)
            for st, ident, x, y in row.slots:
                if st == 2 and ident in ec.ROUTINES and not any(g[1] == ident and (g[2], g[3]) == (x, y) and g[0] == 2
                                                                 for g in sim):
                    diverged.setdefault(ident, row.frame)
            sims.append((row.frame, game.oam(), game.banks(), (row.camera_x, row.camera_y), game.counter(), sim))
            frames_data.append({"frame": row.frame, "sim": sim, "captured": [list(s) for s in row.slots]})
        picked = sims[::step]
        output.mkdir(parents=True)
        report.mkdir(parents=True)

        class Record:                       # what pb.draw / pb.won_pixels read
            def __init__(self, oam, banks, palette):
                self.oam, self.banks, self.palette = oam, banks, palette

        def frame_image(n: int) -> Image.Image:
            frame, oam, banks, (cx, cy), counter_value, sim = picked[n]
            image = terrain(anim[(counter_value & 0x18) >> 3]).copy()
            record = Record(oam, banks, game.palette)
            won = pb.won_pixels(record, worker.rom.chr, lambda r, i: True, False)
            pb.draw(image, record, won, rgb, (cx, cy))
            return image.convert("RGB").quantize(palette=quant, dither=Image.Dither.NONE)

        # Stills at the most crowded moments (frames with the most live enemies, at least 300 frames apart).
        crowded = sorted(range(len(picked)), key=lambda n: -sum(1 for o in picked[n][5] if o[0] == 2 and o[1] in ec.ROUTINES))
        chosen: list = []
        for n in crowded:
            if all(abs(picked[n][0] - picked[m][0]) >= 300 for m in chosen):
                chosen.append(n)
            if len(chosen) == 4:
                break
        for n in sorted(chosen):
            frame_image(n).convert("RGB").save(output / f"still_frame_{picked[n][0]}.png")
        delay = round(step * 1000 / sp.FRAME_RATE)
        gif = output / "world11_rebuilt_panorama.gif"
        head = frame_image(0)
        frames = (frame_image(n) for n in range(1, len(picked)))
        head.save(gif, format="GIF", save_all=True, append_images=frames, duration=sp.gif_delays([delay] * len(picked)),
                  loop=0, optimize=False)
        tested = stats["exact"] + stats["missing_in_rebuild"]
        summary = {"schema": 1, "level": w11.LEVEL, "tool_git_commit": inventory.tool_commit(),
                   "labels": {"terrain": "decoded; static map (blocks Mario hit are not shown); background pages from "
                                         "Level_BG_Pages, question-block animation from PT2_Anim",
                              "objects": "spawned, moved and drawn by the game's own routines on the 6502 core; "
                                         "sprite art from CHR ROM, palette from Setup_PalData",
                              "run_inputs_used": "camera and Mario position per frame, and the starting Counter_1, from the "
                                                 "replay; Mario's code is not run"},
                   "frames": len(playing), "first_frame": first, "last_frame": last,
                   "object_frames_compared_with_emulator": tested,
                   "exact_position_and_id": stats["exact"], "missing_in_rebuild": stats["missing_in_rebuild"],
                   "extra_in_rebuild": stats["extra_in_rebuild"],
                   "first_frame_an_object_of_each_type_is_missing": {ec_name(worker, k): v for k, v in sorted(diverged.items(), key=lambda i: i[1])},
                   "gif_bytes": gif.stat().st_size}
        (report / "asset_rebuild.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
        (report / "frames.json").write_text(json.dumps(frames_data, separators=(",", ":")), "utf-8")
        return summary
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def ec_name(worker, ident: int) -> str:
    for name, value in worker.assembly.constants.items():
        if name.startswith("OBJ_") and value == ident:
            return name[4:]
    return str(ident)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path)
    p.add_argument("library", type=Path)
    p.add_argument("movie_capture", type=Path, help="w101_movie folder written by enemy_check.py --movie")
    p.add_argument("output", type=Path)
    p.add_argument("report", type=Path)
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--every", type=int, default=2)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.library, a.movie_capture, a.output, a.report, files, a.rgb_profile, a.every)
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, cpu6502.CpuError) as exc:
        print(f"asset_rebuild: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
