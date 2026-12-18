"""Verify every Creative Loop recipe and actual GIF against the batch inventory."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

from spritemine import creative_loop, sprite_capture
from spritemine.unified.quality import seam_metrics


def check_level(output: Path, reports: Path, level: str) -> dict:
    recipe = json.loads((reports / level / f'{level}_loops.json').read_text('utf-8'))
    summary = json.loads((reports / level / 'asset_enemies.json').read_text('utf-8'))
    if recipe.get('schema') != 2 or recipe.get('mode') != 'creative' or recipe.get('level') != level:
        raise ValueError('Expected schema-2 Creative Loop recipe for this level')
    actors = list(recipe['entries'].values())
    duration, step, phase = (recipe[k] for k in ('loop_frames', 'export_step', 'scene_phase'))
    creative_loop.scene_period(actors, recipe['background_period'], step, duration)
    if not 0 <= phase < duration or phase % step:
        raise ValueError('Invalid export phase')
    if not all(creative_loop.actor_state(actor, phase) == creative_loop.actor_state(actor, phase+duration)
               for actor in actors):
        raise ValueError('Actor clocks fail closure')
    if summary.get('closure') != {'actor_states_equal_at_wrap': True, 'rendered_pixels_equal_at_wrap': True}:
        raise ValueError('Missing renderer closure evidence')
    if len(actors) != summary['entries_with_an_instance']:
        raise ValueError('Recipe actor count differs from source instances')
    if any(not actor.get('source', '').startswith('authored ') for actor in actors):
        raise ValueError('Missing authored actor provenance')
    gif = output / level / f'{level}_enemies_panorama.gif'
    with Image.open(gif) as im:
        if im.format != 'GIF' or im.info.get('loop') != 0:
            raise ValueError('Export is not an infinitely repeating GIF')
        elapsed = 0
        for i in range(im.n_frames):
            im.seek(i)
            im.load()
            elapsed += im.info.get('duration', 0)
        expected = round(duration*1000/sprite_capture.FRAME_RATE)
        if abs(elapsed-expected) > 10:
            raise ValueError(f'GIF duration {elapsed}ms differs from scene duration {expected}ms')
    return {'level': level, 'actors': len(actors), 'decoded_entries': summary['decoded_entries'],
            'not_spawned': summary['decoded_entries'] - len(actors),
            'patrols': sum(a['motion']['kind'] == 'patrol' for a in actors),
            'respawns': sum(a['lifecycle'].get('respawn', False) for a in actors), 'scene_ticks': duration,
            'scene_phase': phase, 'duration_ms': elapsed, 'closure': True, 'seam': seam_metrics(gif)}


def validate(output: Path, reports: Path, expected: list[str]) -> dict:
    rows = []
    for level in sorted(expected):
        try:
            rows.append(check_level(output, reports, level))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            rows.append({'level': level, 'closure': False, 'error': str(exc)})
    return {'expected': len(expected), 'verified': sum(r['closure'] for r in rows),
            'seam_outliers': sum(r.get('seam', {}).get('boundary_exceeds_all_internal_changes', False) for r in rows),
            'actors': sum(r.get('actors', 0) for r in rows),
            'decoded_entries': sum(r.get('decoded_entries', 0) for r in rows),
            'not_spawned': sum(r.get('not_spawned', 0) for r in rows), 'levels': rows}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('output', 'reports', 'expected_catalog', 'result'):
        p.add_argument(name, type=Path)
    a = p.parse_args()
    catalogue = json.loads(a.expected_catalog.read_text('utf-8'))
    expected = sorted({e['meta']['level'] for e in catalogue['entries'] if e['kind'] == 'panorama'})
    report = validate(a.output, a.reports, expected)
    a.result.write_text(json.dumps(report, indent=2) + '\n', 'utf-8')
    print({k: v for k, v in report.items() if k != 'levels'})
    return int(report['verified'] != report['expected'] or report['seam_outliers'] != 0)


if __name__ == '__main__':
    raise SystemExit(main())
