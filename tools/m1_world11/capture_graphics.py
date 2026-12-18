"""Acquire the legacy composition's CHR mapping and palette from a fresh ROM boot."""
from __future__ import annotations

import argparse
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'm4_levels'))
import native_check
from spritemine import inventory, refasm
from spritemine.rom import load_rom


def matches(rom, ppu):
    required = {0: 8, 1: 9, 2: 100, 3: 101, 5: 4, 7: 79}
    return len(ppu) == 0x3000 and all(ppu[i*1024:(i+1)*1024] == rom.chr[p*1024:(p+1)*1024]
                                     for i, p in required.items())


def capture(rom_path, levels, work, output, mesen, files):
    rom = load_rom(rom_path)
    if rom.metadata.rom_sha256 != inventory.ROM_SHA256:
        raise ValueError('Expected verified SMB3 USA PRG1')
    assembly = refasm.assemble(files)
    check = refasm.compare(assembly, rom.prg)
    if check['mismatched_bytes'] or check['unevaluated_bytes']:
        raise ValueError('Reference differs from ROM')
    labels = {**assembly.labels, **assembly.constants}
    level = next(json.loads(p.read_text('utf-8')) for p in levels.glob('world1/*.json')
                 if json.loads(p.read_text('utf-8'))['name'] == 'W101L')
    work.mkdir(parents=True, exist_ok=False)
    replay = work / 'replay.nes'
    replay.write_bytes(rom.image)
    settings = {'SM_LAYOUT': 0xA000 + level['prg_offset'] % 8192,
                'SM_OBJECTS': 0xC000 + level['object_lists'][0]['prg_offset'] - 6*8192,
                'SM_TILESET': level['tileset'], 'SM_WORLD': 0,
                'SM_HOOK': labels['PRG030_893F'], 'SM_LOADER': labels['LevelLoad_ByTileset'],
                'SM_RANDOM': labels['RandomN'], 'SM_PSWITCH': labels['Level_PSwitchCnt'],
                'SM_RASTER': labels['Raster_Effect'], 'SM_SPEED': 3, 'SM_EVERY': 90,
                'SM_PATH': '24,368', 'SM_IDLE': 180, 'SM_GRAPHICS': 1}
    samples = work / 'samples'
    native_check.capture(mesen, replay, samples, settings)
    for ppu in sorted(samples.glob('*-start-ppu.bin')):
        palette = ppu.with_name(ppu.name.replace('-ppu.bin', '-palette.bin'))
        if matches(rom, ppu.read_bytes()) and palette.is_file() and len(palette.read_bytes()) == 32:
            output.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as z:
                z.write(ppu, ppu.name)
                z.write(palette, palette.name)
            print(f'Captured fresh World 1-1 graphics: {ppu.name}')
            return
    raise ValueError('No fresh frame matched the legacy World 1-1 CHR mappings')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('rom', 'levels', 'work', 'output', 'mesen'):
        p.add_argument(name, type=Path)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--reference-dir', type=Path)
    source.add_argument('--fetch-reference', action='store_true')
    a = p.parse_args()
    files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
    capture(a.rom, a.levels, a.work, a.output, a.mesen, files)


if __name__ == '__main__':
    main()
