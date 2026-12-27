"""Capture SMB3 sprites in MesenCE and build a private sprite library from them.

Two kinds of run, each a fresh headless emulator:

* every built level map, loaded with its own object list while the camera is dragged
  across it, so that its enemies and items appear;
* scripted play in a land level and a water level with each of Mario's suits.

Each sprite is rebuilt from CHR ROM tiles and checked against the captured screen.
Everything written is game data and stays private.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import sys
import tarfile
import zipfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "m4_levels"))

import native_check  # noqa: E402
from spritemine import inventory, inventory_decode as dec, refasm, sprite_capture as sprites, sprite_leftovers  # noqa: E402
from spritemine.rom import load_rom  # noqa: E402

BANK = 8192
RECORD_EVERY, SCREEN_EVERY, DRAG_SPEED = 1, 24, 2     # every frame, so animation timing is exact
SUIT_SETTLE = 60        # frames from the first record until the suit change has finished
SUITS = ("small", "big", "fire", "raccoon", "frog", "tanooki", "hammer")
LAND_LEVEL, WATER_LEVEL = "W101L", "W301L"
SLOPE_LEVEL = "W102L"
# Mario scenes. Each starts with Mario put at a position (SM_START, position only) next to what it
# needs, then plays with ordinary keys. The vine object grows by itself; Mario waits for it, jumps and
# holds Up. The slope scene drops Mario onto a slope tile and holds Down.
VINE_ID, VINE_START = 31, "192,290"
VINE_SCRIPT = "260:;14:a+up;80:up;60:right+up;60:up"
SLOPE_START = "1376,224"          # one tile above the first slope tile of W102L (row 17, column 86)
SLIDE_SCRIPT = "30:;100:down;100:down+right;60:down"
STATUE_SCRIPT = "40:;60:right;40:down+b;120:down+b;30:"
# Staged runs put chosen objects on World 1-1's first screen through an object list written into
# spare RAM, so the game's own spawn code and draw routines run for them. They show what an
# object draws, not where the game places it.
STAGE_LIST_ADDRESS = 0x7800    # above World 1-1's tile memory, which ends below 0x7300
# One object per run: each one asks the game for its own sprite tile bank, and two in one run would
# overwrite each other's.
STAGE_BATCHES = ((0x81,), (0x53,), (0xD5,), (0xB6,), (0x2E,), (0x08,))
STAGE_SCRIPT = "600:"
# Kuribo's shoe. A Goomba in a shoe is staged on top of the brick arch at the left of World 5-3's inner map
# (columns 6 to 9, row 22; ground at row 25), three tiles up, and Mario starts under it. The "shoe" key bumps the block to
# throw the Goomba out and then drops Mario into the empty shoe. A Lakitu further right is what
# takes the shoe away again.
SHOE_LEVEL = "W503_InsideL"
SHOE_STAGE, SHOE_START = "43,7,20;131,22,18", "112,368"
SHOE_SCRIPT = ("600:shoe;40:;60:right;60:left;30:;20:a;40:;40:right+a;40:;40:down;20:;30:b;30:;"
               "30:left+a;40:;" + "24:right+a;6:right;" * 40 + "200:right")
# (run name, object id, column, row, script, Mario start position or None). All on World 1-1.
LEFTOVER_STAGES = (
    ("pswitchdoor", 0x08, 12, 24, "300:pswitch", None),
    ("invisiblelift", 0x2E, 9, 23, "300:", "144,320"),
    ("object_AB", 0xAB, 12, 20, "600:", None),
    ("cheep_event", 0xB4, 12, 20, "900:", None),
    ("spikecheep_event", 0xB5, 12, 20, "900:", None),
    ("lakituflee_event", 0xB6, 12, 20, "300:", None),
    ("clouds_event", 0xB8, 12, 20, "1800:", None),
    ("treasurebox_event", 0xBA, 12, 20, "600:", None),
    ("cancel_event", 0xBB, 12, 20, "300:", None),
)
# Enemies that can be stomped, kicked or killed. Each is staged four times in World 1-1 and Mario plays
# against them with reactive keys (see capture_level.lua): "auto" runs right and jumps when an object
# is ahead, "firing" taps B, "star" keeps the star timer full. The game's own code then moves each
# object into stomped, shelled, kicked or killed states; none is set by the harness.
PLAY_OBJECTS = (114, 115, 116, 108, 109, 110, 111, 128, 112, 113, 63, 124, 122, 123, 126, 85, 134, 130,
                135, 129, 64, 173, 51)
PLAY_COLUMNS = (12, 17, 22, 28)
# (name, Mario suit index in SUITS, script)
PLAY_MODES = (("stomp", 0, "40:;700:auto"), ("fire", 2, "40:;500:auto+firing"),
              ("tail", 3, "40:;500:auto+firing"), ("star", 1, "40:;400:right+star"))
# Several score popups can be on screen at once and share one routine, so their sprites cannot be told
# apart into one popup per pose; they are not shown as poses.
NOT_SHOWN_ROUTINES = ("Score_",)
# Mario's worn shoe, and the shoe that flies off, are tiles of the bank the game keeps in the fifth
# PatTable_BankSel slot for them. An object on screen can load its own bank there (a Hammer Bro does),
# and Mario's shoe is then drawn from that object's tiles.
SHOE_BANK, SHOE_BANK_SLOT, SHOE_ID = 0x0B, 4, 0x2B
# A pose seen this few times and never compared with the screen is more likely a transition frame
# (an object half drawn between two poses) than a pose, so it is counted and not shown.
SINGLE_SIGHTING = 2
STATE_NAMES = {0: "empty", 1: "init", 2: "normal", 3: "shelled", 4: "held", 5: "kicked", 6: "killed",
               7: "squashed", 8: "poof death"}
# Stand, walk, turn, run and skid, jump, duck, attack, then a long run and repeated jumps to fly.
LAND_SCRIPT = ("40:;50:right;40:left;30:;70:right+b;20:left;30:;20:a;40:;30:right+a;40:;40:down;30:;"
               "10:b;20:;10:b;20:;30:down+b;60:;150:right+b;"
               + "8:right+b+a;4:right+b;" * 20 + "60:right;40:;20:left+b;30:")
# Sink, swim strokes both ways, duck.
WATER_SCRIPT = ("60:;" + "8:a;16:;" * 6 + "8:right+a;16:right;" * 6 + "8:left+a;16:left;" * 4
                + "60:down;30:;10:b;30:")


def jobs_for(levels: Path, only: list[str]) -> list[dict]:
    """One run per object list of each map, then the scripted Mario runs."""
    found, scripted, slopes, shoes = [], {}, {}, {}
    for path in sorted(levels.glob("world*/*.json")):
        level = json.loads(path.read_text("utf-8"))
        if level["name"] in (LAND_LEVEL, WATER_LEVEL):
            scripted.setdefault(level["name"], path)
        if level["name"] == SLOPE_LEVEL:
            slopes.setdefault(level["name"], path)
        if level["name"] == SHOE_LEVEL:
            shoes.setdefault(level["name"], path)
        if only and level["name"] not in only:
            continue
        for n, objects in enumerate(level["object_lists"]):
            found.append({"id": f"{path.stem}_o{n}", "level": path, "objects": objects["prg_offset"]})
    if (not only or "stage" in only) and LAND_LEVEL in scripted:
        for n, batch in enumerate(STAGE_BATCHES):
            found.append({"id": f"stage_{n}", "level": scripted[LAND_LEVEL], "objects": None,
                          "stage": ";".join(f"{ident},{4 + 2 * k},20" for k, ident in enumerate(batch))})
    if (not only or "play" in only) and LAND_LEVEL in scripted:
        for ident in PLAY_OBJECTS:
            for mode, suit, script in PLAY_MODES:
                found.append({"id": f"play_{ident:02X}_{mode}", "level": scripted[LAND_LEVEL], "objects": None,
                              "stage": ";".join(f"{ident},{c},20" for c in PLAY_COLUMNS),
                              "suit": suit, "script": script})
    if (not only or "mario" in only):
        for suit, name in enumerate(SUITS):
            if LAND_LEVEL in scripted:
                found.append({"id": f"mario_vine_{name}", "level": scripted[LAND_LEVEL], "objects": None,
                              "stage": f"{VINE_ID},12,20", "start": VINE_START, "suit": suit,
                              "script": VINE_SCRIPT})
            if SLOPE_LEVEL in slopes:
                found.append({"id": f"mario_slide_{name}", "level": slopes[SLOPE_LEVEL], "objects": None,
                              "start": SLOPE_START, "suit": suit, "script": SLIDE_SCRIPT})
        if LAND_LEVEL in scripted:
            found.append({"id": "mario_hit_small", "level": scripted[LAND_LEVEL], "objects": None,
                          "stage": "114,8,20", "suit": 0, "script": "40:;300:right"})
            found.append({"id": "mario_statue_tanooki", "level": scripted[LAND_LEVEL], "objects": None,
                          "stage": "", "suit": 5, "script": STATUE_SCRIPT})
    if (not only or "shoe" in only) and SHOE_LEVEL in shoes:
        found += [{"id": f"mario_shoe_{name}", "level": shoes[SHOE_LEVEL], "objects": None, "stage": SHOE_STAGE,
                   "start": SHOE_START, "suit": suit, "script": SHOE_SCRIPT} for suit, name in enumerate(SUITS)]
    if (not only or "leftover" in only) and LAND_LEVEL in scripted:
        for name, ident, column, row, script, start in LEFTOVER_STAGES:
            job = {"id": f"leftover_{name}", "level": scripted[LAND_LEVEL], "objects": None,
                   "stage": f"{ident},{column},{row}", "script": script, "suit": 1}
            if start:
                job["start"] = start
            found.append(job)
    if not only or "player" in only:
        for name, script, scene in ((LAND_LEVEL, LAND_SCRIPT, "land"), (WATER_LEVEL, WATER_SCRIPT, "water")):
            if name in scripted:
                found += [{"id": f"player_{scene}_{suit}", "level": scripted[name], "objects": None,
                           "suit": n, "script": script} for n, suit in enumerate(SUITS)]
    return found


class Worker:
    def __init__(self, rom_path: Path, work: Path, files: dict, exe: Path, rgb_profile: Path):
        self.rom = load_rom(rom_path)
        if self.rom.metadata.rom_sha256 != inventory.ROM_SHA256:
            raise ValueError("Unverified ROM: expected SMB3 US PRG1 / Revision A")
        self.assembly = refasm.assemble(files)
        if refasm.compare(self.assembly, self.rom.prg)["mismatched_bytes"]:
            raise ValueError("Reference does not match this ROM")
        dec.load_profile(rgb_profile)                     # size check
        self.rgb = rgb_profile.read_bytes()
        self.routines = sprites.Routines(self.assembly.label_offsets)
        self.needed = sprites.bank_requirements(self.rom.prg, self.assembly.label_offsets)
        self.work, self.exe = work, exe

    def settings(self, job: dict) -> dict:
        labels = {**self.assembly.constants, **self.assembly.labels}
        level = json.loads(job["level"].read_text("utf-8"))
        loop_end = self.assembly.label_offsets["PRG000_C9D2"]
        if self.rom.prg[loop_end:loop_end + 2] != b"\xca\x10":     # DEX, BPL: the object loop's end
            raise ValueError("Object loop not where the reference says it is")
        objects = (native_check.empty_object_list(self.rom.prg) if job["objects"] is None
                   else 0xC000 + job["objects"] - 6 * BANK)
        if job.get("stage"):
            if 0x6000 + len(level["tiles"][0]) // 16 * 432 > STAGE_LIST_ADDRESS:
                raise ValueError("The staged object list would overwrite tile memory")
            objects = STAGE_LIST_ADDRESS
        path = native_check.sweep(len(level["tiles"][0]) * 16, len(level["tiles"]) * 16, level["vertical"])
        settings = {"SM_LAYOUT": 0xA000 + level["prg_offset"] % BANK, "SM_OBJECTS": objects,
                    "SM_TILESET": level["tileset"], "SM_WORLD": max((level["world"] or 1) - 1, 0),
                    "SM_HOOK": labels["PRG030_893F"], "SM_LOADER": labels["LevelLoad_ByTileset"],
                    "SM_RANDOM": labels["RandomN"], "SM_PSWITCH": labels["Level_PSwitchCnt"],
                    "SM_RASTER": labels["Raster_Effect"], "SM_SPEED": DRAG_SPEED,
                    "SM_EVERY": 150, "SM_PATH": ";".join(f"{x},{y}" for x, y in path),
                    "SM_SPRITES": 1, "SM_SPRITE_EVERY": RECORD_EVERY, "SM_SCREEN_EVERY": SCREEN_EVERY,
                    "SM_OBJECT_LOOP": labels["PRG000_C975"], "SM_OBJECT_LOOP_END": labels["PRG000_C9D2"] + 3,
                    "SM_SLOT": labels["SlotIndexBackup"], "SM_OBJECT_IDS": labels["Level_ObjectID"],
                    "SM_BANKS": labels["PatTable_BankSel"],
                    "SM_HVIS": labels["Objects_SprHVis"], "SM_VVIS": labels["Objects_SprVVis"],
                    "SM_AUTOSCROLL": labels["Level_AScrlConfig"],
                    "SM_OBJECT_STATE": labels["Objects_State"], "SM_OBJECT_FRAME": labels["Objects_Frame"],
                    "SM_PLAYER_FRAME": labels["Player_Frame"], "SM_PLAYER_SUIT": labels["Player_Suit"],
                    "SM_PLAYER_FLIP": labels["Player_FlipBits"], "SM_PLAYER_XVEL": labels["Player_XVel"],
                    "SM_PLAYER_INAIR": labels["Player_InAir"],
                    "SM_CANNON": labels["CannonFire_ID"], "SM_EVENT": labels["Level_Event"],
                    "SM_KURIBO": labels["Player_Kuribo"], "SM_VAR4": labels["Objects_Var4"]}
        if job.get("stage"):
            settings.update(SM_STAGE=job["stage"], SM_INPUT=job.get("script", STAGE_SCRIPT), SM_SUIT=job.get("suit", 0),
                            SM_QUEUE_SUIT=labels["Player_QueueSuit"], SM_SPRITE_EVERY=1)
        elif job["objects"] is None or job.get("script"):
            settings.update(SM_INPUT=job["script"], SM_SUIT=job["suit"], SM_QUEUE_SUIT=labels["Player_QueueSuit"],
                            SM_SCREEN_EVERY=24, SM_SPRITE_EVERY=1)
        if job.get("movie"):
            settings["SM_MOVIE"] = job["movie"]
        if job.get("tile_log"):
            settings["SM_TILELOG"] = 1
        if job.get("ram_log"):
            settings["SM_RAMLOG"] = 1
        if job.get("hop_empty") is not None:
            settings["SM_HOP_EMPTY"] = job["hop_empty"]
        if job.get("object_log"):
            settings.update(SM_OBJLOG=1, SM_OBJ_X=labels["Objects_X"], SM_OBJ_XHI=labels["Objects_XHi"],
                            SM_OBJ_Y=labels["Objects_Y"], SM_OBJ_YHI=labels["Objects_YHi"])
        if job.get("start"):
            settings["SM_START"] = job["start"]
        return settings

    def run(self, job: dict) -> dict:
        folder = self.work / job["id"]
        entry = {"run": job["id"], "records": 0, "frames_checked": 0, "pixels_compared": 0, "pixels_equal": 0}
        found: dict = {}
        timeline: list = []
        places: dict = {}                   # (drawn thing, frame) -> screen lines of its top and bottom
        alive: set = set()
        cannons: set = set()
        events: set = set()
        in_shoe: set = set()
        try:
            native_check.capture(self.exe, self.work / "replay.nes", folder, self.settings(job))
            mario_frames = {}
            for line in (folder / "player.csv").read_text().splitlines()[1:]:
                frame, player_frame, _, kuribo = line.split(",")[:4]    # later columns (flip, xvel, inair) are read by sequences.py
                mario_frames[int(frame)] = int(player_frame)
                if kuribo != "0":
                    in_shoe.add(int(frame))
            ran, cannons, events = slot_history((folder / "slots.csv").read_text())
            alive.update(ran)
            log = folder / "sprites.bin"
            data = log.read_bytes()
            first = None
            for record in sprites.parse(data):
                entry["records"] += 1
                first = first or record.frame
                counts = sprites.check(record, self.rom.chr, self.rgb)
                if record.screen is not None:
                    entry["frames_checked"] += 1
                    entry["pixels_compared"] += sum(c for c, _ in counts.values())
                    entry["pixels_equal"] += sum(e for _, e in counts.values())
                # Mario is still changing into the chosen suit at the start of a scripted run.
                if "suit" in job and record.frame < first + SUIT_SETTLE:
                    continue
                present: dict = {}
                for owner, pose, where in sprites.poses(record, self.rom.chr, self.routines, self.needed):
                    if owner[0] == "routine" and owner[1] == "Player_Draw" and "suit" in job:
                        owner = ("player", SUITS[job["suit"]])
                    if wrong_shoe_bank(owner, record.frame in in_shoe, record.banks):
                        owner = ("wrong_bank", SHOE_ID)
                    key = (owner, sprites.shape(pose, self.rom.chr))
                    slot = record.owners[where[0]][0]
                    state = record.states[slot] if slot < 8 else None
                    drawn = (owner, slot if slot < 8 else sum(1 for k in present if k[0] == owner))
                    present[drawn] = (key[1], state)
                    lines = [record.oam[4 * i] + 1 for i in where]
                    places[(drawn, record.frame)] = (min(lines), max(lines) + 16)
                    if key not in found:
                        found[key] = {"sprites": pose, "seen": 0, "run": job["id"], "frame": record.frame,
                                      "checked": 0, "wrong": 0, "colours": {}, "states": {},
                                      "frames": {}, "shoe": 0, "shape": key[1]}
                    found[key]["seen"] += 1
                    if state is not None:
                        found[key]["states"][state] = found[key]["states"].get(state, 0) + 1
                    if owner[0] == "player":
                        pf = mario_frames.get(record.frame)
                        found[key]["frames"][pf] = found[key]["frames"].get(pf, 0) + 1
                        found[key]["shoe"] += record.frame in in_shoe
                    version = tuple(sorted((s[0], s[1], s[5]) for s in pose))
                    found[key]["colours"].setdefault(version, [0, pose])[0] += 1
                    compared = sum(counts[i][0] for i in where if i in counts)
                    wrong = compared - sum(counts[i][1] for i in where if i in counts)
                    found[key]["checked"] = max(found[key]["checked"], compared)
                    found[key]["wrong"] += wrong
                timeline.append((record.frame, present))
            entry["log_sha256"] = hashlib.sha256(data).hexdigest()
            log.unlink()            # large, and reproducible from the same inputs
        except (OSError, RuntimeError, ValueError, KeyError, IndexError) as exc:
            entry["error"] = str(exc)
        spans = [dict(s, run=job["id"], at=places.get((s["key"], s["start"]))) for s in sprites.segments(timeline)]
        entry.update(frames_in_shoe=len(in_shoe), cannon_fires=sorted(cannons), level_events=sorted(events))
        return {"entry": entry, "found": found, "segments": spans, "alive": sorted(alive)}


_worker: Worker | None = None


def _start(*args):
    global _worker
    _worker = Worker(*args)


def _run(job: dict) -> dict:
    return _worker.run(job)


def wrong_shoe_bank(owner: tuple, in_shoe: bool, banks) -> bool:
    """Whether this is Mario in the shoe, or the lost shoe, drawn while another object's bank was loaded."""
    worn = (owner[0] == "player" and in_shoe) or owner == ("routine", "SObj_KuriboShoe")
    return worn and banks[SHOE_BANK_SLOT] != SHOE_BANK


