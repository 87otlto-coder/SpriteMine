"""Synthetic tests for the ROM-to-library build command; no game data."""
from __future__ import annotations

import hashlib
import json
import zipfile
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools' / 'm1_world11'))
import build_library as bl
import ground_enemies as ge
from spritemine import asset_library as lib

CALLS: list[str] = []


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def fake_recipe(dest: Path, name: str) -> Path:
    dest.mkdir(parents=True)
    CALLS.append(name)
    path = dest / 'recipe.json'
    path.write_text(json.dumps({'assets': {}}), encoding='utf-8')
    return path


def install_fakes(monkeypatch, fail_at=None):
    CALLS.clear()

    def step(name):
        def run(*args, **kw):
            if name == fail_at:
                raise ValueError('boom')
            return fake_recipe(args[1] if name == 'static' else args[-1], name)
        return run

    def static(rom, out, **kw):
        if fail_at == 'static':
            raise ValueError('boom')
        return fake_recipe(out, 'static')

    def final(rom, prev, gz, rgb, dest):
        path = fake_recipe(dest, 'ground')
        Image.new('RGB', (8, 8), 'red').save(dest / 'tile.png')
        path.write_text(json.dumps({'assets': {'tile': {
            'file': 'tile.png', 'sha256': sha(dest / 'tile.png'),
            'provenance': {'rom_sha256': 'test'}}}}), encoding='utf-8')
        return path

    def export(recipe, out):
        out.mkdir()
        Image.new('RGB', (8, 8), 'blue').save(out / 'scene.gif')
        Image.new('RGB', (8, 8), 'blue').save(out / 'static.png')
        manifest = {'recipe_sha256': 'r', 'size': [8, 8], 'ticks': 1, 'tick_ms': 40,
                    'outputs': {'scene.gif': sha(out / 'scene.gif'), 'static.png': sha(out / 'static.png')}}
        ge.write_export_verification(out, manifest, {'ok': True})

    monkeypatch.setattr(bl.make_m1_bundle, 'build', static)
    monkeypatch.setattr(bl.animate_world11, 'build', step('animated'))
    monkeypatch.setattr(bl.goal_card, 'build', step('goal'))
    monkeypatch.setattr(bl.piranha_plants, 'build', step('piranha'))
    monkeypatch.setattr(bl.ground_enemies, 'build', final)
    monkeypatch.setattr(bl.ground_enemies, 'export_scene', export)
    monkeypatch.setattr(bl, 'check_inputs', lambda *a: {'rom_member_sha256': 'x'})


def map_package(root: Path) -> Path:
    root.mkdir()
    Image.new('RGB', (8, 8), 'green').save(root / 'world1_4x.gif')
    (root / 'manifest.json').write_text(json.dumps({
        'files': {'world1_4x.gif': sha(root / 'world1_4x.gif')}, 'rom_sha256': 'test',
        'source_prg_offsets_excluding_header': {}, 'limitations': []}), encoding='utf-8')
    return root


def run(tmp_path, **kw):
    p = tmp_path / 'in.bin'
    return bl.build_library(p, p, p, tmp_path / 'lib', skip_audio=True, **kw)


def test_full_chain_builds_stage_and_library(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    report = run(tmp_path, map_package=map_package(tmp_path / 'map_in'))
    assert CALLS == ['static', 'animated', 'goal', 'piranha', 'ground']
    lib_root = tmp_path / 'lib'
    verification = json.loads((lib_root / 'stage_export/ground_export_verification.json').read_text())
    assert verification['gif_sha256'] == sha(lib_root / 'stage_export/scene.gif')
    ids = {a['id'] for a in lib.build(lib_root)['assets']}
    assert {'stage:tile', 'stage:panorama', 'map:world1_4x.gif'} <= ids
    assert report['asset_count'] == len(ids) and report['audio'] == 'skipped'
    assert (lib_root / 'build_report.json').is_file()
    assert not (tmp_path / 'lib.work').exists()


def test_without_map_or_audio_uses_stage_composition(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    run(tmp_path)
    recipe = json.loads((tmp_path / 'lib/composition.json').read_text())
    assert recipe['visual'] == 'stage:panorama' and recipe['audio'] is None
    assert 'Visual only' in (tmp_path / 'lib/index.html').read_text(encoding='utf-8')


def test_refuses_existing_output(tmp_path, monkeypatch):
    install_fakes(monkeypatch)
    (tmp_path / 'lib').mkdir()
    with pytest.raises(FileExistsError):
        run(tmp_path)
    assert (tmp_path / 'lib').exists()


@pytest.mark.parametrize('fail_at', ['static', 'goal'])
def test_failure_removes_partial_library(tmp_path, monkeypatch, fail_at):
    install_fakes(monkeypatch, fail_at)
    with pytest.raises(ValueError, match='boom'):
        run(tmp_path)
    assert not (tmp_path / 'lib').exists()


def test_map_package_hash_mismatch_and_unsafe_name(tmp_path):
    pkg = map_package(tmp_path / 'm')
    (pkg / 'world1_4x.gif').write_bytes(b'changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        bl.import_map_package(pkg, tmp_path / 'out')
    manifest = json.loads((pkg / 'manifest.json').read_text())
    manifest['files'] = {'../evil': 'x'}
    (pkg / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match='Unsafe'):
        bl.import_map_package(pkg, tmp_path / 'out2')


def test_map_package_zip_is_imported_and_stays_inside(tmp_path):
    pkg = map_package(tmp_path / 'm')
    archive = tmp_path / 'm.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        for f in pkg.iterdir():
            z.write(f, f.name)
        z.writestr('../evil', 'x')
    bl.import_map_package(archive, tmp_path / 'out')
    assert sorted(p.name for p in (tmp_path / 'out').iterdir()) == sorted(p.name for p in pkg.iterdir())
    assert not (tmp_path / 'evil').exists()


def test_export_verification_rejects_stale_manifest(tmp_path):
    Image.new('RGB', (2, 2)).save(tmp_path / 'scene.gif')
    Image.new('RGB', (2, 2)).save(tmp_path / 'static.png')
    manifest = {'recipe_sha256': 'r', 'size': [2, 2], 'ticks': 1, 'tick_ms': 10,
                'outputs': {'scene.gif': 'bad', 'static.png': sha(tmp_path / 'static.png')}}
    with pytest.raises(ValueError, match='differ'):
        ge.write_export_verification(tmp_path, manifest, {})
