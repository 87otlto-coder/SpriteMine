"""Publish checked SMB1 captures through the standard SpriteMine library builder."""
import base64
import io
import json

from PIL import Image

from ..unified.catalog import Builder, verify


def animation(strip, clip):
    """APNG preview. The timing recipe retains the original integer tick counts."""
    frames, durations = [], []
    elapsed = 0
    w = clip['w']
    for cell, ticks in clip['seq']:
        frames.append(strip.crop((cell*w, 0, (cell+1)*w, clip['h'])))
        durations.append(round((elapsed+ticks)*1000/60) - round(elapsed*1000/60))
        elapsed += ticks
    data = io.BytesIO()
    frames[0].save(data, 'PNG', save_all=True, append_images=frames[1:],
                   duration=durations, loop=0 if clip['kind'] == 'Loop' else 1)
    return data.getvalue()


def publish(work, result, products, digest, audio=None):
    builder = Builder(result, rom_sha256=digest)
    for name in products:
        builder.keep_detail(work / name, name, 'SMB1 archive')
    actors = json.loads((work / 'actors/archive.json').read_text('utf8'))
    atlas = json.loads((work / 'Environments/atlas.json').read_text('utf8'))
    builder.check_rom(actors['rom'], 'Characters')
    builder.check_rom(atlas['rom'], 'Environments')
    for i, clip in enumerate(actors['clips']):
        prefix = f'sprites/animations/{i:03}'
        raw = base64.b64decode(clip.pop('png'), validate=True)
        files = []
        if len(clip['seq']) > 1:
            with Image.open(io.BytesIO(raw)) as strip:
                files.append(builder.write(animation(strip, clip), prefix+'.apng'))
        files.append(builder.write(raw, prefix+'.png'))
        run = actors['runs'][clip['src']]
        recipe = dict(clip, capture=run, format=actors['format'])
        files.append(builder.write(json.dumps(recipe).encode(), f'sprites/timing/{i:03}.json'))
        builder.add(f'sprite:smb1:{i:03}', 'sprites', 'pose' if clip['kind']=='Pose' else 'animation',
                    clip['actor']+' / '+clip['action'], 'captured', files,
                    tags=[clip['group'], clip['kind'], 'staged' if clip['staged'] else 'controller'],
                    provenance=dict(stage='sprites', source_file=products[2], capture=clip['src'],
                                    first_tick=clip['a'], last_tick=clip['b']),
                    meta=dict(object_id=run['enemy'], actor=clip['actor'], staged=clip['staged']))
    for row in atlas['rows']:
        key = f"{row['stage']}-{row['area']}-{row['page']}"
        raw = base64.b64decode(atlas['assets'][row['key']], validate=True)
        file = builder.write(raw, f'levels/{key}.png')
        builder.add('level:smb1:'+key, 'levels', 'panorama', row['stage']+' / '+row['label'],
                    'composed', [file], tags=[row['kind'], 'World '+row['stage'][0]],
                    provenance=dict(stage='panoramas', source_file=products[3],
                                    route_offset=row['offset'], palette=atlas['palette']),
                    meta=dict(row, level=row['stage'], playback_mode='static'))
    if audio is not None:
        from .audio import add_audio
        add_audio(builder, audio)
    finish(builder)


def finish(builder):
    result = builder.out
    note = 'Staged poses and static terrain.'
    if any(e['section'] == 'audio' for e in builder.entries):
        note += ' Includes isolated audio requests.'
    builder.finish(dict(game='smb1', coverage_note=note))
    index = result / 'index.html'
    index.write_text(index.read_text('utf8').replace('SMB3 library','SMB1 library').replace(
        'Super Mario Bros. 3 (US PRG1)', 'Super Mario Bros.'), encoding='utf8')
    problems = verify(result)['problems']
    if problems:
        raise ValueError(problems[0])


def upgrade(image, legacy, output, gme):
    """Build a new library without changing the verified visual cache."""
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from ..workbench_model import Library
    from . import ROM_SHA
    from .audio import add_audio, capture

    if output.exists():
        raise FileExistsError(output)
    print('Verifying existing SMB1 visual library', flush=True)
    library = Library(legacy)
    if (library.rom_sha256 != ROM_SHA or len(library.entries) != 237
            or sum(e['section'] == 'sprites' for e in library.entries.values()) != 177
            or sum(e['section'] == 'levels' for e in library.entries.values()) != 60):
        raise ValueError('Expected an SMB1 library with 177 character and 60 environment entries')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        builder = Builder(Path(tmp) / 'result', rom_sha256=ROM_SHA)

        def copy(record):
            path = record['path']
            return builder.copy(library.path(path), path, expect_sha256=record['sha256'])

        for detail in library.catalog['detail_files']:
            builder.detail_files.append(dict(what=detail['what'], **copy(detail)))
        for e in library.entries.values():
            builder.add(e['id'], e['section'], e['kind'], e['name'], e['label'],
                        [copy(f) for f in e['files']], tags=e['tags'],
                        provenance=e['provenance'], meta=e['meta'])
        add_audio(builder, capture(image, gme))
        finish(builder)
        builder.out.rename(output.resolve())