def slot_history(text: str) -> tuple[set, set, set]:
    """From slots.csv: object ids that ran in a slot, cannon-fire ids and level events that were set."""
    ran, cannons, events = set(), set(), set()
    for line in text.splitlines()[1:]:
        _, states, ids, _, fires, event = line.split(",")
        ran.update(int(i, 16) for s, i in zip(states.split(), ids.split()) if s != "00")
        cannons.update(int(f, 16) for f in fires.split() if f != "00")
        if event != "00":
            events.add(int(event, 16))
    return ran, cannons, events


def merge(library: dict, found: dict) -> None:
    for key, pose in found.items():
        if key in library:
            library[key]["seen"] += pose["seen"]
            library[key]["checked"] = max(library[key]["checked"], pose["checked"])
            library[key]["wrong"] += pose["wrong"]
            library[key]["shoe"] = library[key].get("shoe", 0) + pose.get("shoe", 0)
            for state, count in pose["states"].items():
                library[key]["states"][state] = library[key]["states"].get(state, 0) + count
            for frame, count in pose["frames"].items():
                library[key]["frames"][frame] = library[key]["frames"].get(frame, 0) + count
            for version, (seen, pictured) in pose["colours"].items():
                library[key]["colours"].setdefault(version, [0, pictured])[0] += seen
            library[key]["runs"].add(pose["run"])
        else:
            library[key] = dict(pose, runs={pose["run"]}, states=dict(pose["states"]),
                                frames=dict(pose["frames"]),
                                colours={v: list(entry) for v, entry in pose["colours"].items()})


