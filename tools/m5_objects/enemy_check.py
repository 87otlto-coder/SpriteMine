"""Check World 1-1 enemy movement by rerunning the game's own object code on captured states.

The movement of every SMB3 object is a routine in the ROM (``ObjNorm_GroundTroop``, ``ObjNorm_RedTroopa``,
``ObjNorm_ParaGoomba``, ``ObjNorm_Piranha``, ``ObjNorm_EndLevelCard``, and the shared ``Object_Move`` they
call). Rather than re-type that logic, this tool executes it from the ROM on ``spritemine.cpu6502``,
as ``level_build`` does for level loading, and measures it against the emulator:

1. One scripted run of World 1-1 (``world11_objects.py``'s run, with ``SM_RAMLOG``) records the CPU RAM at
   the end of every frame.
2. For every frame t and every enemy slot in normal state, the RAM of frame t is loaded into the 6502 core
   (tile memory from the nearest snapshot) and the body of the game's object loop (timers, then
   ``Object_DoStateAction``) is run for slots 7 to 0, as the game does.
3. The resulting object arrays are compared with the RAM recorded on frame t + 1.

Frames on which the enemy is no longer in normal state at t + 1 (stomped, hit by Mario's star, killed)
are events caused by Mario, not movement, and are counted apart. Everything written is game data and
stays private.
"""
from __future__ import annotations

import argparse
import csv
import json
import struct
import sys
import tarfile
import zipfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "m4_levels"))
sys.path.insert(0, str(HERE.parent / "m4_sprites"))
sys.path.insert(0, str(HERE))

import native_check  # noqa: E402
import sprite_run  # noqa: E402
import world11_objects as w11  # noqa: E402

from spritemine import cpu6502, inventory, object_check as oc  # noqa: E402

RAM = 0x800
TILE_MEM = native_check.TILE_MEM
# Object arrays compared after one step (label, eight bytes each).
FIELDS = ("Objects_X", "Objects_XHi", "Objects_Y", "Objects_YHi", "Objects_XVel", "Objects_YVel",
          "Objects_XVelFrac", "Objects_YVelFrac", "Objects_FlipBits", "Objects_State", "Objects_Frame",
          "Objects_Var1", "Objects_Var5", "Objects_Var7", "Objects_DetStat", "Objects_Timer", "Objects_Timer2",
          "Objects_Timer3")
POSITION = ("Objects_X", "Objects_XHi", "Objects_Y", "Objects_YHi")
# What each World 1-1 object runs while in normal state (from the group jump tables in the reference).
ROUTINES = {108: "ObjNorm_GroundTroop", 109: "ObjNorm_RedTroopa", 110: "ObjNorm_GroundTroop",
            114: "ObjNorm_GroundTroop", 115: "ObjNorm_ParaGoomba", 160: "ObjNorm_Piranha",
            164: "ObjNorm_Piranha", 166: "ObjNorm_Piranha", 65: "ObjNorm_EndLevelCard"}


def read_ram_log(path: Path) -> dict[int, bytes]:
    data = path.read_bytes()
    size = 4 + RAM
    if len(data) % size:
        raise ValueError("truncated RAM log")
    return {struct.unpack_from("<I", data, at)[0]: data[at + 4:at + size] for at in range(0, len(data), size)}


