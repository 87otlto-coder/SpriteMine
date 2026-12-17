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


TRACE = {'schema': 1, 'play_period_us': 16639, 'loops': {'overworld': {'start_frame': 5, 'period_frames': 1, 'cycles_observed': 3}}}


def _manifest(samples, ticks):
    import copy
    m = copy.deepcopy(M)
    m['requests'][0]['loop'] = {'inferred_game_ticks': ticks}
    m['requests'][0]['exports'][0]['samples_per_channel'] = samples
    m['requests'][0]['stems'][0]['samples_per_channel'] = samples
    return m


def test_trace_sets_exact_loop_and_provenance():
    # 3072 frames at 16639 us and 48 kHz = 2,453,... samples; the file is one marker tick longer (3073)
    trace = {'play_period_us': 16639, 'loops': {'overworld': {'start_frame': 2221, 'period_frames': 3072, 'cycles_observed': 2}}}
    end = round(3072 * 16639 * 48000 / 1e6)
    a = L.derive(_manifest(end + 800, 3073), trace, 'informal note')
    rec = a['assets']['overworld_loop.wav']
    assert rec['loop']['end_sample'] == end and rec['loop']['source'] == 'apu-trace'
    assert rec['trace']['period_frames'] == 3072 and rec['trace']['marker_ticks'] == 3073
    assert rec['trace']['agrees_with_markers'] is False and rec['label'] == 'captured'
    assert a['assets']['overworld_solo_pulse_1.wav']['loop']['end_sample'] == end
    assert a['review'] == 'informal note'
    assert a['assets']['coin_isolated.wav']['loop']['source'] == 'none'
    assert 'trace' not in a['assets']['overworld_intro_and_first_cycle.wav']


def test_trace_not_used_when_longer_than_file_or_unconfirmed():
    trace = {'play_period_us': 16639, 'loops': {'overworld': {'start_frame': 2, 'period_frames': 3072}}}
    r = L.derive(_manifest(1000, 3072), trace)['assets']['overworld_loop.wav']
    assert r['loop']['source'] == 'engine-loop-marker' and r['loop']['end_sample'] is None and not r['trace']['fits_file']
    r = L.derive(_manifest(1000, 3072), {'loops': {'overworld': {'period_frames': None}}})['assets']['overworld_loop.wav']
    assert r['trace']['confirmed'] is False and r['loop']['source'] == 'engine-loop-marker'
    assert L.derive(_manifest(1000, 3072))['assets']['overworld_loop.wav'].get('trace') is None


def test_one_sample_short_file_is_clamped_not_dropped():
    end = round(144 * 16639 * 48000 / 1e6)
    trace = {'play_period_us': 16639, 'loops': {'overworld': {'start_frame': 2, 'period_frames': 144}}}
    r = L.derive(_manifest(end - 1, 144), trace)['assets']['overworld_loop.wav']
    assert r['loop']['source'] == 'apu-trace' and r['loop']['end_sample'] == end - 1 and r['trace']['clamped_from'] == end
    r = L.derive(_manifest(end - 50, 144), trace)['assets']['overworld_loop.wav']
    assert r['loop']['source'] == 'engine-loop-marker'