def tile_sets(poses: list, chr_rom: bytes) -> list[list]:
    """Group an object's poses by the 4 KiB CHR regions their tiles come from.

    Poses that share a region stay together. Disjoint groups are the same object id drawn from
    different tile sets (the game loads other sprite banks in other levels), not different objects.
    """
    regions = [{o >> 12 for _, _, top, bottom, _, _ in p["sprites"] for o in (top, bottom)} for p in poses]
    groups: list[tuple[set, list]] = []
    for pose, mine in zip(poses, regions):
        joined = [g for g in groups if g[0] & mine]
        merged = (set(mine).union(*(g[0] for g in joined)), [pose] + [q for g in joined for q in g[1]])
        groups = [g for g in groups if g not in joined] + [merged]
    return [g[1] for g in sorted(groups, key=lambda g: -sum(p["seen"] for p in g[1]))]


def step_of(span: dict, index: dict) -> dict:
    return {"pose": index[span["shape"]], "frames": span["frames"], "object_state": span["state"], "at": span.get("at")}


def mario_frame_names(frames: dict, names: dict) -> dict:
    """Mario's display-frame values (Player_Frame) seen with a pose, with the reference's names.

    A value can have several names (the game reuses numbers across suits) and many values are an
    offset from a *_BASE name, so the names are candidates read from the equates, not a decision.
    """
    return {f"0x{f:02X}": {"count": n, "candidate_names": names.get(f, [])}
            for f, n in sorted(frames.items()) if f is not None}


