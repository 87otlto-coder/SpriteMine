"""Per-asset loop settings for exported audio, kept as JSON so a UI can edit them later.

`derive(manifest)` builds one record per exported WAV from the audio catalog manifest. `merge` lays a user's
overrides over it and validates them. Neither touches the WAV files: a loop here is playback metadata.

Record fields (sample positions are per channel, at the manifest's sample rate):

    label     "captured" for every record produced here. The audio is a render of the original ROM sound engine
              through an emulator (GME). Nothing is "decoded" (no note or sequence data has been read from the ROM).
    loop      {enabled, start_sample, end_sample, source}; end_sample null = to the end of the file
    source    "apu-trace" (end_sample is the exact loop period in game frames from the APU register trace),
              "engine-loop-marker" (the file is one repeat found with native loop-segment markers, 2 ms resolution),
              "none" (one-shot or intro), or "user" (changed by an override)
    then      intro files only: the file that follows when this one ends
"""
from __future__ import annotations

import json

SCHEMA = 1
LABELS = ('raw', 'captured', 'decoded')
ROUNDING_SAMPLES = 2   # a file this many samples shorter than the exact period still counts as one period
EDITABLE = ('enabled', 'start_sample', 'end_sample')


def _trace_record(req: dict, trace: dict, rate: int, period_us: int, total: int | None) -> dict | None:
    """Loop facts for one music request from the APU trace summary, or None if there is none."""
    t = trace.get('loops', {}).get(req['name'])
    if not t:
        return None
    frames = t.get('period_frames')
    if frames is None:
        return {'confirmed': False, 'note': 'no exact loop found in the traced frames'}
    end = round(frames * period_us * rate / 1_000_000)
    rec = {'confirmed': True, 'period_frames': frames, 'start_frame': t['start_frame'], 'end_sample': end,
           'marker_ticks': (req.get('loop') or {}).get('inferred_game_ticks')}
    rec['agrees_with_markers'] = rec['marker_ticks'] == frames
    if total is not None and 0 < end - total <= ROUNDING_SAMPLES:
        rec['end_sample'] = total      # the file is a rounding step short of the exact period: use the whole file
        rec['clamped_from'] = end
    rec['fits_file'] = total is not None and rec['end_sample'] <= total
    return rec


def derive(manifest: dict, trace: dict | None = None, review: str | None = None) -> dict:
    """`trace` is the summary written by `python -m spritemine.apu_trace --all-music`. Where it confirms a loop,
    the loop length is set to the exact period in game frames (converted at the NSF play period), the loop source
    becomes "apu-trace", and the record carries a `trace` block with the frame counts. `review` is free text kept
    at the top level (an informal note, not per-asset)."""
    rate = manifest.get('sample_rate', 48000)
    assets = {}
    for req in manifest['requests']:
        looped = 'loop' in req
        for info in req.get('exports', []):
            name = info['file']
            is_loop = looped and name == f"{req['name']}_loop.wav"
            rec = {'request': req['name'], 'category': req['category'], 'label': 'captured',
                   'samples_per_channel': info.get('samples_per_channel'),
                   'loop': {'enabled': is_loop, 'start_sample': 0, 'end_sample': None,
                            'source': 'engine-loop-marker' if is_loop else 'none'}}
            if is_loop and trace:
                tr = _trace_record(req, trace, rate, trace.get('play_period_us', 16639), info.get('samples_per_channel'))
                if tr:
                    rec['trace'] = tr
                    if tr['confirmed'] and tr['fits_file']:
                        rec['loop'].update(end_sample=tr['end_sample'], source='apu-trace')
            if looped and name == f"{req['name']}_intro_and_first_cycle.wav":
                rec['then'] = f"{req['name']}_loop.wav"
            assets[name] = rec
        for info in req.get('stems', []):
            assets[info['file']] = {'request': req['name'], 'category': req['category'], 'label': 'captured',
                                    'samples_per_channel': info.get('samples_per_channel'), 'voice': info['voice'],
                                    'loop': {'enabled': True, 'start_sample': 0, 'end_sample': None,
                                             'source': 'engine-loop-marker'}}
            if trace and (tr := _trace_record(req, trace, rate, trace.get('play_period_us', 16639), info.get('samples_per_channel'))):
                assets[info['file']]['trace'] = tr
                if tr['confirmed'] and tr['fits_file']:
                    assets[info['file']]['loop'].update(end_sample=tr['end_sample'], source='apu-trace')
    out = {'schema': SCHEMA, 'sample_rate': rate, 'rom_sha256': manifest.get('rom_sha256'), 'assets': assets}
    if review:
        out['review'] = review
    return out


def merge(auto: dict, override: dict | None) -> dict:
    """Overrides: {"assets": {file: {"enabled":..,"start_sample":..,"end_sample":..}}}. Unknown files/keys refused."""
    out = json.loads(json.dumps(auto))
    if override is None:
        return out
    if override.get('schema') != SCHEMA:
        raise ValueError('Unsupported loop override schema')
    for file, change in override.get('assets', {}).items():
        if file not in out['assets']:
            raise ValueError(f'Override for unknown asset {file!r}')
        rec = out['assets'][file]
        for key, value in change.items():
            if key not in EDITABLE:
                raise ValueError(f'unknown loop setting {key!r}')
            rec['loop'][key] = value
        rec['loop']['source'] = 'user'
        lp, total = rec['loop'], rec['samples_per_channel']
        if not isinstance(lp['enabled'], bool):
            raise ValueError('enabled must be true or false')
        end = total if lp['end_sample'] is None else lp['end_sample']
        if end is None:
            continue  # length unknown (manifest lacks it): nothing to check against
        if total is None:
            total = end
        if not (isinstance(lp['start_sample'], int) and isinstance(end, int) and isinstance(total, int)
                and 0 <= lp['start_sample'] < end <= total):
            raise ValueError(f'Loop range for {file} must satisfy 0 <= start < end <= {total}')
    return out


def main():
    import argparse
    from pathlib import Path
    p = argparse.ArgumentParser(description='Write audio_loops.json for an audio catalog directory.')
    p.add_argument('catalog_dir', type=Path)
    p.add_argument('--override', type=Path, help='optional user override JSON')
    p.add_argument('--trace', type=Path, help='APU trace summary from spritemine.apu_trace --all-music')
    p.add_argument('--review', help='informal review note stored at the top level')
    args = p.parse_args()
    manifest = json.loads((args.catalog_dir / 'manifest.json').read_text(encoding='utf-8'))
    ov = json.loads(args.override.read_text(encoding='utf-8')) if args.override else None
    trace = json.loads(args.trace.read_text(encoding='utf-8')) if args.trace else None
    out = merge(derive(manifest, trace, args.review), ov)
    (args.catalog_dir / 'audio_loops.json').write_text(json.dumps(out, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(f"{len(out['assets'])} assets, {sum(a['loop']['enabled'] for a in out['assets'].values())} looped")


if __name__ == '__main__':
    main()