class Stepper:
    """The game's object loop for one frame, run on the 6502 core."""

    def __init__(self, prg: bytes, labels: dict, offsets: dict, snapshots: list):
        self.machine = cpu6502.Machine(prg)
        self.labels, self.offsets, self.snapshots, self.prg = labels, offsets, snapshots, prg
        self.halt_from_next = True
        self.state_action = labels["Object_DoStateAction"]
        self.sprram = offsets["SprRamOffsets"]

    def a(self, name: str) -> int:
        return self.labels[name]

    def load(self, frame: int, ram: bytes, next_ram: bytes) -> None:
        m = self.machine
        m.ram[:] = ram
        index = max(i for i, (f, _) in enumerate(self.snapshots) if f <= frame)
        m.sram[:] = self.snapshots[index][1]
        m.set_banks(ram[self.a("PAGE_A000")], ram[self.a("PAGE_C000")])
        for name in ("Counter_1", "Counter_7to0"):          # advanced by the game before its object loop
            m.ram[self.a(name)] = next_ram[self.a(name)]
        if self.halt_from_next:
            # The player code runs before the object loop within a frame and can halt the game (power-up
            # pickup, transformation): take that flag from the end of this frame, not the previous one.
            m.ram[self.a("Player_HaltGame")] = next_ram[self.a("Player_HaltGame")]

    def step(self) -> None:
        m = self.machine
        counter1, seven = m.ram[self.a("Counter_1")], m.ram[self.a("Counter_7to0")]
        for slot in range(7, -1, -1):
            # While halted the game skips the timers but still runs each object's routine.
            if not m.ram[self.a("Player_HaltGame")]:
                for name in ("Objects_Timer", "Objects_Timer2"):
                    if m.ram[self.a(name) + slot]:
                        m.ram[self.a(name) + slot] -= 1
                if slot < 5:
                    if m.ram[self.a("Objects_Timer4") + slot]:
                        m.ram[self.a("Objects_Timer4") + slot] -= 1
                    t3 = m.ram[self.a("Objects_Timer3") + slot]
                    if t3:
                        state = m.ram[self.a("Objects_State") + slot]
                        run = True
                        if t3 >= 0x60 and state != 2:
                            mask = 3 if state == 4 else 1
                            run = not (mask & counter1)
                        if run:
                            m.ram[self.a("Objects_Timer3") + slot] -= 1
            m.ram[self.a("SlotIndexBackup")] = slot
            m.ram[self.a("Object_SprRAM") + slot] = self.prg[self.sprram + slot + seven]
            m.x = slot
            m.call(self.state_action)


def rollout(stepper: Stepper, labels: dict, ram: dict, frames: list, positions: dict | None = None) -> dict:
    """Free-run each enemy from its first normal-state frame: the object's own fields are carried from the
    simulation, everything else (Mario, scroll, other objects, tiles) is replayed from the capture. No
    resynchronisation: an error stays in the simulation (the first divergence is reported).
    If ``positions`` is given it receives {frame: {slot: [x, y]}} of the simulated positions."""
    state_at, ident_at = labels["Level_ObjectID"], labels["Objects_State"]
    ident_at, state_at = labels["Level_ObjectID"], labels["Objects_State"]
    spawn_at = labels["Objects_SpawnIdx"]
    out: dict = {}
    for slot in range(8):
        live = None
        for frame, following in zip(frames, frames[1:]):
            before, after = ram[frame], ram[following]
            key = (before[ident_at + slot], before[spawn_at + slot])
            ok = (following == frame + 1 and before[state_at + slot] == 2 and before[ident_at + slot] in ROUTINES
                  and after[ident_at + slot] == before[ident_at + slot] and after[state_at + slot] == 2
                  and (live is None or live["key"] == key))
            if not ok:
                if live is not None:
                    out.setdefault(live["key"][0], []).append(finish(live))
                    live = None
                continue
            if live is None:
                live = {"key": key, "slot": slot, "start": frame, "carry": None, "frames": 0, "exact": 0,
                        "first_divergence": None, "max_error_px": 0}
            stepper.load(frame, before, after)
            m = stepper.machine
            if live["carry"]:
                for name, value in live["carry"].items():
                    m.ram[labels[name] + slot] = value
            try:
                stepper.step()
            except cpu6502.CpuError:           # the page registers in RAM were mid-change on this frame
                live["cpu_errors"] = live.get("cpu_errors", 0) + 1
                live["carry"] = {n: after[labels[n] + slot] for n in FIELDS}
                continue
            live["carry"] = {n: m.ram[labels[n] + slot] for n in FIELDS}
            xs = (m.ram[labels["Objects_XHi"] + slot] << 8 | m.ram[labels["Objects_X"] + slot]) \
                - (after[labels["Objects_XHi"] + slot] << 8 | after[labels["Objects_X"] + slot])
            ys = (m.ram[labels["Objects_YHi"] + slot] << 8 | m.ram[labels["Objects_Y"] + slot]) \
                - (after[labels["Objects_YHi"] + slot] << 8 | after[labels["Objects_Y"] + slot])
            error = max(abs(xs), abs(ys))
            live["frames"] += 1
            live["exact"] += error == 0
            live["max_error_px"] = max(live["max_error_px"], error)
            if error and live["first_divergence"] is None:
                live["first_divergence"] = frame - live["start"]
            if positions is not None:
                positions.setdefault(following, {})[slot] = [
                    m.ram[labels["Objects_XHi"] + slot] << 8 | m.ram[labels["Objects_X"] + slot],
                    m.ram[labels["Objects_YHi"] + slot] << 8 | m.ram[labels["Objects_Y"] + slot]]
        if live is not None:
            out.setdefault(live["key"][0], []).append(finish(live))
    return out