def stretches(owner: tuple, found: list, chains: dict) -> list[dict]:
    """Every stretch of one owner's drawing that the emulator recorded frame by frame.

    A stretch is consecutive segments of one object slot (or routine) in one run, each a pose in ``found``.
    A step's "at" is the screen lines of the pose's top and bottom when it began.
    """
    index = {p["shape"]: n for n, p in enumerate(found)}
    out = []
    for (who, run, slot), spans in chains.items():
        if who != owner:
            continue
        steps, at, begun = [], None, None
        for span in sorted(spans, key=lambda s: s["start"]) + [None]:
            if span is not None and span["shape"] in index and (at is None or span["start"] == at):
                begun = span["start"] if begun is None else begun
                steps.append(step_of(span, index))
                at = span["start"] + span["frames"]
                continue
            if steps:
                out.append({"run": run, "slot": slot, "first_frame": begun,
                            "frames": sum(x["frames"] for x in steps), "steps": steps})
            steps, at, begun = [], None, None
            if span is not None and span["shape"] in index:
                begun, at = span["start"], span["start"] + span["frames"]
                steps.append(step_of(span, index))
    return out


def animation_sequences(found_stretches: list, longest: int = 600, keep: int = 3, cover_all: bool = False,
                        most: int = 60) -> list[dict]:
    """The stretches that show the most different poses, best first, each cut at ``longest`` game frames.

    It is a captured stretch of play with real timing, not the game's own animation table, and may begin or end
    partway through a cycle. With ``cover_all`` the first ``keep`` are followed by every further stretch that shows
    a pose none of the earlier ones show (at most ``most`` stretches in all), so that no pose seen inside an
    animation is lost for want of room.
    """
    out = []
    for stretch in found_stretches:
        if len({s["pose"] for s in stretch["steps"]}) < 2:
            continue
        total, cut = 0, []
        for step in stretch["steps"]:
            if total >= longest:
                break
            cut.append(step)
            total += step["frames"]
        out.append(dict(stretch, frames=total, steps=cut))
    out.sort(key=lambda s: (-len({x["pose"] for x in s["steps"]}), -s["frames"], s["run"]))
    kept = out[:keep]
    if cover_all:
        seen = {x["pose"] for q in kept for x in q["steps"]}
        rest = out[keep:]
        while rest and len(kept) < most:
            best = max(rest, key=lambda q: (len({x["pose"] for x in q["steps"]} - seen), -q["frames"]))
            gain = {x["pose"] for x in best["steps"]} - seen
            if not gain:
                break
            kept.append(best)
            seen |= gain
            rest.remove(best)
    return kept


