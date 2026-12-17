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

from spritemine import inventory, level_links, refasm
from spritemine.rom import load_rom

HERE = Path(__file__).resolve().parent
BANK = 8192
WATCH = ("Level_PipeMove", "Level_JctCtl", "Level_ExitToMap", "Map_ReturnStatus", "Level_Tileset",
         "Level_LayPtrOrig_AddrL", "Level_LayPtrOrig_AddrH", "Player_XHi", "Player_X", "Player_YHi", "Player_Y",
         "Level_PipeExitDir", "Level_JctFlag", "LevelJctBQ_Flag")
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
    elif mouth["entry"] == "door":      # a door is one tile wide and listed by its top tile: stand in it
        for dx in (0, 4, -4):
            yield x + dx, y, "up"
    else:                               # horizontal pipe mouth: walk into it from the left or the right
        yield x - 24, drop, "right"
        yield x + 40, drop, "left"


def run_one(exe: Path, rom: Path, folder: Path, settings: dict) -> list[dict]:
    folder.mkdir(parents=True)
    env = dict(os.environ, SM_DIR=str(folder), **{k: str(v) for k, v in settings.items()})
    command = [str(exe), "--testRunner", "--timeout=120", "--doNotSaveSettings",
               str(HERE / "link_probe.lua"), str(rom)]
    result = subprocess.run(command, env=env, cwd=str(exe.parent), capture_output=True, timeout=180,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    done = folder / "done.txt"
    if result.returncode or not done.is_file() or not done.read_text().startswith("probe complete"):
        state = done.read_text().strip() if done.is_file() else "no result"
        raise RuntimeError(f"emulator exit {result.returncode}: {state}")
    with (folder / "probe.csv").open(newline="") as handle:
        return [{k: int(v) for k, v in row.items()} for row in csv.DictReader(handle)]


def observe(rows: list[dict]) -> dict:
    """What the game did: the junction control values seen and the state when the new area was ready."""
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
                            "exit_direction_code": after["Level_PipeExitDir"]}
    return out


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
        if after and arrival and ("x" in arrival or "layout_address" in arrival) and edge["type"] != "big_question_return":
            if edge["type"] == "alt_area":   # Level_LayPtr itself advances while the level loads; the original pointer is set by Level_JctInit
                checks["layout_address"] = after["layout_address"] == arrival["layout_address"]
            checks["tileset"] = after["tileset"] == arrival["tileset"]
            if not arrival.get("keeps_player_position"):
                checks["x_hi"] = after["x_hi"] == arrival["x_hi"]
                checks["x"] = after["x"] == arrival["x"]
                checks["exit_direction"] = after["exit_direction_code"] == arrival["exit_direction_code"]
    return {"verdict": "match" if all(checks.values()) else "differs", "checks": checks}


def probe_jobs(links: dict, only: set, kinds: set) -> list[dict]:
    nodes = {(n["prg_offset"], n["tileset"]): n for n in links["nodes"]}
    jobs = []
    for edge in links["edges"]:
        if edge["type"] not in CONTROL_OF or not isinstance(edge["from"], list):
            continue
        node = nodes[tuple(edge["from"])]
        trigger = edge["trigger"]
        if node["vertical"] or trigger.get("entry") not in ("vertical", "horizontal", "door"):
            continue
        if only and node["label"] not in only:
            continue
        if kinds and edge["type"] not in kinds:
            continue
        jobs.append({"node": node, "edge": edge})
    return jobs


def retry_keys(links: dict, earlier: dict) -> set:
    """The (layout, tileset, link, x, y, entry) of entrances an earlier run could not trigger."""
    if earlier.get("rom_sha256") != inventory.ROM_SHA256:
        raise ValueError("The earlier report is for another ROM")
    return {job_key(r["prg_offset"], r["tileset"], r["link"], r["trigger"]) for r in earlier["results"]
            if r["verdict"] == "not_entered" and r["link"] != "big_question_return"}


def job_key(offset: int, tileset: int, link: str, trigger: dict) -> tuple:
    return offset, tileset, link, trigger["x"], trigger["y"], trigger["entry"]


