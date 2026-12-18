"""Run the enemy-only panorama (asset_enemies.py) over every decoded level of some worlds and write a coverage summary.

    python tools/m5_objects/enemy_batch.py <rom zip> <levels dir> <sprite library> <output dir> <report dir> --rgb-profile <bin> --worlds 2 3 4

Runs six levels at a time with a 15 minute limit each; a level that fails is recorded with its error and the rest go on.
Levels with an empty object list are skipped. The coverage table is written to <report dir>/coverage.json and coverage.md.
Output and report folders must not exist. Everything it writes is private (it holds extracted graphics).
"""
from __future__ import annotations

import argparse
import collections
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Entries that are generators, controllers or scene objects rather than enemies: not expected to have a drawn instance.
NOT_ENEMIES = ("CFIRE", "AUTOSCROLL", "TREASURE", "PIPEWAYCONTROLLER", "CLOUDSINBG", "BONUSCONTROLLER", "CANCELEVENT",
               "CHEEPBEGIN", "CHEEPCHEEPBEGIN", "TOADANDKING", "LAKITUFLEE")
BLOCKED = ("HAMMERBRO",)           # does not spawn from the object list in this rebuild (not understood yet)


def classify(missing: list[str], vertical: bool = False, beyond: list[str] = (), unreachable: list[str] = ()) -> dict:
    """vertical: a vertically scrolling level; the panorama camera only scrolls sideways, so its enemies cannot be reached."""
    out = {"not_enemies": 0, "blocked": 0, "vertical_level": 0, "beyond_width": 0, "out_of_order": 0, "unexplained": []}
    for m in missing:
        kind = m.split(" ", 1)[1][4:]
        if m in beyond:
            out["beyond_width"] += 1          # placed past the level's last screen: the game's scroll never reaches it
        elif any(n in kind for n in NOT_ENEMIES):
            out["not_enemies"] += 1
        elif m in unreachable:
            out["out_of_order"] += 1          # out of screen order in the list: the game's spawn walk never visits it
        elif vertical:
            out["vertical_level"] += 1
        elif any(n in kind for n in BLOCKED):
            out["blocked"] += 1
        else:
            out["unexplained"].append(m)
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("rom", "levels", "library", "output", "report"):
        p.add_argument(name, type=Path)
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--worlds", type=int, nargs="+", required=True)
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--only", nargs="+", default=[], help="Level names to run; default is every level of the worlds")
    p.add_argument('--mode', choices=('source', 'creative'), default='source')
    p.add_argument('--reference-dir', type=Path, help='Pinned disassembly source already acquired by the build')
    a = p.parse_args(argv)
    for target in (a.output, a.report):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    a.report.mkdir(parents=True)
    names = []
    vertical = {}
    for w in a.worlds:
        for f in sorted((a.levels / f"world{w}").glob("*.json")):
            d = json.loads(f.read_text("utf-8"))
            vertical[d["name"]] = bool(d["vertical"])
            if sum(len(o["objects"]) for o in d["object_lists"]) and (not a.only or d["name"] in a.only):
                names.append((w, d["name"]))
    if len({n for _, n in names}) != len(names):
        dup = [n for n, c in collections.Counter(n for _, n in names).items() if c > 1]
        print("note: levels sharing a name are run once (the tool picks by name):", dup)
        names = list({n: (w, n) for w, n in names}.values())
    status = []

    def run(item):
        w, name = item
        t = time.time()
        cmd = [sys.executable, str(HERE / "asset_enemies.py"), str(a.rom), str(a.levels), str(a.library),
               str(a.output / name), str(a.report / name), "--level", name, "--every", "4",
               "--rgb-profile", str(a.rgb_profile)]
        cmd += ['--reference-dir', str(a.reference_dir)] if a.reference_dir else ['--fetch-reference']
        if a.mode == 'creative':
            cmd += ['--mode', 'creative']
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
            err = "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["failed"])[-1][:200]
        except subprocess.TimeoutExpired:
            err = "timeout 900 s"
        result = {"world": w, "level": name, "error": err, "seconds": round(time.time() - t)}
        status.append(result)
        print(json.dumps(result), flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, names))
    rows = []
    for s in sorted(status, key=lambda s: (s["world"], s["level"])):
        row = dict(s)
        if not s["error"]:
            d = json.loads((a.report / s["level"] / "asset_enemies.json").read_text("utf-8"))
            row.update(tileset=d["tileset"], entries=d["decoded_entries"], spawned=d["entries_with_an_instance"],
                       **classify(d["entries_without_an_instance"], False, d.get("entries_beyond_level_width", []),
                                  d.get("entries_unreachable_by_spawn_walk", [])))
        rows.append(row)
    (a.report / "coverage.json").write_text(json.dumps(rows, indent=1) + "\n", "utf-8")
    lines = ["| World | Levels run | Failed | Entries | Spawned | Not enemies | Blocked | Beyond width | Out of order | Unexplained |", "|---|---|---|---|---|---|---|---|---|---|"]
    for w in sorted({r["world"] for r in rows}):
        rs = [r for r in rows if r["world"] == w]
        ok = [r for r in rs if not r["error"]]
        lines.append(f"| {w} | {len(rs)} | {len(rs) - len(ok)} | {sum(r['entries'] for r in ok)} | {sum(r['spawned'] for r in ok)} | "
                     f"{sum(r['not_enemies'] for r in ok)} | {sum(r['blocked'] for r in ok)} | {sum(r['beyond_width'] for r in ok)} | {sum(r['out_of_order'] for r in ok)} | {sum(len(r['unexplained']) for r in ok)} |")
    (a.report / "coverage.md").write_text("\n".join(lines) + "\n", "utf-8")
    print("\n".join(lines))
    failed = [r["level"] for r in rows if r["error"]]
    if failed:          # the table is written either way, but a caller must not take the run for complete
        print(f"{len(failed)} level(s) failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