CONTEXT, LONGEST_ADDED_HOLD = 16, 32          # game frames


def animation_reel(found_stretches: list, confirmed: int, best: dict | None) -> list[dict]:
    """Stretches to play one after another so that every confirmed pose (index below ``confirmed``) is seen.

    The best stretch comes first as it was captured. Each further one is cut to the part that shows poses not yet
    seen, with a little of what led up to it and followed, and its long holds are shortened.
    """
    wanted = set(range(confirmed))
    reel = [best] if best else []
    for stretch in reel:
        wanted -= {s["pose"] for s in stretch["steps"]}
    while wanted:
        pick = max(found_stretches, default=None,
                   key=lambda q: (len(wanted & {s["pose"] for s in q["steps"]}), -q["frames"], q["run"]))
        if pick is None or not wanted & {s["pose"] for s in pick["steps"]}:
            break
        steps = pick["steps"]
        seen: set = set()
        new = []
        for i, step in enumerate(steps):
            if step["pose"] in wanted - seen:
                seen.add(step["pose"])
                new.append(i)
        first, last, before, after = new[0], new[-1], 0, 0
        while first and before < CONTEXT:
            first -= 1
            before += steps[first]["frames"]
        while last + 1 < len(steps) and after < CONTEXT:
            last += 1
            after += steps[last]["frames"]
        cut = [dict(s, frames=min(s["frames"], LONGEST_ADDED_HOLD)) for s in steps[first:last + 1]]
        reel.append(dict(pick, first_frame=pick["first_frame"] + sum(s["frames"] for s in steps[:first]),
                         frames=sum(s["frames"] for s in cut), steps=cut))
        wanted -= {s["pose"] for s in cut}
    return reel


