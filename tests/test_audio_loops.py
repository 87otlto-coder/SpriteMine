import pytest
from spritemine import audio_loops as L

M = {'sample_rate': 48000, 'rom_sha256': 'x', 'requests': [
    {'name': 'overworld', 'category': 'music', 'loop': {}, 'exports': [
        {'file': 'overworld_loop.wav', 'samples_per_channel': 1000},
        {'file': 'overworld_intro_and_first_cycle.wav', 'samples_per_channel': 500}],
     'stems': [{'file': 'overworld_solo_pulse_1.wav', 'voice': 'pulse_1', 'samples_per_channel': 1000}]},
    {'name': 'coin', 'category': 'effect', 'exports': [{'file': 'coin_isolated.wav', 'samples_per_channel': 100}]}]}


def test_derive():
    a = L.derive(M)['assets']
    assert a['overworld_loop.wav']['loop']['enabled'] and a['overworld_loop.wav']['loop']['source'] == 'engine-loop-marker'
    assert not a['coin_isolated.wav']['loop']['enabled']
    assert a['overworld_intro_and_first_cycle.wav']['then'] == 'overworld_loop.wav'
    assert a['overworld_solo_pulse_1.wav']['voice'] == 'pulse_1'
    assert all(r['label'] == 'captured' for r in a.values())


def test_merge_and_validation():
    auto = L.derive(M)
    m = L.merge(auto, {'schema': 1, 'assets': {'overworld_loop.wav': {'start_sample': 10, 'end_sample': 900}}})
    assert m['assets']['overworld_loop.wav']['loop']['source'] == 'user'
    assert auto['assets']['overworld_loop.wav']['loop']['start_sample'] == 0
    for bad in ({'start_sample': 900, 'end_sample': 10}, {'end_sample': 5000}, {'bogus': 1}, {'enabled': 'yes'}):
        with pytest.raises(ValueError): L.merge(auto, {'schema': 1, 'assets': {'overworld_loop.wav': bad}})
    with pytest.raises(ValueError): L.merge(auto, {'schema': 1, 'assets': {'nope.wav': {}}})
    with pytest.raises(ValueError): L.merge(auto, {'schema': 2})


def test_cli(tmp_path):
    import json, subprocess, sys
    (tmp_path / 'manifest.json').write_text(json.dumps(M))
    r = subprocess.run([sys.executable, '-m', 'spritemine.audio_loops', str(tmp_path)], capture_output=True, text=True,
                       env={'PYTHONPATH': 'src', 'PATH': ''})
    assert r.returncode == 0, r.stderr
    assert '4 assets, 2 looped' in r.stdout
    assert json.loads((tmp_path / 'audio_loops.json').read_text())['schema'] == 1


def test_selfcheck_reports_missing_rom(tmp_path):
    import subprocess, sys, json
    r = subprocess.run([sys.executable, '-m', 'spritemine.audio_selfcheck', str(tmp_path / 'no.zip')],
                       capture_output=True, text=True, env={'PYTHONPATH': 'src', 'PATH': ''})
    assert r.returncode == 1 and json.loads(r.stdout)['passed'] is False
