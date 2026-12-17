"""Probe the decoded pipe, door and junction links in MesenCE.

``spritemine.level_links`` decodes where each pipe or door of each level leads. This tool checks
those links against the running game. For each entrance it starts a fresh headless MesenCE, has the
game load the level (see ``link_probe.lua``), drops the player in the air above the entrance, holds
the key that enters it, and records the game's own junction variables. It then compares what the
game did with the decoded link:

* ``Level_JctCtl`` (1 exit to map, 2 Big [?] area, 3 alternate area, 4 generic end area),
* ``Level_ExitToMap``,
* after the junction: the original layout pointer (alternate areas only), tileset and the player's screen and x position.

``--retry`` takes an earlier link_probe.json and tries its ``not_entered`` entrances again the way
``star_bot.py`` moves Mario: the star timer is held, he is dragged through the level to the entrance so
the camera follows, autoscroll is off, and then he is let go. Big [?] return pipes are skipped. Each
result keeps ``original_verdict`` and says in ``mode`` how its ``verdict`` was reached.

Apart from that, only the player's position is written. A probe where no pipe was entered is reported as
``not_entered`` (the probe failed to trigger the entrance, which says nothing about the decode).
Vertical levels and in-level transit pipes are not probed. Captures are game data and stay private.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from spritemine import inventory, level_build, level_links, refasm
from spritemine.rom import load_rom

HERE = Path(__file__).resolve().parent
BANK = 8192
WATCH = ("Level_PipeMove", "Level_JctCtl", "Level_ExitToMap", "Map_ReturnStatus", "Level_Tileset",
         "Level_LayPtrOrig_AddrL", "Level_LayPtrOrig_AddrH", "Player_XHi", "Player_X", "Player_YHi", "Player_Y",
         "Level_PipeExitDir", "Level_JctFlag", "LevelJctBQ_Flag",
         # not judged; logged to explain why an entrance was not triggered
         "Horz_Scroll", "Horz_Scroll_Hi", "Player_InAir", "Player_IsDying", "Level_AirshipCtl")
HOLD_FRAMES = 200
# Where the player is dropped relative to the entrance, and which keys enter it.
KEYS = {"vertical": "down", "door": "up"}


def empty_object_list(prg: bytes) -> int:
    bank = prg[6 * BANK:7 * BANK]
    at = bank.find(b"\x01\xff")
    if at < 0:
        raise ValueError("No empty object list found")
    return 0xC000 + at


def attempts(mouth: dict):
    """(start x, start y, keys) tries for one entrance, in order. Gravity brings the player down onto it."""
    x, y = mouth["x"] * 16, mouth["y"] * 16
    drop = max(y - 48, 0)
    if mouth["entry"] == "vertical":
        for dx in (16, 8, 24):          # a floor pipe: land on it and press down
            yield x + dx, drop, "down"
        for dx in (8, 4, 12):           # a ceiling pipe: stand just below it and jump up into it
            yield x + dx, y, "up,a"
    elif mouth["entry"] in ("door", "p_switch_door"):    # one tile wide, listed by its top tile: stand in it
        for dx in (0, 4, -4):
            yield x + dx, y, "up"
    else:                               # horizontal pipe mouth: walk into it from the left or the right
        yield x - 24, drop, "right"
        yield x + 40, drop, "left"


def below_attempts(mouth: dict):
    """(start x, start y, keys, tap) tries for a ceiling pipe from underneath: jump up into it, or swim up into it.

    Only vertical entrances have a ceiling form. ``tap`` is how often A is pressed again (0: held like any other try)."""
    if mouth["entry"] != "vertical":
        return
    x, y = mouth["x"] * 16, mouth["y"] * 16
    for below in (32, 64, 16):
        for tap in (0, 16):
            for dx in (8, 4, 12):
                yield x + dx, y + below, "up,a", tap


def transit_retry_attempts(mouth: dict):
    """(start x, start y, keys, tap) tries for a transit mouth that dropping onto it did not enter.

    A mouth on the top row has no room for the player inside the level, so he is put above it. Any other vertical
    mouth is tried from underneath, as a ceiling pipe."""
    if mouth["entry"] != "vertical":
        return
    if mouth["y"]:
        yield from below_attempts(mouth)
        return
    for above in (32, 40, 24):
        for dx in (8, 4, 12):
            yield mouth["x"] * 16 + dx, -above, "down", 0


def lift_attempts(mouth: dict):
    """(start x, start y, keys, tap, stages) tries for a ceiling pipe with nothing to jump from: go to the side of it
    high up, come down there, slide under the mouth and be raised into it with up held."""
    if mouth["entry"] != "vertical":
        return
    x, y = mouth["x"] * 16, mouth["y"] * 16
    for below in (8, 16, 24):
        for dx in (8, 4, 12):
            side = max(x + dx - 48, 8)
            yield x + dx, y + below, "up", 0, f"0,64,-,walk;{side},64,-,walk;{side},{y + below},-,walk"


def run_one(exe: Path, rom: Path, folder: Path, settings: dict) -> tuple[list[dict], str | None]:
    """The logged frames, and why the probe stopped early (``None`` if it ran to the end)."""
    folder.mkdir(parents=True)
    env = dict(os.environ, SM_DIR=str(folder), **{k: str(v) for k, v in settings.items()})
    command = [str(exe), "--testRunner", "--timeout=120", "--doNotSaveSettings",
               str(HERE / "link_probe.lua"), str(rom)]
    result = subprocess.run(command, env=env, cwd=str(exe.parent), capture_output=True, timeout=180,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    done = folder / "done.txt"
    state = done.read_text().strip() if done.is_file() else "no result"
    if result.returncode or not state.startswith(("probe complete", "probe incomplete")):
        raise RuntimeError(f"emulator exit {result.returncode}: {state}")
    stopped = state.split(":", 1)[1].rsplit(" frames=", 1)[0].strip() if state.startswith("probe incomplete") else None
    with (folder / "probe.csv").open(newline="") as handle:
        return [{k: int(v) for k, v in row.items()} for row in csv.DictReader(handle)], stopped


def motion(rows: list[dict]) -> dict:
    """Where the player was from the moment he was put at the entrance: evidence for a ``not_entered``."""
    probed = [r for r in rows if r.get("placed", 1)]
    if not probed:
        return {"frames": 0}

    def at(r):
        return [r["Player_XHi"] * 256 + r["Player_X"], r["Player_YHi"] * 256 + r["Player_Y"]]

    return {"frames": len(probed), "first": at(probed[0]), "last": at(probed[-1]),
            "positions": len({tuple(at(r)) for r in probed}),
            "frames_on_ground": sum(not r["Player_InAir"] for r in probed),
            "camera_x": [r["Horz_Scroll_Hi"] * 256 + r["Horz_Scroll"] for r in (probed[0], probed[-1])],
            "died": any(r["Player_IsDying"] for r in probed)}


def observe(rows: list[dict]) -> dict:
    """What the game did: the junction control values seen and the state when the new area was ready.

    Only the frames from the moment the player was put at the entrance count (``placed``)."""
    rows = [r for r in rows if r.get("placed", 1)]
    controls = [r["Level_JctCtl"] for r in rows]
    # Doors set Level_JctCtl without any pipe movement. A pipe movement already running on the first row is
    # the level's own "come out of a pipe" start, not an entrance, so only movement that begins counts.
    entered = any(controls) or any(b["Level_PipeMove"] and not a["Level_PipeMove"] for a, b in zip(rows, rows[1:]))
    seen = sorted({c for c in controls if c})
    first = next((i for i, c in enumerate(controls) if c), None)
    # An exit pipe raises Level_ExitToMap together with Level_JctCtl. The flag on its own, or long after the
    # junction, is something else ending the level (the player falling out of it, for one).
    exit_at = next((i for i, r in enumerate(rows) if r["Level_ExitToMap"]), None)
    exited = first is not None and exit_at is not None and abs(exit_at - first) <= 2
    out = {"pipe_or_door_entered": entered, "level_jct_ctl_values": seen, "exit_to_map": exited}
    if first is not None and not exited:
        # the junction is complete when the game clears Level_JctCtl again
        after = next((r for r in rows[first:] if r["Level_JctCtl"] == 0), None)
        if after:
            out["after"] = {"layout_address": after["Level_LayPtrOrig_AddrL"] | after["Level_LayPtrOrig_AddrH"] << 8,
                            "tileset": after["Level_Tileset"], "x_hi": after["Player_XHi"], "x": after["Player_X"],
                            "y_hi": after["Player_YHi"], "y": after["Player_Y"],
                            "exit_direction_code": after["Level_PipeExitDir"],
                            "big_question_flag": after["LevelJctBQ_Flag"]}
    return out


METHODS = {
    "drop": "level forced at load time with an empty object list; only the player's position is written",
    "star_drag": "retry of not_entered entrances: star timer held, player dragged to the entrance, autoscroll off",
    "ride": "retry of not_entered entrances: level loaded with its own object list, autoscroll left running, "
            "player held on screen with the star and invincibility timers until the entrance scrolled into view",
    "lift": "retry of not_entered ceiling pipes: the player is brought under the mouth and raised into it by position "
            "writes with up held",
    "below": "retry of not_entered vertical pipes from underneath: the player is put below the mouth and jumps, or "
             "swims, up into it with up and A",
    "vertical": "vertical levels: level forced at load time, the player dragged from the start to the entrance "
                "with the star and invincibility timers held",
    "pswitch_door": "P-switch doors: level loaded with its own object list, the player put where he sets off one of "
                    "the level's P-switches (bumping its brick first), then dragged to the door, star timer held",
    "transit": "in-level transit pipes: level forced at load time, the player dragged to the pipe with the star and "
               "invincibility timers held; where the game puts him out is recorded",
    "transit_retry": "retry of not_entered transit mouths: from underneath with a jump, or from above the level for "
                     "a mouth on its top row",
    "chain": "Big [?] return pipes: the player first enters the real pipe that leads to that screen, the game loads "
             "the Big [?] area itself, then only the player's position is written",
}
CONTROL_OF = {"exit_to_map": 1, "big_question_area": 2, "big_question_return": 2, "alt_area": 3, "generic_end_area": 4}


def judge(edge: dict, seen: dict) -> dict:
    """Compare one decoded link with what the game did."""
    expected = CONTROL_OF[edge["type"]]
    # A door in a level whose pipes exit to the map sets Level_JctCtl = 1, which the junction code runs as
    # Level_JctInit (alternate area); it does not set Level_ExitToMap.
    accepted = {expected, 1} if edge["type"] == "alt_area" and edge.get("trigger", {}).get("entry") in ("door", "p_switch_door") else {expected}
    if not seen["pipe_or_door_entered"]:
        return {"verdict": "not_entered"}
    checks = {"jct_ctl": bool(accepted & set(seen["level_jct_ctl_values"]))}
    if edge["type"] == "exit_to_map":
        checks["exit_to_map"] = seen["exit_to_map"]
    else:
        arrival, after = edge.get("arrival") or {}, seen.get("after")
        checks["junction_completed"] = after is not None
        if after and "origin" in edge:      # a chained Big [?] return: the game has to restore the area we left
            checks["left_big_question_area"] = after["big_question_flag"] == 0
            checks["tileset"] = after["tileset"] == edge["origin"]["tileset"]
            checks["layout_address"] = after["layout_address"] == edge["origin"]["layout_address"]
        if after and arrival and ("x" in arrival or "layout_address" in arrival) and edge["type"] != "big_question_return":
            if edge["type"] == "alt_area":   # Level_LayPtr itself advances while the level loads; the original pointer is set by Level_JctInit
                checks["layout_address"] = after["layout_address"] == arrival["layout_address"]
            checks["tileset"] = after["tileset"] == arrival["tileset"]
            if not arrival.get("keeps_player_position"):
                checks["x_hi"] = after["x_hi"] == arrival["x_hi"]
                checks["x"] = after["x"] == arrival["x"]
                checks["exit_direction"] = after["exit_direction_code"] == arrival["exit_direction_code"]
    return {"verdict": "match" if all(checks.values()) else "differs", "checks": checks}


def object_ids(prg: bytes, offset: int) -> list[int]:
    """The object ids of one object list: a lead byte, then (id, x, y) triples up to $FF."""
    ids, at = [], offset + 1
    while prg[at] != 0xFF:
        ids.append(prg[at])
        at += 3
    return ids


def switch_stages(grid: list, switch_tile: int, brick_tile: int, door: dict) -> list[str]:
    """How to set off each P-switch of a level, nearest to the door first, as ``link_probe.lua`` steps.

    The player is walked (dragged) to it first, so that the camera scrolls there and the doors on the way spawn.
    A bare switch is then dropped on. A brick holding one is first bumped from below (the player lands under it
    and jumps with A), then the switch that comes out of it is dropped on."""
    found = [(x, y, tile) for y, row in enumerate(grid) for x, tile in enumerate(row)
             if tile in (switch_tile, brick_tile)]
    found.sort(key=lambda s: abs(s[0] - door["x"]) + abs(s[1] - door["y"]))
    out = []
    for x, y, tile in found:
        if tile == switch_tile:
            drop = max(y * 16 - 48, 0)
            out.append(f"{x * 16},{drop},-,walk;{x * 16},{drop},-,switch")
        else:
            out.append(f"{x * 16},{y * 16 + 32},-,walk;{x * 16},{y * 16 + 32},a,200;{x * 16},{max(y * 16 - 64, 0)},-,switch")
    return out


def probe_jobs(links: dict, only: set, kinds: set, mode: str = "drop") -> list[dict]:
    """The entrances a mode probes. ``vertical`` takes the pipes and doors of vertical levels, ``pswitch_door``
    the P-switch doors, ``transit`` the in-level transit pipes (all levels), and every other mode the pipes and
    doors of sideways levels."""
    nodes = {(n["prg_offset"], n["tileset"]): n for n in links["nodes"]}
    jobs = []
    for edge in links["edges"]:
        wanted = ("in_level_transit",) if mode.startswith("transit") else CONTROL_OF
        if edge["type"] not in wanted or not isinstance(edge["from"], list):
            continue
        node = nodes[tuple(edge["from"])]
        trigger = edge["trigger"]
        entries = ("p_switch_door",) if mode == "pswitch_door" else ("vertical", "horizontal", "door")
        if trigger.get("entry") not in entries or (mode not in ("pswitch_door", "transit", "transit_retry")
                                                   and node["vertical"] != (mode == "vertical")):
            continue
        if only and node["label"] not in only:
            continue
        if kinds and edge["type"] not in kinds:
            continue
        jobs.append({"node": node, "edge": edge})
    return jobs


PIPE_ACTION_TRANSIT = 5      # Level_PipeMove bits 2-4 while entering a pipe that stays inside the area
TRANSIT_SETTLE = 30          # frames after the pipe movement that still count as part of it


def judge_transit(rows: list[dict], size: tuple[int, int] | None = None) -> dict:
    """What the game did with an in-level transit pipe. The decoder does not name the far end, so it is only recorded.

    ``match`` means the game began the pipe movement it uses inside an area, never started a junction, and the
    player came out again in the same area. Only the pipe itself is judged: what happens to the player more than
    half a second after he is out (an enemy, a pit) is not."""
    rows = [r for r in rows if r.get("placed", 1)]
    begins = next((i for i in range(1, len(rows)) if rows[i]["Level_PipeMove"] and not rows[i - 1]["Level_PipeMove"]), None)
    if begins is None:
        return {"verdict": "not_entered"}
    ends = next((i for i in range(begins, len(rows)) if not rows[i]["Level_PipeMove"]), None)
    during = rows[begins:ends]
    window = rows[begins:None if ends is None else ends + TRANSIT_SETTLE]
    actions = sorted({r["Level_PipeMove"] >> 2 & 7 for r in during if not r["Level_PipeMove"] & 0x80})
    area = ("Level_Tileset", "Level_LayPtrOrig_AddrL", "Level_LayPtrOrig_AddrH")
    checks = {"pipe_action_transit": PIPE_ACTION_TRANSIT in actions,
              "no_junction": not any(r["Level_JctCtl"] or r["Level_ExitToMap"] for r in window),
              "same_area": all(window[-1][k] == rows[begins - 1][k] for k in area)}
    out = {"checks": checks, "pipe_actions": actions}
    if ends is not None:
        # For one frame after the movement ends the screen byte of the position can still hold the transit's own value.
        last = rows[min(ends + 10, len(rows) - 1)]
        x, y = last["Player_XHi"] * 256 + last["Player_X"], last["Player_YHi"] * 256 + last["Player_Y"]
        out["far_end"] = {"pixel": [x, y], "tile": [x // 16, y // 16], "frames_in_pipe": ends - begins}
        if size and not (x < size[0] and y < size[1]):      # he did not come out anywhere in the level
            out["came_out_outside_the_map"] = True
    if not all(checks.values()):
        out["verdict"] = "differs"
    else:
        out["verdict"] = "match" if ends is not None and "came_out_outside_the_map" not in out else "not_entered"
        if ends is None:
            out["entered_but_not_out"] = True
    return out


def retry_keys(links: dict, earlier: dict, mode: str = "star_drag") -> set:
    """The (layout, tileset, link, x, y, entry) of entrances an earlier run could not trigger.

    ``chain`` takes the Big [?] return pipes and nothing else; the other modes leave them out."""
    if earlier.get("rom_sha256") != inventory.ROM_SHA256:
        raise ValueError("The earlier report is for another ROM")
    return {job_key(r["prg_offset"], r["tileset"], r["link"], r["trigger"]) for r in earlier["results"]
            if r["verdict"] == "not_entered" and (r["link"] == "big_question_return") == (mode == "chain")}


def job_key(offset: int, tileset: int, link: str, trigger: dict) -> tuple:
    return offset, tileset, link, trigger["x"], trigger["y"], trigger["entry"]


def via_entrance(links: dict, earlier: list[dict], node: dict, trigger: dict):
    """The pipe that leads to the screen of a Big [?] return pipe, and the probe try that entered it.

    The Big [?] area does not scroll sideways, so only a pipe whose decoded arrival is on the return pipe's
    screen can be used. Returns ``(edge, try, None)`` or ``(None, None, reason)``."""
    leading = [e for e in links["edges"] if e["type"] == "big_question_area"
               and e["to"] == [node["prg_offset"], node["tileset"]] and e["arrival"].get("x_hi") == trigger["screen"]]
    if not leading:
        return None, None, "no decoded pipe arrives on this screen of the Big [?] area"
    for edge in leading:
        for r in earlier:
            if (r["link"] == "big_question_area" and r["verdict"] == "match"
                    and [r["prg_offset"], r["tileset"]] == edge["from"]
                    and (r["trigger"]["x"], r["trigger"]["y"]) == (edge["trigger"]["x"], edge["trigger"]["y"])):
                entered = [t for t in r["tries"] if t.get("verdict") == "match"]
                if entered:
                    return edge, entered[-1], None
    return None, None, "the pipes that arrive on this screen were not entered themselves"


def merge_retry(earlier: list[dict], retried: list[dict], mode: str = "star_drag") -> list[dict]:
    """Every earlier result, with retried ones updated; the first verdict and the mode stay visible.

    An entrance that was already decided stays decided: a later attempt that does not trigger it says nothing about
    the decode. Entrances the earlier report did not have are added with ``not_probed`` as their first verdict."""
    again = {job_key(r["prg_offset"], r["tileset"], r["link"], r["trigger"]): r for r in retried}
    out = []
    for r in earlier:
        new = again.get(job_key(r["prg_offset"], r["tileset"], r["link"], r["trigger"]))
        if new and not (new["verdict"] not in ("match", "differs") and r["verdict"] in ("match", "differs")):
            history = r.get("history", []) + [{"mode": r.get("mode", "drop"), "verdict": r["verdict"],
                                               "tries": r.get("tries", [])}]
            out.append({**new, "original_verdict": r.get("original_verdict", r["verdict"]), "mode": mode,
                        "history": history})
        else:
            out.append({**r, "original_verdict": r.get("original_verdict", r["verdict"]),
                        "mode": r.get("mode", "drop")})
    had = {job_key(r["prg_offset"], r["tileset"], r["link"], r["trigger"]) for r in earlier}
    out += [{**r, "original_verdict": "not_probed", "mode": mode} for key, r in again.items() if key not in had]
    return out


def probe(rom_path: Path, links_file: Path, work: Path, report: Path, files: dict, exe: Path, only: list[str],
          kinds: list[str], limit: int, workers: int = 1,
          retry: Path | None = None, mode: str | None = None) -> dict:
    for target in (work, report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    rom = load_rom(rom_path)
    if rom.metadata.rom_sha256 != inventory.ROM_SHA256:
        raise ValueError("Unverified ROM: expected SMB3 US PRG1 / Revision A")
    assembly = refasm.assemble(files)
    if refasm.compare(assembly, rom.prg)["mismatched_bytes"]:
        raise ValueError("Reference does not match this ROM")
    labels = {**assembly.constants, **assembly.labels}
    links = json.loads(links_file.read_text("utf-8"))
    earlier = json.loads(retry.read_text("utf-8")) if retry else None
    mode = mode or ("star_drag" if earlier else "drop")
    new_entrances = mode in ("vertical", "pswitch_door", "transit")
    if (mode == "chain" or new_entrances) and not earlier:
        raise ValueError(f"--mode {mode} needs --retry: it adds to or builds on an earlier report")
    jobs = probe_jobs(links, set(only), set(kinds), mode)
    if earlier and not new_entrances:
        wanted = retry_keys(links, earlier, mode)
        jobs = [j for j in jobs
                if job_key(j["node"]["prg_offset"], j["node"]["tileset"], j["edge"]["type"], j["edge"]["trigger"]) in wanted]
    if mode == "ride" and not only:     # only a level with an autoscroll object has something to ride (the coin ship
                                        # scrolls without one: name it with --only)
        autoscroll = assembly.constants["OBJ_AUTOSCROLL"]
        jobs = [j for j in jobs
                if any(autoscroll in object_ids(rom.prg, o) for o in j["node"].get("object_lists", []))]
    if mode in ("below", "lift", "transit_retry"):
        jobs = [j for j in jobs if j["edge"]["trigger"].get("entry") == "vertical"]
    if limit:
        jobs = jobs[:limit]
    if not jobs:
        raise ValueError("No entrances to probe")
    work.mkdir(parents=True)
    (work / "replay.nes").write_bytes(rom.image)
    watch = ";".join(f"{name}={labels[name]}" for name in WATCH)
    nodes = {(n["prg_offset"], n["tileset"]): n for n in links["nodes"]}
    page_a000 = assembly.label_offsets["PAGE_A000_ByTileset"]

    def layout_address(node):
        base = 0xA000 if node["prg_offset"] // BANK == rom.prg[page_a000 + node["tileset"]] else 0xC000
        return base + node["prg_offset"] % BANK

    def object_address(node):
        """The object list the reference pairs with this layout (autoscroll objects and the like)."""
        lists = node.get("object_lists") or []
        if not lists and node["label"] == "CoinShipL":
            # No header names one: the world map's CoinShip_Objects table gives the coin ship its list.
            lists = [assembly.label_offsets["CoinShipO"]]
        if len(lists) != 1:
            raise ValueError(f"{node['label']}: expected one object list, found {len(lists)}")
        return 0xC000 + lists[0] - 6 * BANK

    def run_job(item):
        number, job = item
        node, edge = job["node"], job["edge"]
        trigger = edge["trigger"]
        entry = {"level": node["label"], "prg_offset": node["prg_offset"], "tileset": node["tileset"],
                 "link": edge["type"], "trigger": {k: trigger[k] for k in ("x", "y", "entry", "screen")}, "tries": []}
        loaded, extra = node, {}
        if mode == "chain":
            via, entered, why = via_entrance(links, earlier["results"], node, trigger)
            if via is None:
                entry.update(verdict="not_entered", reason=why)
                print(json.dumps({"job": number, **{k: entry[k] for k in ("level", "link", "verdict")}}), flush=True)
                return entry
            loaded = nodes[tuple(via["from"])]
            entry["via"] = {"level": loaded["label"], "trigger": {k: via["trigger"][k] for k in ("x", "y", "entry")},
                            "start": entered["start"], "keys": entered["keys"], "world": via["world"]}
            extra = {"SM_STAGES": f"{entered['start'][0]},{entered['start'][1]},{entered['keys'].replace(',', '+')},junction",
                     "SM_JCT": labels["Level_JctCtl"], "SM_WORLD": via["world"] - 1}
            edge = dict(edge, origin={"layout_address": layout_address(loaded), "tileset": loaded["tileset"]})
        elif mode == "ride":
            extra = {"SM_RIDE": 1, "SM_CAMERA": labels["Horz_Scroll"], "SM_CAMERA_HI": labels["Horz_Scroll_Hi"],
                     "SM_OBJECTS": object_address(node)}
        elif mode == "star_drag":
            extra = {"SM_STAR": 1, "SM_AUTOSCROLL": labels["Level_AScrlConfig"]}
        elif mode in ("vertical", "below", "lift"):     # dragged, so that the camera follows the player
            extra = {"SM_STAGE_DRAG": 4, "SM_STAR_HELD": 1}
            if mode == "lift":
                extra["SM_LIFT"] = 1
        elif mode.startswith("transit"):          # a long pipe takes a while: keep logging
            extra = {"SM_STAGE_DRAG": 4, "SM_STAR_HELD": 1, "SM_TAIL": 700}
        if mode.startswith("transit"):
            grid = level_build.run_loader(rom.prg, assembly, node["prg_offset"], node["tileset"],
                                          max((node["worlds"] or [1])[0] - 1, 0), level_build.SEEDS[0])["grid"]
            size = (len(grid[0]) * 16, len(grid) * 16)
        elif mode == "pswitch_door":
            world = max((node["worlds"] or [1])[0] - 1, 0)
            grid = level_build.run_loader(rom.prg, assembly, node["prg_offset"], node["tileset"], world,
                                          level_build.SEEDS[0])["grid"]
            switches = switch_stages(grid, labels["TILEA_PSWITCH"], labels["TILEA_BRICKPSWITCH"], trigger)
            extra = {"SM_STAGE_DRAG": 6, "SM_STAR_HELD": 1, "SM_PSWITCH": labels["Level_PSwitchCnt"],
                     "SM_OBJECTS": object_address(node)}
            if not switches:
                entry.update(verdict="not_entered", reason="no P-switch in this level")
                return entry
        tries = (below_attempts(trigger) if mode == "below" else lift_attempts(trigger) if mode == "lift"
                 else transit_retry_attempts(trigger) if mode == "transit_retry"
                 else (t + (0,) for t in attempts(trigger)))
        if mode == "pswitch_door":      # each switch, nearest first, standing in the door
            tries = [t + (stages,) for stages in switches[:3] for t in (a + (0,) for a in attempts(trigger))]
        for n, spec in enumerate(tries):
            x, y, keys, tap = spec[:4]
            settings = {"SM_LAYOUT": layout_address(loaded), "SM_OBJECTS": empty_object_list(rom.prg),
                        "SM_TILESET": loaded["tileset"], "SM_WORLD": max((loaded["worlds"] or [1])[0] - 1, 0),
                        "SM_HOOK": labels["PRG030_893F"], "SM_LOADER": labels["LevelLoad_ByTileset"],
                        "SM_PX": x, "SM_PY": y, "SM_KEYS": keys, "SM_HOLD_FRAMES": HOLD_FRAMES,
                        "SM_WATCH": watch, **extra}
            if tap:
                settings["SM_TAP"] = tap
            if len(spec) > 4:
                settings["SM_STAGES"] = spec[4]
            try:
                rows, stopped = run_one(exe, work / "replay.nes", work / f"p{number:04d}_{n}", settings)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                entry["tries"].append({"start": [x, y], "keys": keys, "error": str(exc)})
                continue
            seen = observe(rows)
            verdict = judge_transit(rows, size) if mode.startswith("transit") else judge(edge, seen)
            tried = {"start": [x, y], "keys": keys, "observed": seen, "player": motion(rows), **verdict}
            if tap:
                tried["tap_frames"] = tap
            if len(spec) > 4:
                tried["steps"] = spec[4]
            if stopped:
                tried["stopped"] = stopped
            entry["tries"].append(tried)
            if verdict["verdict"] != "not_entered":
                break
        decided = [t for t in entry["tries"] if t.get("verdict") in ("match", "differs")]
        entry["verdict"] = decided[-1]["verdict"] if decided else (
            "error" if all("error" in t for t in entry["tries"]) else "not_entered")
        print(json.dumps({"job": number, **{k: entry[k] for k in ("level", "link", "verdict")}}), flush=True)
        return entry

    with ThreadPoolExecutor(max_workers=max(workers, 1)) as pool:    # each job is its own emulator process
        results = list(pool.map(run_job, enumerate(jobs)))
    if earlier:
        results = merge_retry(earlier["results"], results, mode)
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    summary = {"schema": 1, "rom_sha256": rom.metadata.rom_sha256, "tool_git_commit": inventory.tool_commit(),
               "emulator_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
               "method": METHODS[mode],
               "entrances_probed": len(results), "verdicts": counts, "results": results}
    report.mkdir(parents=True)
    (report / "link_probe.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("links", type=Path, help="level_links.json written by spritemine.level_links")
    p.add_argument("work", type=Path, help="New private directory for captures")
    p.add_argument("report", type=Path, help="New private directory for link_probe.json")
    p.add_argument("--mesen", type=Path, required=True,
                   help="Mesen.exe with a settings.json beside it that allows script file access")
    p.add_argument("--only", nargs="+", default=[], help="Level labels to probe, for example W101L")
    p.add_argument("--kinds", nargs="+", default=[], choices=sorted(CONTROL_OF), help="Link types to probe")
    p.add_argument("--limit", type=int, default=0, help="Probe only the first N entrances")
    p.add_argument("--jobs", type=int, default=1, help="Emulator processes to run at once")
    p.add_argument("--retry", type=Path, help="Earlier link_probe.json: retry its not_entered entrances")
    p.add_argument("--mode", choices=sorted(METHODS), help="How to reach the entrance (default: drop, or "
                   "star_drag with --retry)")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = probe(a.rom, a.links, a.work.resolve(), a.report, files, a.mesen.resolve(strict=True),
                        a.only, a.kinds, a.limit, a.jobs, a.retry, a.mode)
    except (OSError, ValueError, RuntimeError, KeyError, tarfile.TarError) as exc:
        print(f"link_probe: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