def between_poses(dropped: list, confirmed: list) -> list:
    """Poses seen only once that may still be shown in an animation: every tile is one a confirmed pose uses.

    A plant rising from its pipe is one such pose per pixel of height. They stay off the sheet."""
    def tiles(sprites: tuple) -> set:
        return {(top, bottom) for _, _, top, bottom, _, _ in sprites}

    known = set().union(*(tiles(p["sprites"]) for p in confirmed)) if confirmed else set()
    return [p for p in dropped if tiles(p["sprites"]) <= known]


def write_library(library: dict, output: Path, chr_rom: bytes, rgb: bytes, names: dict,
                  spans: list | None = None, pf_names: dict | None = None) -> tuple[list[dict], dict]:
    """One sheet of poses per owner, a catalogue and an index page."""
    owners: dict = {}
    wrong_bank: dict = {}
    for (owner, _), pose in library.items():
        if owner[0] == "wrong_bank":
            # Drawn from another object's tiles: shapes that belong to no object. Counted, not shown.
            wrong_bank[owner[1]] = wrong_bank.get(owner[1], 0) + 1
            continue
        owners.setdefault(owner, []).append(pose)
    (output / "sheets").mkdir(parents=True)
    (output / "animations").mkdir()
    chains: dict = {}
    for span in spans or []:
        if span["key"][0][0] == "wrong_bank":
            continue
        chains.setdefault((span["key"][0], span["run"], span["key"][1]), []).append(span)
    catalogue = []
    pf_names = pf_names or {}
    not_shown = {"unconfirmed_single_sightings": 0, "routine_poses": 0, "routines": [],
                 "wrong_bank_poses": sum(wrong_bank.values()),
                 "wrong_bank_drawn_for": sorted(names.get(i, f"object_{i:02X}") for i in wrong_bank)}
    groups = []
    for owner, found in sorted(owners.items(), key=lambda item: (item[0][0], str(item[0][1]))):
        if owner[0] == "routine" and str(owner[1]).startswith(NOT_SHOWN_ROUTINES):
            not_shown["routine_poses"] += len(found)
            not_shown["routines"].append(owner[1])
            continue
        kept = list(found)
        single = [p for p in kept if p["seen"] <= SINGLE_SIGHTING and not p["checked"]]
        kept = [p for p in kept if p not in single]
        not_shown["unconfirmed_single_sightings"] += len(single)
        sets = tile_sets(kept, chr_rom) if owner[0] != "player" else [kept]     # one sheet per suit
        for number, group in enumerate(sets, 1):
            groups.append((owner, group, f" (tile set {number} of {len(sets)})" if len(sets) > 1 else "",
                           between_poses(single, group)))
    for owner, found, tag, between in groups:
        kind, ident = owner
        found.sort(key=lambda p: (-p["seen"], p["run"], p["frame"]))
        numbered = kind == "object"
        label = names.get(ident, f"object_{ident:02X}") if numbered else ident
        stem = f"{kind}_{ident:02X}_{label}" if numbered else f"{kind}_{label}"
        if tag:
            stem += "_set" + tag.split()[2]
            label += tag
        partial = sprites.fragments([(p["seen"], p["sprites"]) for p in found])
        found = [p for n, p in enumerate(found) if n not in partial]
        drawn = sprites.choose_colours([list(p["colours"].values()) for p in found])
        images = [sprites.draw(picture, chr_rom, rgb) for picture in drawn]
        first, second = sprites.facings([p["sprites"] for p in found], chr_rom)
        picture, upper, lower = sprites.sheet_layout([images[n] for n in first],
                                                     [None if n is None else images[n] for n in second])
        picture.save(output / "sheets" / f"{stem}.png")
        rects = {n: r for n, r in zip(first, upper)} | {n: r for n, r in zip(second, lower) if n is not None}
        pictures = found + between                # indexes past the sheet's poses are frames seen only once
        if between:
            images += [sprites.draw(choice, chr_rom, rgb)
                       for choice in sprites.choose_colours([list(p["colours"].values()) for p in between])]
        recorded = stretches(owner, pictures, chains)
        longest = animation_sequences(recorded, keep=1)
        reel = animation_reel(recorded, len(found), longest[0] if longest else None) if len(found) > 1 else []
        files = played = None
        if reel:
            heights = [i.height for i in images]
            edge = sprites.anchor_edge([[(s["pose"], *s["at"]) for s in q["steps"] if s.get("at")] for q in recorded],
                                       heights)
            frames, durations = sprites.animation_frames(
                images, [(s["pose"], s["frames"]) for q in reel for s in q["steps"]], edge)
            sprites.save_animation(frames, durations, output / "animations" / f"{stem}.gif",
                                   output / "animations" / f"{stem}.png")
            files = {"gif": f"animations/{stem}.gif", "apng": f"animations/{stem}.png"}
            played = {"anchor": edge, "poses_shown": len({s["pose"] for q in reel for s in q["steps"] if s["pose"] < len(found)}),
                      "frames_seen_once": len({s["pose"] for q in reel for s in q["steps"] if s["pose"] >= len(found)}),
                      "stretches": [{k: q[k] for k in ("run", "slot", "first_frame", "frames")} for q in reel]}
        sequences = animation_sequences(stretches(owner, found, chains), cover_all=True)       # sheet poses only
        for sequence in sequences:
            sequence["steps"] = [{"pose": s["pose"], "frames": s["frames"],
                                  "object_state": STATE_NAMES.get(s["object_state"], s["object_state"])}
                                 for s in sequence["steps"]]
        catalogue.append({
            "owner": kind, "id": ident, "name": label, "fragments_left_out": len(partial), "sheet": f"sheets/{stem}.png",
            "arrangement": "captured", "palette": "captured", "tiles": "raw",
            "animation_files": files, "animation": played, "animations": sequences,
            "poses": [{"times_seen": p["seen"], "first_seen": {"run": p["run"], "frame": p["frame"]},
                       "runs": len(p["runs"]), "sheet_rect": rects.get(n),
                       "object_states": {STATE_NAMES.get(s, str(s)): c for s, c in sorted(p["states"].items())},
                       "mario_frames": mario_frame_names(p["frames"], pf_names),
                       "times_seen_in_kuribo_shoe": p.get("shoe", 0),
                       "screen_pixels_checked": p["checked"], "screen_pixels_wrong": p["wrong"],
                       "colour_versions": [{"times_seen": n, "colours": [list(s[5]) for s in pictured]}
                                           for n, pictured in sorted(p["colours"].values(), key=lambda v: -v[0])],
                       "sprites": [{"dx": dx, "dy": dy, "chr_offset_top": top, "chr_offset_bottom": bottom,
                                    "flip_h": bool(a & 0x40), "flip_v": bool(a & 0x80), "behind": bool(a & 0x20),
                                    "colours": list(colours)}
                                   for dx, dy, top, bottom, a, colours in picture]}
                      for n, (p, picture) in enumerate(zip(found, drawn))]})
    def section(c: dict) -> str:
        return (f"<h2>{html.escape(c['name'])} <small>{html.escape(c['owner'])}, {len(c['poses'])} poses</small></h2>"
                f"<img src=\"{html.escape(c['sheet'])}\">")

    rows = "".join(section(c) for c in catalogue)
    (output / "index.html").write_text(
        "<!doctype html><meta charset=\"utf-8\"><title>SMB3 sprites (private)</title>"
        "<style>body{font:14px sans-serif;background:#789;color:#fff}img{image-rendering:pixelated;zoom:3}"
        "small{font-weight:normal}</style><h1>SMB3 sprites captured by owner</h1>"
        "<p>A pose is what the game drew for one object or routine in one frame. It is not claimed to be "
        "a complete character.</p>" + rows, encoding="utf-8")
    return catalogue, not_shown


