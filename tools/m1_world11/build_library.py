"""Build a complete private SpriteMine asset library from the original ROM.

One command replaces the hand-assembled package folders. From the verified SMB3
US PRG1 ROM ZIP plus the two captured graphics inputs it runs, in order:

1. static World 1-1 scene          (make_m1_bundle)
2. animated background             (animate_world11)
3. goal roulette                   (goal_card)
4. piranha plants                  (piranha_plants)
5. ground actors + GIF/PNG export  (ground_enemies) -> stage/, stage_export/
6. audio catalog (optional)        (spritemine.audio_catalog) -> audio/
7. world map package (optional)    imported and hash-checked -> map/
8. library index                   (spritemine.asset_library)

Outputs are private derived game data: never commit or upload them. Inputs are
only read. The library root and work directory must not already exist.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import animate_world11
import goal_card
import ground_enemies
import make_m1_bundle
import piranha_plants
from preview_tiles import ROM_SHA


def sha256_file(path: Path) -> str:
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def tool_commit() -> str | None:
    try:
        done = subprocess.run(['git', '-C', str(Path(__file__).resolve().parent), 'rev-parse', 'HEAD'],
                              capture_output=True, text=True, timeout=10, check=True)
        return done.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def import_map_package(package: Path, destination: Path) -> dict:
    """Copy only files listed in the package manifest, rejecting unsafe names. A folder or a ZIP of one."""
    if package.is_file() and zipfile.is_zipfile(package):
        with zipfile.ZipFile(package) as archive, tempfile.TemporaryDirectory() as unpacked:
            # Only plain file names are unpacked; anything else in the archive is never written.
            for name in archive.namelist():
                if Path(name).name == name and name not in ('.', '..'):
                    (Path(unpacked) / name).write_bytes(archive.read(name))
            return import_map_package(Path(unpacked), destination)
    manifest_path = package / 'manifest.json'
    if not manifest_path.is_file():
        raise ValueError(f'Map package has no manifest.json: {package}')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    destination.mkdir(parents=True)
    for name, expected in sorted(manifest['files'].items()):
        if Path(name).name != name or name in ('', '.', '..'):
            raise ValueError(f'Unsafe map file name: {name!r}')
        source = package / name
        if not source.is_file() or sha256_file(source) != expected:
            raise ValueError(f'Map file missing or hash mismatch: {name}')
        shutil.copyfile(source, destination / name)
    shutil.copyfile(manifest_path, destination / 'manifest.json')
    return manifest


def check_inputs(rom_zip: Path, graphics_zip: Path, rgb_profile: Path) -> dict:
    for label, path in (('ROM ZIP', rom_zip), ('graphics ZIP', graphics_zip), ('RGB profile', rgb_profile)):
        if not path.is_file():
            raise FileNotFoundError(f'{label} not found: {path}')
    rom = make_m1_bundle.load_single_rom_zip(rom_zip)
    if hashlib.sha256(rom).hexdigest() != ROM_SHA:
        raise ValueError('Unverified ROM: expected SMB3 US PRG1 / Revision A')
    inputs = {'rom_member_sha256': ROM_SHA, 'rom_input_sha256': sha256_file(rom_zip),
              'graphics_zip_sha256': sha256_file(graphics_zip), 'rgb_profile_sha256': sha256_file(rgb_profile)}
    if rom_zip.suffix.lower() == '.zip':
        inputs['rom_zip_sha256'] = inputs['rom_input_sha256']
    return inputs


def build_library(rom_zip: Path, graphics_zip: Path, rgb_profile: Path, output: Path, *,
                  work_dir: Path | None = None, keep_work: bool = False,
                  gme: str | None = None, skip_audio: bool = False,
                  audio_only: tuple[str, ...] = (), stems: tuple[str, ...] = (),
                  map_package: Path | None = None) -> dict:
    """Run the full chain. Removes the library root again if any step fails."""
    from spritemine import asset_library
    work_dir = work_dir or output.with_name(output.name + '.work')
    if output.exists() or work_dir.exists():
        raise FileExistsError(f'Refusing to overwrite: {output if output.exists() else work_dir}')
    inputs = check_inputs(rom_zip, graphics_zip, rgb_profile)
    steps: dict[str, str] = {}
    try:
        output.mkdir(parents=True)
        bundle = work_dir / '1_static'
        static = make_m1_bundle.build(rom_zip, bundle, rgb=rgb_profile, graphics_zip=graphics_zip)
        animated = animate_world11.build(rom_zip, static, graphics_zip, rgb_profile, work_dir / '2_animated')
        goal = goal_card.build(rom_zip, animated, graphics_zip, rgb_profile, work_dir / '3_goal')
        plants = piranha_plants.build(rom_zip, goal, graphics_zip, rgb_profile, work_dir / '4_piranha')
        # The final scene is built in place so its relative asset paths stay valid.
        final = ground_enemies.build(rom_zip, plants, graphics_zip, rgb_profile, output / 'stage')
        ground_enemies.export_scene(final, output / 'stage_export')
        for name, path in (('static', static), ('animated', animated), ('goal', goal),
                           ('piranha', plants), ('stage', final)):
            steps[name] = sha256_file(path)
        if map_package is not None:
            import_map_package(map_package, output / 'map')
        audio_manifest = None
        if not skip_audio:
            from spritemine import audio_catalog
            requests = tuple(r for r in audio_catalog.REQUESTS if not audio_only or r.name in audio_only)
            audio_manifest = audio_catalog.export_catalog(rom_zip, output / 'audio', gme, requests, stems=stems)
        catalog = asset_library.write_library(output)
        report = {
            'schema': 1,
            'inputs': inputs,
            'tool_git_commit': tool_commit(),
            'recipe_sha256': steps,
            'audio': 'skipped' if skip_audio else {'requests': len(audio_manifest['requests'])},
            'map': 'imported' if map_package else 'absent',
            'asset_count': len(catalog['assets']),
            'unavailable': catalog['unavailable'],
            'coverage_note': 'Inventory of what was built; not a claim of complete SMB3 coverage.',
        }
        (output / 'build_report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n',
                                                  encoding='utf-8')
        if not keep_work:
            shutil.rmtree(work_dir, ignore_errors=True)
        return report
    except BaseException:
        shutil.rmtree(output, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('rom_zip', type=Path)
    p.add_argument('graphics_zip', type=Path, help='Captured same-frame PPU/palette ZIP, automatically generated by unified build')
    p.add_argument('rgb_profile', type=Path, help='MesenCE 2C02 RGB24 palette profile (.bin)')
    p.add_argument('output', type=Path, help='New library directory (must not exist)')
    p.add_argument('--work-dir', type=Path, help='Intermediate scenes (default: <output>.work)')
    p.add_argument('--keep-work', action='store_true')
    p.add_argument('--gme', help='Path to the Game Music Emu shared library')
    p.add_argument('--skip-audio', action='store_true')
    p.add_argument('--audio-only', nargs='+', default=[], metavar='NAME', help='Limit audio requests')
    p.add_argument('--stems', nargs='+', default=[], metavar='NAME')
    p.add_argument('--map-package', type=Path, help='Existing map package (manifest.json + files; folder or ZIP) to import')
    a = p.parse_args(argv)
    try:
        report = build_library(a.rom_zip, a.graphics_zip, a.rgb_profile, a.output, work_dir=a.work_dir,
                               keep_work=a.keep_work, gme=a.gme, skip_audio=a.skip_audio,
                               audio_only=tuple(a.audio_only), stems=tuple(a.stems), map_package=a.map_package)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f'build_library: {exc}', file=sys.stderr)
        return 2
    print(f"Library built: {a.output} ({report['asset_count']} assets, "
          f"{len(report['unavailable'])} unavailable)")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
