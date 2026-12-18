"""Adapter from the per-actor source captures to authored world-space clocks."""
from __future__ import annotations

from types import SimpleNamespace

from spritemine import creative_loop as cl
from spritemine.terrain_motion import Terrain
import world11_playback as pb


ATTR_LABELS = ('Tile_Attributes_TS0', 'Tile_Attributes_TS1', 'Tile_Attributes_TS2', 'Tile_Attributes_TS3',
               'Tile_Attributes_TS4_TS12', 'Tile_Attributes_TS5_TS11_TS13', 'Tile_Attributes_TS6_TS7_TS8',
               'Tile_Attributes_TS6_TS7_TS8', 'Tile_Attributes_TS6_TS7_TS8', 'Tile_Attributes_TS9',
               'Tile_Attributes_TS10', 'Tile_Attributes_TS5_TS11_TS13', 'Tile_Attributes_TS4_TS12',
               'Tile_Attributes_TS5_TS11_TS13', 'Tile_Attributes_TS14', None, None, None, 'Tile_Attributes_TS18')


def terrain_model(grid, tileset, prg, labels):
    label = ATTR_LABELS[tileset]
    if not label:
        return None
    table = labels[label]
    thresholds = prg[table:table + 4]
    # Conservatively treat top-solid cells as whole rectangles. Sloped and
    # one-way surfaces are not traversed as native geometry by this engine.
    return Terrain((16, 16), (0, 0), frozenset((x, y) for y, row in enumerate(grid)
                   for x, tile in enumerate(row) if tile >= thresholds[tile >> 6]))


def is_walker(name):
    return (any(kind in name for kind in ('GOOMBA', 'KOOPA', 'TROOPA', 'DRYBONES', 'BUZZY', 'SPINY'))
            and not any(kind in name for kind in ('FLY', 'PARA', 'WING', 'FIRE', 'EGG')))


def interesting_window(frames, length, first):
    """Select a contiguous clip with travel and distinct source sprite patterns."""
    last = max(first, len(frames) - length)
    signatures = [tuple((f['oam'][4*k+1], f['oam'][4*k+2]) for k in range(64)
                        if f['oam'][4*k] < 0xEF) for f in frames]
    def score(i):
        clip = frames[i:i+length]
        xs, ys = [f['x'] for f in clip], [f['y'] for f in clip]
        jumps = sum(abs(a['x']-b['x']) + abs(a['y']-b['y']) > 16 for a,b in zip(clip, clip[1:]))
        return -jumps, max(xs)-min(xs)+max(ys)-min(ys), len(set(signatures[i:i+length]))
    start = max(range(first, last+1), key=score)
    return list(range(start, min(start+length, len(frames))))