def finish(live: dict) -> dict:
    return {"slot": live["slot"], "start_frame": live["start"], "frames": live["frames"],
            "frames_exact": live["exact"], "first_divergence_after": live["first_divergence"],
            "max_error_px": live["max_error_px"],
            "frames_skipped_cpu_error": live.get("cpu_errors", 0)}


def replay_movie(worker: sprite_run.Worker, movie: Path, work: Path) -> Path:
    """Replay an unpacked MesenCE movie (Input.txt and SaveState.mss) and log RAM for the checks."""
    import os
    import subprocess
    labels = {**worker.assembly.constants, **worker.assembly.labels}
    work.mkdir(parents=True)
    (work / "replay.nes").write_bytes(worker.rom.image)
    folder = work / "movie_run"
    folder.mkdir()
    env = dict(os.environ, SM_DIR=str(folder), SM_MOVIE=str(movie), SM_EVERY=30,
               SM_OBJ_STATE=labels["Objects_State"], SM_OBJ_IDS=labels["Level_ObjectID"],
               SM_OBJ_X=labels["Objects_X"], SM_OBJ_XHI=labels["Objects_XHi"],
               SM_OBJ_Y=labels["Objects_Y"], SM_OBJ_YHI=labels["Objects_YHi"])
    env = {k: str(v) for k, v in env.items()}
    command = [str(worker.exe), "--testRunner", "--timeout=120", "--doNotSaveSettings",
               str(HERE / "movie_replay.lua"), str(work / "replay.nes")]
    result = subprocess.run(command, env=env, cwd=str(Path(worker.exe).parent), capture_output=True, timeout=200,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    done = folder / "done.txt"
    if result.returncode or not done.is_file():
        raise RuntimeError(f"movie replay failed (exit {result.returncode})")
    return folder


def run(rom_path: Path, levels: Path, work: Path, report: Path, files: dict, exe: Path, rgb_profile: Path,
        capture: Path | None, star: bool = True, movie: Path | None = None) -> dict:
    if report.exists():
        raise FileExistsError(f"Refusing to overwrite: {report}")
    worker = sprite_run.Worker(rom_path, work, files, exe, rgb_profile)
    labels = {**worker.assembly.constants, **worker.assembly.labels}
    offsets = worker.assembly.label_offsets
    capture_given = capture
    if capture is None and movie is not None:
        if work.exists():
            raise FileExistsError(f"Refusing to overwrite: {work}")
        capture = replay_movie(worker, movie, work)
    if capture is None:
        if work.exists():
            raise FileExistsError(f"Refusing to overwrite: {work}")
        work.mkdir(parents=True)
        (work / "replay.nes").write_bytes(worker.rom.image)
        level_json = next(p for p in sorted(levels.glob("world*/*.json"))
                          if json.loads(p.read_text("utf-8"))["name"] == w11.LEVEL)
        level = json.loads(level_json.read_text("utf-8"))
        capture = w11.capture_run(worker, level_json, level, work, ram_log=True,
                                  script=w11.SCRIPT if star else w11.SCRIPT_NO_STAR)
    rows = oc.parse_rows((capture / "objects.csv").read_text())
    ram = read_ram_log(capture / "ram.bin")
    # All of WRAM (0x6000 to 0x7FFF) at the level load and every 150 frames: tile memory, the tile attribute
    # table the game copies to $7E94, spawn flags.
    snapshots = [(-1, (capture / "sram.bin").read_bytes())]
    with (capture / "frames.csv").open(newline="") as handle:
        for record in csv.DictReader(handle):
            snapshots.append((int(record["frame"]), (capture / f"{record['capture']}_sram.bin").read_bytes()))
    stepper = Stepper(worker.rom.prg, labels, offsets, snapshots)
    names = {value: name[4:] for name, value in sorted(worker.assembly.constants.items(), reverse=True)
             if name.startswith("OBJ_") and 0 <= value <= 0xD6}
    ident_at, state_at = labels["Level_ObjectID"], labels["Objects_State"]
    stats: dict = {}
    examples: dict = {}
    frames = sorted(ram)
    for frame, following in zip(frames, frames[1:]):
        if following != frame + 1:
            continue
        before, after = ram[frame], ram[following]
        targets = [s for s in range(8) if before[state_at + s] == 2 and before[ident_at + s] in ROUTINES
                   and before[ident_at + s] == after[ident_at + s]]
        if not targets:
            continue
        stepper.load(frame, before, after)
        try:
            stepper.step()
        except cpu6502.CpuError as exc:
            for s in targets:
                stats.setdefault(before[ident_at + s], Counter())["cpu_error"] += 1
            examples.setdefault("cpu_error", str(exc))
            continue
        for s in targets:
            ident = before[ident_at + s]
            c = stats.setdefault(ident, Counter())
            c["frames"] += 1
            if after[state_at + s] != 2:
                c["state_changed_by_event"] += 1          # stomped, hit, killed: Mario, not movement
                continue
            diff = {}
            for name in FIELDS:
                at = labels[name] + s
                got, want = stepper.machine.ram[at], after[at]
                if got != want:
                    diff[name] = [got, want]
            c["moves_tested"] += 1
            if not any(n in diff for n in POSITION):
                c["position_exact"] += 1
            if not diff:
                c["all_fields_exact"] += 1
            else:
                for n in diff:
                    c["differs_" + n] += 1
                if len(examples.setdefault(ident, [])) < 6 and any(n in diff for n in POSITION):
                    examples[ident].append({"frame": frame, "slot": s, "diff": diff})
    simulated: dict = {}
    rollouts = rollout(stepper, labels, ram, frames, simulated)
    result = {}
    for ident, c in sorted(stats.items()):
        tested = c["moves_tested"]
        result[names.get(ident, str(ident))] = {
            "id": ident, "routine": ROUTINES[ident], "frames_in_normal_state": c["frames"],
            "state_changed_by_event": c["state_changed_by_event"], "moves_tested": tested,
            "position_exact": c["position_exact"], "all_fields_exact": c["all_fields_exact"],
            "cpu_errors": c["cpu_error"],
            "fields_that_differ": {k[8:]: v for k, v in sorted(c.items()) if k.startswith("differs_")},
            "rollouts": rollouts.get(ident, []),
            "examples_of_position_mismatch": examples.get(ident, [])}
    summary = {"schema": 1, "level": w11.LEVEL, "tool_git_commit": inventory.tool_commit(),
               "method": "the game's object loop body executed from the ROM on spritemine.cpu6502, one frame at a time, "
                         "from the RAM captured at the end of the previous frame; compared with the next frame's RAM",
               "input_script": "human movie " + str(movie) if movie else (
                   (w11.SCRIPT if star else w11.SCRIPT_NO_STAR) if capture_given is None else "reused capture"),
               "frames_with_ram": len(ram), "capture": str(capture), "per_object": result,
               "cpu_error_example": examples.get("cpu_error")}
    report.mkdir(parents=True)
    (report / "sim_positions.json").write_text(json.dumps(simulated, separators=(",", ":")), "utf-8")
    (report / "enemy_check.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="levels folder written by spritemine.level_build")
    p.add_argument("work", type=Path, help="New private directory for the capture (not used with --capture)")
    p.add_argument("report", type=Path, help="New private directory for enemy_check.json")
    p.add_argument("--mesen", type=Path, required=True)
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--movie", type=Path, help="Folder with an unpacked MesenCE movie (Input.txt, SaveState.mss) to replay")
    p.add_argument("--no-star", action="store_true", help="Make the run without star power (the default has it)")
    p.add_argument("--capture", type=Path, help="Reuse a w101_natural folder that holds ram.bin")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.work.resolve(), a.report, files, a.mesen.resolve(strict=True),
                      a.rgb_profile, a.capture, not a.no_star, a.movie)
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(f"enemy_check: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in summary["per_object"].items()}, indent=1)[:6000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
