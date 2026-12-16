"""Per-asset loop settings for exported audio, kept as JSON so a UI can edit them later.

`derive(manifest)` builds one record per exported WAV from the audio catalog manifest. `merge` lays a user's
overrides over it and validates them. Neither touches the WAV files: a loop here is playback metadata.

Record fields (sample positions are per channel, at the manifest's sample rate):

    label     "captured" for every record produced here. The audio is a render of the original ROM sound engine
              through an emulator (GME). Nothing is "decoded" (no note or sequence data has been read from the ROM).
    loop      {enabled, start_sample, end_sample, source}; end_sample null = to the end of the file
    source    "engine-loop-marker" (the file is exactly one repeat found with native loop-segment markers),
              "none" (one-shot or intro), or "user" (changed by an override)
    then      intro files only: the file that follows when this one ends
"""
from __future__ import annotations

import json

SCHEMA = 1
LABELS = ('raw', 'captured', 'decoded')
EDITABLE = ('enabled', 'start_sample', 'end_sample')


def derive(manifest: dict) -> dict:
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
            if looped and name == f"{req['name']}_intro_and_first_cycle.wav":
                rec['then'] = f"{req['name']}_loop.wav"
            assets[name] = rec
        for info in req.get('stems', []):
            assets[info['file']] = {'request': req['name'], 'category': req['category'], 'label': 'captured',
                                    'samples_per_channel': info.get('samples_per_channel'), 'voice': info['voice'],
                                    'loop': {'enabled': True, 'start_sample': 0, 'end_sample': None,
                                             'source': 'engine-loop-marker'}}
    return {'schema': SCHEMA, 'sample_rate': rate, 'rom_sha256': manifest.get('rom_sha256'), 'assets': assets}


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
    args = p.parse_args()
    manifest = json.loads((args.catalog_dir / 'manifest.json').read_text(encoding='utf-8'))
    ov = json.loads(args.override.read_text(encoding='utf-8')) if args.override else None
    out = merge(derive(manifest), ov)
    (args.catalog_dir / 'audio_loops.json').write_text(json.dumps(out, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    print(f"{len(out['assets'])} assets, {sum(a['loop']['enabled'] for a in out['assets'].values())} looped")


if __name__ == '__main__':
    main()
