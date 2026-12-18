import hashlib
import json
import zipfile

import pytest
from PIL import Image
from spritemine.unified.catalog import Builder
from spritemine.unified.map_sources import ingest, parse_sources
from spritemine.unified.quality import audit, repeated_clips, seam_metrics


def steps(*tokens, state='normal'):
    return [{'pose': p, 'frames': n, 'object_state': state} for p, n in tokens]


def test_exact_cycles_are_candidates():
    capture = steps((7, 1), *((0, 2), (1, 3))*4, (9, 1))
    result = repeated_clips(capture)
    assert result == [{'state': 'normal', 'start_frame': 1, 'period_frames': 5, 'repeats': 4,
                       'steps': [{'pose': 0, 'frames': 2}, {'pose': 1, 'frames': 3}]}]


def test_no_cross_state_or_static_cycle():
    assert not repeated_clips(steps(*((0, 1), (1, 1))*2) + steps((0, 1), (1, 1), state='hit'))
    assert not repeated_clips(steps(*[(0, 2)]*9))


def test_pixel_boundary_outlier(tmp_path):
    frames = [Image.new('RGB', (8, 8), color) for color in ('black','black','black')]
    frames[1].putpixel((1, 1), (255, 0, 0))
    frames[2].putpixel((1, 1), (255, 0, 0))
    frames[2].putpixel((2, 2), (255, 0, 0))
    path = tmp_path / 'synthetic.gif'
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=40, loop=0)
    result = seam_metrics(path)
    assert result['boundary_changed_fraction'] == 2 / 64
    assert result['boundary_exceeds_all_internal_changes']


def test_multi_map_sources_with_same_file_name(tmp_path):
    b = Builder(tmp_path / 'library', rom_sha256='a'*64)
    package = tmp_path / 'source'
    package.mkdir()
    im = package / 'map.png'
    Image.new('RGB', (8, 8), 'blue').save(im)
    raw = im.read_bytes()
    (package / 'manifest.json').write_text(json.dumps({'rom_sha256':'a'*64,'files':{'map.png':hashlib.sha256(raw).hexdigest()}}))
    archive = tmp_path / 'source.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        for p in package.iterdir(): z.write(p, p.name)
    ingest(b, 2, package)
    ingest(b, 3, archive)
    assert [e['id'] for e in b.entries] == ['map:world2:map.png','map:world3:map.png']
    assert b.entries[1]['meta']['world'] == 3
    with pytest.raises(ValueError, match='already'):
        ingest(b, 2, package)
    with pytest.raises(ValueError, match='Duplicate'):
        parse_sources(['2=abc','2=def'])
    b.finish({'missing':[]})


@pytest.mark.parametrize('name', ['../map.png', 'CON.png', 'manifest.json', 'map.png.'])
def test_unsafe_map_package_names_are_rejected_before_writes(tmp_path, name):
    b = Builder(tmp_path / 'library', rom_sha256='a'*64)
    package = tmp_path / 'source.zip'
    manifest = {'rom_sha256': 'a'*64, 'files': {name: 'b'*64}}
    with zipfile.ZipFile(package, 'w') as z:
        z.writestr('manifest.json', json.dumps(manifest))
    with pytest.raises(ValueError, match='map package filename'):
        ingest(b, 2, package)
    assert not list(b.out.iterdir())


def test_audit_distinguishes_cuts_and_misalignment(tmp_path):
    (tmp_path / 'catalog.json').write_text(json.dumps({'entries': []}))
    panoramas = {
        'cut': {'loop_frames': 12, 'entries': {'a': {'mode': 'cut', 'length': 12}}},
        'misaligned': {'loop_frames': 12, 'entries': {'b': {'mode': 'loop', 'length': 5}}},
        'aligned': {'loop_frames': 12, 'entries': {'c': {'mode': 'loop', 'length': 4}}},
    }
    (tmp_path / 'loops.json').write_text(json.dumps({'panoramas': panoramas}))
    result = audit(tmp_path)
    assert result['panoramas_with_loop_metadata'] == 3
    assert result['panorama_loop_risks'] == [
        {'level': 'cut', 'unverified_cut_tracks': ['a'], 'misaligned_measured_tracks': []},
        {'level': 'misaligned', 'unverified_cut_tracks': [], 'misaligned_measured_tracks': ['b']},
    ]


def test_audit_reports_invalid_creative_phase(tmp_path):
    (tmp_path / 'catalog.json').write_text(json.dumps({'entries': []}))
    base = {'mode': 'creative', 'loop_frames': 16, 'background_period': 8,
            'export_step': 4, 'entries': {}}
    (tmp_path / 'loops.json').write_text(json.dumps({'panoramas': {
        'good': {**base, 'scene_phase': 4}, 'bad': {**base, 'scene_phase': 3}}}))
    result = audit(tmp_path)
    assert result['creative_loop_closure'][0]['clock_closure']
    assert not result['creative_loop_closure'][1]['clock_closure']
