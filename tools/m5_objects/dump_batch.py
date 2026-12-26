"""Write the closed loop frames of every entry of every decoded level (asset_enemies.py --dump-frames), one file per level.

    python tools/m5_objects/dump_batch.py <rom zip> <levels dir> <sprite library> <new output dir> --rgb-profile <bin> --reference-dir <dir> [--jobs 5] [--only NAME ...]

The files are the input of ``enemy_loops_run.py --frames``. The output folder must not exist. Everything it writes is private
(recorded sprite memory of the game)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("rom", "levels", "library", "output"):
        p.add_argument(name, type=Path)
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--reference-dir", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=5)
    p.add_argument("--only", nargs="*", default=[])
    p.add_argument("--no-follow-shots", action="store_true", help="cannons: keep the camera at the generator (repeating shots for composed rooms)")
    a = p.parse_args(argv)
    if a.output.exists():
        raise FileExistsError(f"Refusing to overwrite: {a.output}")
    a.output.mkdir(parents=True)
    names = {}
    for f in sorted(a.levels.glob("world*/*.json")):
        d = json.loads(f.read_text("utf-8"))
        if sum(len(o["objects"]) for o in d["object_lists"]) and (not a.only or d["name"] in a.only):
            names.setdefault(d["name"], f)       # levels sharing a name are run once, as in enemy_batch
    status = []

    def run(name):
        t = time.time()
        cmd = [sys.executable, str(HERE / "asset_enemies.py"), str(a.rom), str(a.levels), str(a.library), "unused", "unused",
               "--level", name, "--every", "4", "--rgb-profile", str(a.rgb_profile), "--reference-dir", str(a.reference_dir),
               "--dump-frames", str(a.output / f"{name}.pkl.gz")] + (["--no-follow-shots"] if a.no_follow_shots else [])
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=1500)
            err = "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["failed"])[-1][:200]
        except subprocess.TimeoutExpired:
            err = "timeout 1500 s"
        row = {"level": name, "error": err, "seconds": round(time.time() - t)}
        status.append(row)
        print(json.dumps(row), flush=True)

    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(run, sorted(names)))
    (a.output / "status.json").write_text(json.dumps(sorted(status, key=lambda r: r["level"]), indent=1) + "\n", "utf-8")
    failed = [r["level"] for r in status if r["error"]]
    if failed:
        print(f"{len(failed)} level(s) failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
