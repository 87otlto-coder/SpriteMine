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


def publish(work, result, products, digest):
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
    builder.finish(dict(game='smb1', coverage_note='Staged poses and static terrain. Audio excluded.'))
    index = result / 'index.html'
    index.write_text(index.read_text('utf8').replace('SMB3 library','SMB1 library').replace(
        'Super Mario Bros. 3 (US PRG1)', 'Super Mario Bros.'), encoding='utf8')
    problems = verify(result)['problems']
    if problems:
        raise ValueError(problems[0])
