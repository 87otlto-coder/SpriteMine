"""World 1-1 enemies placed at their decoded spawn points and moving only by their own routines.

No emulator pictures and no run replay. The level's object list is copied in by the game's
``LevelLoad_CopyObjectList``; the game's ``Level_SpawnObjsAndBounce`` spawns the objects as a camera scrolls along
the level at a constant half pixel a frame with Mario parked at the left edge of the screen; the game's object
routines move and draw them (``Object_DoStateAction``, on ``spritemine.cpu6502``). Nothing touches the enemies, so
none is stomped or killed. Each enemy's life (from its spawn until the game removes it) is recorded and then all of
them are played at once from their own start, each looping, over the decoded terrain. Sprite art comes from the CHR
ROM and the colours from the game's ``Setup_PalData``.

Labels: terrain decoded; spawn and movement decoded (the game's code, not copied rules); poses drawn by the game's own
draw routines. Not shown: anything Mario does, and objects the enemies create (fire from the plants).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ("m4_levels", "m4_sprites")] + [str(HERE)]

import native_check  # noqa: E402
import sprite_run  # noqa: E402
import world11_objects as w11  # noqa: E402
import world11_playback as pb  # noqa: E402
import enemy_check as ec  # noqa: E402
import asset_rebuild as ar  # noqa: E402
from PIL import Image  # noqa: E402

from spritemine import cpu6502, inventory, level_build as lb, sprite_capture as sp  # noqa: E402

SPEED = 2                 # frames per camera pixel (half a pixel a frame)
MAX_LIFE = 900           # frames of one enemy's life that are kept


def walk(game: ar.Rebuild, width: int, labels: dict) -> list[dict]:
    """Scroll the camera along the level; return one record per enemy instance with its sprites on every frame."""
    m, L = game.m, labels
    alive: dict = {}                      # slot -> instance
    done: list = []
    current = {"slots": {}}

    def before(slot: int):
        for i in range(256):
            m.write(L["Sprite_RAM"] + i, 0xF8 if i % 4 == 0 else 0)

    def after(slot: int):
        state, ident = m.read(L["Objects_State"] + slot), m.read(L["Level_ObjectID"] + slot)
        if state == 2 and ident in ec.ROUTINES:
            oam = bytes(m.read(L["Sprite_RAM"] + i) for i in range(256))
            banks = bytes(m.read(L["PatTable_BankSel"] + i) for i in range(8))
            current["slots"][slot] = (ident, oam, banks,
                                      m.read(L["Objects_XHi"] + slot) << 8 | m.read(L["Objects_X"] + slot),
                                      m.read(L["Objects_YHi"] + slot) << 8 | m.read(L["Objects_Y"] + slot))

    for tick in range(width * SPEED):
        cx = tick // SPEED
        row = SimpleNamespace(camera_x=cx, camera_y=239, mario_x=cx + 8, mario_y=384)
        current["slots"] = {}
        game.frame(row, hooks=(before, after))
        seen = current["slots"]
        for slot in list(alive):
            if slot not in seen or alive[slot]["id"] != seen[slot][0]:
                done.append(alive.pop(slot))
        for slot, (ident, oam, banks, x, y) in seen.items():
            inst = alive.get(slot)
            if inst is None:
                inst = alive[slot] = {"id": ident, "slot": slot, "first_tick": tick, "start": (x, y), "frames": []}
            if len(inst["frames"]) < MAX_LIFE:
                inst["frames"].append({"camera_x": cx, "oam": oam, "banks": banks, "x": x, "y": y})
    done.extend(alive.values())
    return done


def run(rom_path: Path, levels: Path, movie_capture: Path | None, output: Path, report: Path, files: dict,
        rgb_profile: Path, step: int) -> dict:
    for target in (output, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    scratch = Path(tempfile.mkdtemp(prefix="enemies-"))
    try:
        checker = native_check.Checker(rom_path, scratch, files, Path(sys.executable), rgb_profile)
        worker = sprite_run.Worker(rom_path, scratch, files, Path(sys.executable), rgb_profile)
        rgb = rgb_profile.read_bytes()
        level_json = next(p for p in sorted(levels.glob("world*/*.json"))
                          if json.loads(p.read_text("utf-8"))["name"] == w11.LEVEL)
        level = json.loads(level_json.read_text("utf-8"))
        seed = bytes.fromhex((movie_capture / "seed.txt").read_text().strip()) if movie_capture else b"\x00" * 8
        game = ar.Rebuild(worker.rom.prg, worker.assembly, level, level["object_lists"][0]["prg_offset"], 0, seed)
        labels = {**worker.assembly.constants, **worker.assembly.labels}
        width = len(level["tiles"][0]) * 16
        lives = [i for i in walk(game, width - 256, labels) if len(i["frames"]) > 1]
        # Which decoded entry each instance is: same id and spawn tile.
        entries = level["object_lists"][0]["objects"]
        for inst in lives:
            x, y = inst["start"]
            inst["entry"] = next((n for n, e in enumerate(entries)
                                  if e["id"] == inst["id"] and abs(e["x"] * 16 - x) <= 16 and abs(e["y"] * 16 - y) <= 32), None)
        grid = lb.run_loader(worker.rom.prg, worker.assembly, level["prg_offset"], level["tileset"],
                             max((level["world"] or 1) - 1, 0), seed)["grid"]
        shown = dict(level, grid=grid)
        pages0 = checker.renderer.pages(shown, level["tileset"])
        anim = [worker.rom.prg[worker.assembly.label_offsets["PT2_Anim"] + i] for i in range(4)]
        cache: dict = {}

        def terrain(bank1: int):
            if bank1 not in cache:
                cache[bank1] = checker.renderer.image(
                    shown, level["tileset"], (pages0[0], pages0[1], bank1 & 0x7E, (bank1 & 0x7E) + 1)).convert("RGBA")
            return cache[bank1]

        size = terrain(anim[0]).size
        cy = min(239, size[1] - pb.VIEW_H)
        palette = game.palette
        quant = Image.new("P", (1, 1))
        quant.putpalette(list(rgb[:192]) + [0] * 576)
        longest = max(len(i["frames"]) for i in lives)
        total = max(longest, 60)

        def render(g: int, ground: bool = True) -> Image.Image:
            image = terrain(anim[(g >> 3) & 3]).copy()
            for inst in lives:
                f = inst["frames"][g % len(inst["frames"])]
                rec = SimpleNamespace(oam=f["oam"], banks=f["banks"], palette=palette)
                won = pb.won_pixels(rec, worker.rom.chr, lambda r, i: True, False)
                pb.draw(image, rec, won, rgb, (f["camera_x"], cy))
            return image.convert("RGB").quantize(palette=quant, dither=Image.Dither.NONE)

        output.mkdir(parents=True)
        report.mkdir(parents=True)
        delay = round(step * 1000 / sp.FRAME_RATE)
        indexes = list(range(0, total, step))
        gif = output / "world11_enemies_panorama.gif"
        head = render(0)
        head.save(gif, format="GIF", save_all=True, append_images=(render(g) for g in indexes[1:]),
                  duration=sp.gif_delays([delay] * len(indexes)), loop=0, optimize=False)
        for g in (0, total // 3):
            render(g).convert("RGB").save(output / f"still_{g:04d}.png")
        names = {v: k[4:] for k, v in sorted(worker.assembly.constants.items(), reverse=True)
                 if k.startswith("OBJ_") and 0 <= v <= 0xD6}
        found = sorted({i["entry"] for i in lives if i["entry"] is not None})
        summary = {
            "schema": 1, "level": w11.LEVEL, "tool_git_commit": inventory.tool_commit(),
            "labels": {"terrain": "decoded", "spawn_and_movement": "the game's own spawn and object routines on the 6502, "
                       "no Mario interaction", "sprites": "drawn by the game's own routines; art from CHR ROM; "
                       "colours from Setup_PalData"},
            "camera_speed": "0.5 px per frame, Mario parked at the screen's left edge",
            "decoded_entries": len(entries), "entries_with_an_instance": len(found),
            "entries_without_an_instance": [f"{n} {entries[n]['name']}" for n in range(len(entries)) if n not in found],
            "instances": [{"entry": i["entry"], "object": names.get(i["id"], str(i["id"])), "slot": i["slot"],
                           "spawn_xy": list(i["start"]), "life_frames": len(i["frames"])} for i in lives],
            "loop_frames": total, "frames_in_gif": len(indexes), "gif_bytes": gif.stat().st_size}
        (report / "asset_enemies.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
        return summary
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("report", type=Path)
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--seed-from", type=Path, help="Capture folder with seed.txt (the run's random decorations)")
    p.add_argument("--every", type=int, default=2)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.seed_from, a.output, a.report, files, a.rgb_profile, a.every)
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, cpu6502.CpuError) as exc:
        print(f"asset_enemies: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