def run(rom_path: Path, levels: Path, work: Path, output: Path, report: Path, files: dict, exe: Path,
        rgb_profile: Path, only: list[str], jobs: int = 1) -> dict:
    for target in (work, output, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    rom = load_rom(rom_path)
    todo = jobs_for(levels, only)
    if not todo:
        raise ValueError("No runs to make")
    work.mkdir(parents=True)
    (work / "replay.nes").write_bytes(rom.image)
    library: dict = {}
    entries, spans, alive = [], [], set()
    cannon_runs: dict = {}
    event_runs: dict = {}
    with ProcessPoolExecutor(max_workers=jobs, initializer=_start,
                             initargs=(rom_path, work, files, exe, rgb_profile)) as pool:
        for result in pool.map(_run, todo):
            entries.append(result["entry"])
            merge(library, result["found"])
            spans += result["segments"]
            alive.update(result["alive"])
            for value in result["entry"].get("cannon_fires", []):
                cannon_runs.setdefault(value, []).append(result["entry"]["run"])
            for value in result["entry"].get("level_events", []):
                event_runs.setdefault(value, []).append(result["entry"]["run"])
            print(json.dumps({k: result["entry"][k] for k in ("run", "error") if k in result["entry"]}
                             | {"poses": len(result["found"])}), flush=True)

    assembly = refasm.assemble(files)
    names = {value: name[4:] for name, value in sorted(assembly.constants.items(), reverse=True)
             if name.startswith("OBJ_") and 0 <= value <= 0xD6}
    pf_names: dict = {}
    for name, value in assembly.constants.items():
        if name.startswith("PF_"):
            pf_names.setdefault(value, []).append(name)
    output.mkdir(parents=True)
    catalogue, not_shown = write_library(library, output, rom.chr, rgb_profile.read_bytes(), names, spans, pf_names)

    placed: set = set()
    for path in levels.glob("world*/*.json"):
        for objects in json.loads(path.read_text("utf-8"))["object_lists"]:
            placed.update(o["id"] for o in objects["objects"])
    captured = {c["id"] for c in catalogue if c["owner"] == "object"}
    used = {s[half] // 16 for c in catalogue for p in c["poses"] for s in p["sprites"]
            for half in ("chr_offset_top", "chr_offset_bottom")}

    routines = sorted(c["name"] for c in catalogue if c["owner"] == "routine")
    leftovers = [sprite_leftovers.outcome(files, i, names, i in alive, captured, routines, cannon_runs, event_runs)
                 for i in sorted(placed - captured)]

    def total(key):
        return sum(e[key] for e in entries)

    summary = {
        "schema": 1, "rom_sha256": rom.metadata.rom_sha256, "tool_git_commit": inventory.tool_commit(),
        "emulator_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "rgb_profile_sha256": hashlib.sha256(rgb_profile.read_bytes()).hexdigest(),
        "runs": len(entries), "runs_failed": [e["run"] for e in entries if "error" in e],
        "frames_recorded": total("records"), "frames_checked_against_screen": total("frames_checked"),
        "sprite_pixels_compared": total("pixels_compared"), "sprite_pixels_equal": total("pixels_equal"),
        "object_ids_named": len(names), "object_ids_placed_in_built_maps": len(placed),
        "object_ids_placed_and_captured": len(placed & captured),
        "object_ids_captured_not_placed": len(captured - placed),
        "object_ids_placed_not_captured": sorted(f"{i:02X} {names.get(i, '')}".strip() for i in placed - captured),
        "uncaptured_object_evidence": leftovers,
        "uncaptured_outcomes": dict(sorted(Counter(row["outcome"] for row in leftovers).items())),
        "poses_seen_in_kuribo_shoe": sum(bool(p["times_seen_in_kuribo_shoe"]) for c in catalogue for p in c["poses"]),
        "routines_captured": routines,
        "player_suits_captured": sorted(c["name"] for c in catalogue if c["owner"] == "player"),
        "poses": sum(len(c["poses"]) for c in catalogue),
        "poses_not_shown": not_shown,
        "fragment_poses_left_out": sum(c["fragments_left_out"] for c in catalogue),
        "poses_compared_with_screen": sum(bool(p["screen_pixels_checked"]) for c in catalogue for p in c["poses"]),
        "poses_with_wrong_pixels": sum(bool(p["screen_pixels_wrong"]) for c in catalogue for p in c["poses"]),
        "chr_tiles_used": len(used), "chr_tiles_total": len(rom.chr) // 16,
    }
    report.mkdir(parents=True)
    (report / "sprites.json").write_text(json.dumps(dict(summary, run_results=entries), indent=1) + "\n", "utf-8")
    (output / "catalogue.json").write_text(json.dumps(catalogue, indent=1) + "\n", "utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path, help="levels folder written by spritemine.level_build")
    p.add_argument("work", type=Path, help="New private directory for captures")
    p.add_argument("output", type=Path, help="New private directory for sheets and catalogue")
    p.add_argument("report", type=Path, help="New private directory for sprites.json")
    p.add_argument("--mesen", type=Path, required=True,
                   help="Mesen.exe with a settings.json beside it that allows script file access")
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--only", nargs="+", default=[], help="Level names to run, and 'player' for Mario; default all")
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2),
                   help="Emulators to run at once")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.work.resolve(), a.output, a.report, files, a.mesen.resolve(strict=True),
                      a.rgb_profile, a.only, a.jobs)
    except (OSError, ValueError, RuntimeError, KeyError, zipfile.BadZipFile, tarfile.TarError) as exc:
        print(f"sprite_run: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