def merge_retry(earlier: list[dict], retried: list[dict]) -> list[dict]:
    """Every earlier result, with retried ones updated; the first verdict and the mode stay visible."""
    again = {job_key(r["prg_offset"], r["tileset"], r["link"], r["trigger"]): r for r in retried}
    out = []
    for r in earlier:
        new = again.get(job_key(r["prg_offset"], r["tileset"], r["link"], r["trigger"]))
        if new:
            out.append({**new, "original_verdict": r["verdict"], "mode": "star_drag"})
        else:
            out.append({**r, "original_verdict": r["verdict"], "mode": r.get("mode", "drop")})
    return out


def probe(rom_path: Path, links_file: Path, work: Path, report: Path, files: dict, exe: Path, only: list[str],
          kinds: list[str], limit: int, workers: int = 1,
          retry: Path | None = None) -> dict:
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
    jobs = probe_jobs(links, set(only), set(kinds))
    earlier = json.loads(retry.read_text("utf-8")) if retry else None
    if earlier:
        wanted = retry_keys(links, earlier)
        jobs = [j for j in jobs
                if job_key(j["node"]["prg_offset"], j["node"]["tileset"], j["edge"]["type"], j["edge"]["trigger"]) in wanted]
    if limit:
        jobs = jobs[:limit]
    if not jobs:
        raise ValueError("No entrances to probe")
    work.mkdir(parents=True)
    (work / "replay.nes").write_bytes(rom.image)
    watch = ";".join(f"{name}={labels[name]}" for name in WATCH)

    def run_job(item):
        number, job = item
        node, edge = job["node"], job["edge"]
        trigger = edge["trigger"]
        entry = {"level": node["label"], "prg_offset": node["prg_offset"], "tileset": node["tileset"],
                 "link": edge["type"], "trigger": {k: trigger[k] for k in ("x", "y", "entry", "screen")}, "tries": []}
        for n, (x, y, keys) in enumerate(attempts(trigger)):
            settings = {"SM_LAYOUT": 0xA000 + node["prg_offset"] % BANK if node["prg_offset"] // BANK == rom.prg[
                assembly.label_offsets["PAGE_A000_ByTileset"] + node["tileset"]] else 0xC000 + node["prg_offset"] % BANK,
                "SM_OBJECTS": empty_object_list(rom.prg), "SM_TILESET": node["tileset"],
                "SM_WORLD": max((node["worlds"] or [1])[0] - 1, 0), "SM_HOOK": labels["PRG030_893F"],
                "SM_LOADER": labels["LevelLoad_ByTileset"], "SM_PX": x, "SM_PY": y, "SM_KEYS": keys,
                "SM_HOLD_FRAMES": HOLD_FRAMES, "SM_WATCH": watch}
            if earlier:
                settings.update(SM_STAR=1, SM_AUTOSCROLL=labels["Level_AScrlConfig"])
            try:
                rows = run_one(exe, work / "replay.nes", work / f"p{number:04d}_{n}", settings)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                entry["tries"].append({"start": [x, y], "keys": keys, "error": str(exc)})
                continue
            seen = observe(rows)
            verdict = judge(edge, seen)
            entry["tries"].append({"start": [x, y], "keys": keys, "observed": seen, **verdict})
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
        results = merge_retry(earlier["results"], results)
    counts = {}
    for r in results:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    summary = {"schema": 1, "rom_sha256": rom.metadata.rom_sha256, "tool_git_commit": inventory.tool_commit(),
               "emulator_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
               "method": "level forced at load time with an empty object list; only the player's position is written" if not earlier else
               "retry of not_entered entrances: star timer held, player dragged to the entrance, autoscroll off",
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
    p.add_argument("--retry", type=Path, help="Earlier link_probe.json: retry its not_entered entrances with the star drag")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = probe(a.rom, a.links, a.work.resolve(), a.report, files, a.mesen.resolve(strict=True),
                        a.only, a.kinds, a.limit, a.jobs, a.retry)
    except (OSError, ValueError, RuntimeError, KeyError, tarfile.TarError) as exc:
        print(f"link_probe: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({k: v for k, v in summary.items() if k != "results"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
