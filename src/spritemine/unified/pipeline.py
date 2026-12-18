"""Run the producers in order from one ROM, then assemble.

Stages: levels, links, sprites, graphics, panoramas, audio. A stage whose finished folder is passed with --reuse is not run.
Installed MesenCE and GME are discovered automatically. Graphics snapshots and the RGB profile are produced in the work folder.
Everything lands under the work folder
(default <out>.work), the library under <out>. Nothing here touches the ROM.
"""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
STAGES = ("levels", "links", "sprites", "graphics", "panoramas", "audio")


@dataclass
class Plan:
    stage: str
    commands: list[list[str]]
    folders: dict[str, Path]                 # what the stage leaves behind, by role
    needs: list[str] = field(default_factory=list)


def plan(a: dict, work: Path, reuse: dict | None = None) -> list[Plan]:
    """Commands per stage. `a` holds rom, rgb_profile, graphics_zip, mesen, gme, worlds, jobs (strings or Paths)."""
    py = sys.executable
    rom, rgb = str(a["rom"]), str(a.get("rgb_profile") or work / 'rgb_profile.bin')
    w = work
    levels_out, levels_rep = w / "levels", w / "levels_report"
    reuse = reuse or {}
    lv = Path(reuse.get("levels", levels_out / "levels"))
    sprites_out = Path(reuse.get("sprites", w / "sprites"))
    ref = (["--reference-dir", str(a['reference_dir'])] if a.get('reference_dir') else ["--fetch-reference"])
    graphics_zip = Path(a.get('graphics_zip') or w / 'graphics_snapshot.zip')
    capture_commands = [] if a.get('graphics_zip') else [[py, str(REPO / 'tools/m1_world11/capture_graphics.py'),
        rom, str(lv), str(w / 'graphics_capture'), str(graphics_zip), str(a.get('mesen') or 'Mesen.exe'), *ref]]
    plans = [
        Plan("levels", [[py, "-m", "spritemine.level_build", rom, str(levels_out), str(levels_rep), *ref, "--rgb-profile", rgb]],
             {"levels": lv}, ["rgb_profile"]),
        Plan("links", [[py, "-m", "spritemine.level_links", rom, str(w / "links"), str(w / "links_report"), *ref,
                        "--rgb-profile", rgb]], {"links": w / "links"}, ["rgb_profile"]),
        Plan("sprites", [[py, str(REPO / "tools/m4_sprites/sprite_run.py"), rom, str(lv), str(w / "sprites_work"),
                          str(sprites_out), str(w / "sprites_report"), "--mesen", str(a.get("mesen")), "--rgb-profile", rgb,
                          *ref, "--jobs", str(a.get("jobs", 4))]], {"sprites": sprites_out}, ["rgb_profile", "mesen"]),
        Plan("graphics", capture_commands + [[py, str(REPO / "tools/m1_world11/build_library.py"), rom, str(graphics_zip), rgb,
                           str(w / "graphics"), "--work-dir", str(w / "graphics_work"), "--skip-audio",
                           *(["--map-package", str(a["map_package"])] if a.get("map_package") else [])]],
             {"graphics": w / "graphics"}, ["rgb_profile"] + ([] if a.get('graphics_zip') else ['mesen'])),
        Plan("panoramas", [[py, str(REPO / "tools/m5_objects/enemy_batch.py"), rom, str(lv), str(sprites_out),
                            str(w / "panoramas"), str(w / "panoramas_report"), "--rgb-profile", rgb,
                            "--worlds", *[str(x) for x in a.get("worlds", range(1, 9))], "--jobs", str(a.get("jobs", 4)),
                            *(['--mode', 'creative'] if a.get('panorama_mode') == 'creative' else []),
                            *(['--reference-dir', str(a['reference_dir'])] if a.get('reference_dir') else [])]],
             {"panoramas": w / "panoramas", "panorama_reports": w / "panoramas_report"}, ["rgb_profile"]),
        Plan("audio", [[py, "-m", "spritemine.audio_catalog", rom, str(w / "audio"), "--gme", str(a.get("gme")),
                        "--stems", "overworld", "underground"],
                       [py, "-m", "spritemine.apu_trace", rom, "--all-music", str(w / "apu_loops.json")],
                       [py, "-m", "spritemine.audio_loops", str(w / "audio"), "--trace", str(w / "apu_loops.json")]],
             {"audio": w / "audio"}, ["gme"]),
    ]
    return plans


def run(a: dict, out: Path, work: Path, *, reuse: dict[str, Path], skip: set[str], dry_run: bool, link: bool = False, provided_maps: dict[int, Path] | None = None) -> dict:
    from .assemble import assemble
    from . import toolchain
    from .. import inventory
    out, work = Path(out), Path(work)
    a = dict(a)
    active = [p for p in plan(a, work, reuse) if p.stage not in skip and not any(r in reuse for r in p.folders)]
    needs = {n for p in active for n in p.needs}
    if 'rgb_profile' in needs and not a.get('rgb_profile'):
        needs.add('mesen')
    for name, fallback in (('mesen', 'Mesen.exe'), ('gme', 'gme.dll')):
        if name in needs and not a.get(name):
            a[name] = fallback if dry_run else toolchain.find_tool(name, REPO.parent.parent)
    if 'rgb_profile' in needs and not a.get('rgb_profile'):
        target = work / 'rgb_profile.bin'
        if not dry_run:
            profile = toolchain.rgb_profile_from_mesen(Path(a['mesen']))
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.read_bytes() != profile:
                raise ValueError(f'Existing work RGB profile differs: {target}')
            if not target.exists():
                target.write_bytes(profile)
        a['rgb_profile'] = target
    if any(p.stage in ('levels', 'links', 'sprites', 'graphics', 'panoramas') for p in active):
        ref_dir = Path(a.get('reference_dir') or work / 'reference')
        if not dry_run:
            if not ref_dir.exists():
                toolchain.acquire_reference(ref_dir)
            elif inventory.reference_digest(inventory.read_reference_dir(ref_dir)) != inventory.REF_TEXT_SHA256:
                raise ValueError('Existing work reference digest mismatch')
        a['reference_dir'] = ref_dir
    folders: dict[str, Path] = {}
    for p in plan(a, work, reuse):
        reused = [r for r in p.folders if r in reuse]
        if reused or p.stage in skip:
            for role, path in reuse.items():
                if role in p.folders:
                    folders[role] = Path(path)
            print(f"[{p.stage}] {'reusing ' + str({r: str(reuse[r]) for r in reused}) if reused else 'skipped'}")
            continue
        absent = [n for n in p.needs if not a.get(n)]
        if absent:
            raise SystemExit(f"stage {p.stage} needs: {', '.join('--' + n.replace('_', '-') for n in absent)} (or --reuse/--skip it)")
        for cmd in p.commands:
            print(f"[{p.stage}] {' '.join(cmd)}")
            if not dry_run:
                r = subprocess.run(cmd, cwd=REPO)
                if r.returncode:
                    raise SystemExit(f"stage {p.stage} failed with exit code {r.returncode}; nothing was assembled")
        folders.update(p.folders)
    if dry_run:
        print("[assemble] (dry run) would assemble:", {k: str(v) for k, v in folders.items()})
        if provided_maps:
            print("[assemble] would import provided map packages:", provided_maps)
        return {"dry_run": True}
    return assemble(a["rom"], out, link=link, provided_maps=provided_maps,
                    rgb_profile=a.get("rgb_profile"), **folders)
