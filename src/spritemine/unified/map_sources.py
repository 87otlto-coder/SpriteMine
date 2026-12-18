"""Import existing, user-supplied map render packages into a unified catalogue."""
from __future__ import annotations
import hashlib
import io
import json
from pathlib import Path, PureWindowsPath
import zipfile
from PIL import Image


def parse_sources(values):
    result = {}
    for value in values:
        world, sep, source = value.partition('=')
        if not sep or world not in tuple(str(n) for n in range(1, 9)) or not source:
            raise ValueError('Map source must be WORLD=PATH (world 1–8)')
        if int(world) in result:
            raise ValueError(f'Duplicate map source for world {world}')
        result[int(world)] = Path(source)
    return result


def ingest(b, world: int, source: Path) -> dict:
    if world not in range(1, 9):
        raise ValueError('Invalid world number')
    source = Path(source)
    if any(e['id'].startswith('map:') and f'world {world}' in e.get('tags', []) for e in b.entries):
        raise ValueError(f'World {world} already has an imported map package')

    def safe_name(name):
        if (not isinstance(name, str) or name in ('', '.', '..')
                or PureWindowsPath(name).name != name or PureWindowsPath(name).is_reserved()
                or name.endswith(('.', ' ')) or any(c in name for c in ':<>"/\\|?*')
                or any(ord(c) < 32 for c in name)):
            raise ValueError(f'Unsafe map package filename: {name!r}')
        return name

    def load(read):
        manifest_bytes = read('manifest.json')
        manifest = json.loads(manifest_bytes)
        if not isinstance(manifest, dict):
            raise ValueError('Map package manifest must be an object')
        if manifest.get('rom_sha256') != b.rom_sha256:
            raise ValueError('Map package is missing the expected ROM hash or belongs to a different ROM')
        if 'world' in manifest and manifest['world'] != world:
            raise ValueError('Map package world does not match requested world')
        if not isinstance(manifest.get('files'), dict) or not manifest['files']:
            raise ValueError('Map package needs at least one hash-verified file')
        assets = []
        names = {'manifest.json'}
        for name, expected in sorted(manifest['files'].items()):
            safe_name(name)
            if name.casefold() in names:
                raise ValueError(f'Duplicate map package filename: {name}')
            names.add(name.casefold())
            data = read(name)
            if hashlib.sha256(data).hexdigest() != expected:
                raise ValueError(f'Map package hash mismatch: {name}')
            with Image.open(io.BytesIO(data)) as im:
                if im.format not in ('PNG', 'GIF'):
                    raise ValueError(f'Unsupported map image: {name}')
                dimensions, frames = list(im.size), getattr(im, 'n_frames', 1)
                im.verify()
            with Image.open(io.BytesIO(data)) as im:
                for frame in range(frames):
                    im.seek(frame)
                    im.load()
            assets.append((name, data, dimensions, frames))
        return manifest_bytes, manifest, assets

    if source.is_dir():
        def read(name):
            file = (source / safe_name(name)).resolve()
            if not file.is_relative_to(source.resolve()):
                raise ValueError('Map source path escapes package')
            return file.read_bytes()
        raw, manifest, assets = load(read)
    else:
        try:
            with zipfile.ZipFile(source) as z:
                if len(z.namelist()) != len(set(z.namelist())):
                    raise ValueError('Duplicate map archive names')
                raw, manifest, assets = load(lambda name: z.read(safe_name(name)))
        except (zipfile.BadZipFile, KeyError) as exc:
            raise ValueError(f'Invalid or incomplete map ZIP: {source}') from exc
    prefix = f'graphics/maps/world{world}'
    detail = b.write(raw, prefix + '/manifest.json')
    b.detail_files.append({'what': f'Provided world {world} map manifest', **detail})
    for name, data, dimensions, frames in assets:
        f = b.write(data, prefix + '/' + name)
        b.add(f'map:world{world}:{name}', 'graphics', 'animation' if frames > 1 else 'graphic',
              f'World {world} - {name}', 'rendered', [f], tags=['map', f'world {world}', 'provided package'],
              provenance={'stage': 'graphics-library', 'source_file': name, 'stage_provenance': manifest,
                          'world_assignment': 'explicit import argument'},
              meta={'world': world, 'dimensions': dimensions, 'frames': frames})
    return {'stage': 'provided-map-package', 'world': world, 'entries': len(assets)}
