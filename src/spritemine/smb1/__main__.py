"""Private, offline extraction. Workers run in fresh interpreters to isolate capture state."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from ..rom import load_rom
from . import ROM_SHA, RGB_SHA
from .library import publish

HERE = Path(__file__).resolve().parent


def read_image(path):
    rom = load_rom(path)
    if rom.metadata.rom_sha256 != ROM_SHA:
        raise ValueError('Unsupported SMB1 image or revision')
    return rom.image


def extract(source, out, palette, mesen=None):
    image = read_image(source)
    if hashlib.sha256(palette.read_bytes()).hexdigest() != RGB_SHA:
        raise ValueError('Expected Mesen CE 2.2.1 default 2C02 RGB24 profile')
    if mesen and not mesen.is_file():
        raise FileNotFoundError(mesen)
    if out.exists():
        raise FileExistsError(f'Choose a new output directory: {out}')
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        work = Path(tmp).resolve()
        for sub in ('actors', 'Characters', 'Environments'):
            (work / sub).mkdir()
        (work / 'actors/source.nes').write_bytes(image)
        env = dict(os.environ, SMB_WORK=str(work), SMB_NAME=source.name,
                   SMB_PALETTE=str(palette.resolve()), SMB_MESEN=str(mesen.resolve()) if mesen else '')
        steps = ['inventory.py']
        products = ['inventory.json', 'SMB1.html']
        if mesen:
            steps += ['record.py', 'publish.py', 'environments/batch.py',
                      'environments/atlas.py', 'environments/verify.py']
            products += ['Characters/SMB1-Character-Archive.html',
                         'Environments/SMB1-Environment-Archive.html']
        for step in steps:
            print('Running', step, flush=True)
            subprocess.run([sys.executable, '-E', '-B', str(HERE / step)],
                           env=env, cwd=HERE, check=True)
        result = work / 'result'
        if mesen:
            publish(work, result, products, ROM_SHA)
        else:
            result.mkdir()
            for name in products:
                shutil.copyfile(work / name, result / name)
        result.rename(out.resolve())


def main(argv=None):
    parser = argparse.ArgumentParser(prog='spritemine smb1')
    parser.add_argument('rom', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--palette', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--mesen', type=Path)
    mode.add_argument('--inventory-only', action='store_true')
    args = parser.parse_args(argv)
    try:
        extract(args.rom, args.out, args.palette, args.mesen)
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    sys.exit(main())
