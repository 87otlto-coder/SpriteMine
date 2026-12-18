from types import SimpleNamespace

import pytest
from PIL import Image

from spritemine import world_maps as maps
from spritemine.unified.catalog import Builder


def synthetic_prg():
    prg = bytearray(0x40000)
    for start, end in zip(maps.LAYOUTS, maps.LAYOUTS[1:]):
        for screen in range((end - start - 1) // 144):
            prg[start + screen * 144:start + (screen + 1) * 144] = bytes([screen + 1]) * 144
        prg[end - 1] = 0xFF
    prg[maps.PALETTE_SETS:maps.PALETTE_SETS + 2] = (0xA000).to_bytes(2, 'little')
    prg[maps.PALETTE_ROWS:maps.PALETTE_ROWS + 8] = bytes(range(8))
    prg[maps.ANIMATION_BANKS:maps.ANIMATION_BANKS + 4] = bytes([20, 112, 114, 116])
    prg[maps.ANIMATION_SPEEDS:maps.ANIMATION_SPEEDS + 32] = bytes(range(32))
    return prg


def test_screen_major_data_forms_a_wide_grid():
    prg = synthetic_prg()
    layout = maps.decode_map(prg, 3)
    assert layout['screens'] == 3
    assert layout['metatile_ids'] == [[1]*16 + [2]*16 + [3]*16] * 9
    assert layout['ticks_per_state'] == [9, 10, 11, 12]
    assert layout['variants'] == {'bridges-down': [0, 1], 'bridges-up': [2, 3]}
    assert layout['prg_offsets']['palette'] == 27*8192 + 32


def test_animation_exceptions_and_background_size():
    prg = synthetic_prg()
    assert maps.decode_map(prg, 5)['variants'] == {'default': [0]}
    assert maps.decode_map(prg, 8)['variants'] == {'default': [0, 1, 2, 3], 'final-camera': [0]}
    rom = SimpleNamespace(prg=prg, chr=bytes(128 * 1024))
    image = maps.render_map(rom, maps.decode_map(prg, 8), 0, maps.approximate_profile())
    assert image.size == (1024, 144)
    assert len(maps.approximate_profile()) == 64


def test_bad_layout_and_wrong_world_refused():
    prg = synthetic_prg()
    prg[maps.LAYOUTS[1] - 1] = 0
    with pytest.raises(ValueError, match='Invalid world 1'):
        maps.decode_map(prg, 1)
    with pytest.raises(ValueError, match='world from 1 through 8'):
        maps.decode_map(prg, 9)


def test_world1_historical_exports_preserve_formats_and_ids(tmp_path):
    b = Builder(tmp_path / 'library', rom_sha256='a'*64)
    images = [Image.new('RGB', (2, 3), color) for color in ('red', 'blue', 'green', 'yellow')]
    provenance = {'stage': 'graphics-library', 'source_file': 'ROM PRG/CHR'}
    maps.ingest_world1_exports(b, images, [300]*4, provenance, ['world 1'])
    assert len(b.entries) == 6
    maps.ingest_world1_exports(b, images, [300]*4, provenance, ['world 1'])
    assert len(b.entries) == 6
    gif = next(e for e in b.entries if e['id'] == 'map:world1_4x.gif')
    with Image.open(b.out / gif['files'][0]['path']) as im:
        assert im.n_frames == 4 and im.size == (8, 12)
    b.finish()