def default_actor(inst, name, terrain):
    frames = inst['frames']
    visible = [i for i, f in enumerate(frames) if any(f['oam'][4*k] < 0xEF for k in range(64))]
    inside = [i for i in visible if all(8 <= frames[i]['oam'][4*k+3] <= 240
              for k in range(64) if frames[i]['oam'][4*k] < 0xEF)]
    visible = inside or visible
    first = visible[0] if visible else 0
    origin = (frames[first]['x'], frames[first]['y'])
    period = 64
    bounds = (2, 0, 12, 16)
    direction = -1
    route = None
    if terrain is not None and is_walker(name or ''):
        for at in visible[:96]:
            origin = (frames[at]['x'], frames[at]['y'])
            for direction in (-1, 1):
                try:
                    candidate = cl.patrol(terrain, origin, bounds, period, 24, direction)
                except ValueError:
                    continue
                if any(offset[0] for offset in candidate):
                    route, first = candidate, at
                    break
            if route is not None:
                break
    if route is not None:
        indexes = cl.palindrome(list(range(first, min(first + 9, len(frames)))))
        delta = frames[min(first + 8, len(frames) - 1)]['x'] - frames[first]['x']
        source_direction = 1 if delta > 0 else -1
        motion = {'kind': 'patrol', 'offsets': route, 'bounds': bounds,
                  'source_direction': source_direction, 'phase': 0}
        animation = {'frames': cl.sample_track(indexes, 16), 'phase': inst['entry'] % 16}
        life = {'active_ticks': period, 'hidden_ticks': 0, 'puff_ticks': 0, 'respawn': False}
    else:
        # A reversible authored path/pose sequence closes even when a source
        # capture never provides a complete native cycle.
        respawn = inst['removed_by_game']
        plant = 'PIRANHA' in (name or '') or 'VENUSFIRETRAP' in (name or '')
        card = 'ENDLEVELCARD' in (name or '') and len(frames) >= 54
        if plant and not respawn:
            period = 128
        if card:
            # EndLevelCard_Untouched rotates three symbols at eight ticks each.
            # The 24 captured ticks are authored to fit the 32-tick clock.
            period = 32
            indexes = list(range(30, 54))
        elif respawn:
            indexes = list(range(first, min(first + 33, len(frames))))
        else:
            indexes = interesting_window(frames, period//2+1, first)
            indexes = cl.palindrome(indexes)
        origin = (frames[indexes[0]]['x'], frames[indexes[0]]['y'])
        active = 48 if respawn else period
        indexes = cl.sample_track(indexes, active)
        if respawn:
            indexes += [indexes[-1]] * (period - active)
        kind = 'source-path-respawn' if respawn else 'source-card-cycle' if card else 'source-path-reverse'
        motion = {'kind': kind,
                  'offsets': [[frames[i]['x'] - origin[0], frames[i]['y'] - origin[1]] for i in indexes], 'phase': 0}
        animation = {'frames': indexes, 'phase': 0}
        life = {'active_ticks': active, 'hidden_ticks': 0, 'puff_ticks': 8 if respawn else 0,
                'respawn': respawn, 'puff_offset': [8, 8]}
    return {'object': name, 'origin': list(origin), 'phase': inst['entry'] * 7 % period,
            'motion': motion, 'animation': animation, 'lifecycle': life,
            'source': 'authored motion, timing, direction and lifecycle; pose art from source game routines and ROM CHR'}


def validate_actor(actor, frames, terrain):
    motion = actor['motion']
    if (len(actor['origin']) != 2 or not all(type(i) is int for i in actor['origin'])
            or not motion['offsets'] or any(len(p) != 2 or not all(type(i) is int for i in p) for p in motion['offsets'])):
        raise ValueError('Creative actor origin and movement offsets must be integer coordinate pairs')
    if any(type(spec.get('phase', 0)) is not int for spec in (actor, motion, actor['animation'], actor['lifecycle'])):
        raise ValueError('Creative actor phases must be integer ticks')
    if not all(isinstance(i, int) and 0 <= i < len(frames) for i in actor['animation']['frames']):
        raise ValueError('Creative actor animation refers to an unavailable source frame')
    if motion['kind'] == 'patrol':
        if terrain is None:
            raise ValueError('This tileset has no validated floor threshold table')
        path = motion['offsets']
        if path[0] != [0, 0] or any(abs(a[0]-b[0]) > 1 or a[1] or b[1] for a,b in zip(path, path[1:] + path[:1])):
            raise ValueError('Patrol must return to its origin with contiguous horizontal pixel steps')
        bx, by, width, height = motion['bounds']
        if min(width, height) < 1:
            raise ValueError('Patrol collision bounds must have positive size')
        x, y = actor['origin']
        for dx, dy in path:
            at, top = x + dx + bx, y + dy + by
            if (terrain.intersects(at, top, width, height)
                    or not terrain.intersects(at, top + height, 1, 1)
                    or not terrain.intersects(at + width - 1, top + height, 1, 1)):
                raise ValueError('Patrol enters a wall or unsupported ground')


def draw_actor(image, actor, inst, tick, palette, chr_rom, rgb, poof_poses, cache):
    state = cl.actor_state(actor, tick)
    if state['puff'] is not None:
        if poof_poses:
            index = state['puff'] * len(poof_poses) // actor['lifecycle']['puff_ticks']
            x, y = state['position']
            dx, dy = actor['lifecycle'].get('puff_offset', [8, 8])
            pb.draw_poof(image, poof_poses[index], x+dx, y+dy, rgb)
        return
    if not state['visible']:
        return
    frame_index = state['pose']
    key = (inst['entry'], frame_index)
    if key not in cache:
        f = inst['frames'][frame_index]
        rec = SimpleNamespace(oam=f['oam'], banks=f['banks'], palette=palette)
        won = pb.won_pixels(rec, chr_rom, lambda r, i: True, False)
        cache[key] = {(x + f['camera_x'] - f['x'], y + f['camera_y'] - f['y']): value
                      for (x, y), value in won.items()}
    won = cache[key]
    x, y = state['position']
    # All sprite pixels are now relative to the actor's world anchor. The
    # capture camera is used once, only to recover this local art geometry.
    placed = {((15-px if state['flip'] else px) + x, py + y): value
              for (px, py), value in won.items()}
    clipped = {(px, py): value for (px, py), value in placed.items()
               if 0 <= px < image.width and 0 <= py < image.height}
    pb.draw(image, SimpleNamespace(palette=palette), clipped, rgb, (0, 0))
