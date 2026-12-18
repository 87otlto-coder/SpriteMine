import importlib.util
import json
from pathlib import Path

from PIL import Image


def load_validator():
    path = Path(__file__).resolve().parents[1] / 'tools/m5_objects/validate_creative.py'
    spec = importlib.util.spec_from_file_location('creative_validation', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_creative_validation_checks_export_and_closure(tmp_path):
    validator = load_validator()
    output, reports = tmp_path / 'output', tmp_path / 'reports'
    (output / 'level').mkdir(parents=True)
    (reports / 'level').mkdir(parents=True)
    recipe = {'schema': 2, 'mode': 'creative', 'level': 'level', 'loop_frames': 4, 'export_step': 4,
              'scene_phase': 0, 'background_period': 4, 'entries': {}}
    report = {'closure': {'actor_states_equal_at_wrap': True, 'rendered_pixels_equal_at_wrap': True},
              'entries_with_an_instance': 0, 'decoded_entries': 0}
    (reports / 'level' / 'level_loops.json').write_text(json.dumps(recipe))
    (reports / 'level' / 'asset_enemies.json').write_text(json.dumps(report))
    Image.new('RGB', (2, 2), 'red').save(output / 'level' / 'level_enemies_panorama.gif', duration=70, loop=0)
    result = validator.validate(output, reports, ['level', 'missing'])
    assert result['expected'] == 2 and result['verified'] == 1
    assert result['seam_outliers'] == 0
