"""Data-driven authored actor clocks and closed world-coordinate movement."""
from __future__ import annotations

from math import lcm

from .terrain_motion import Terrain


def palindrome(samples: list) -> list:
    """A reversible authored track with single endpoint samples."""
    if not samples:
        raise ValueError("An animation or motion track must have at least one sample")
    return samples + samples[-2:0:-1]


def patrol(terrain: Terrain, origin: tuple[int, int], bounds: tuple[int, int, int, int],
           period: int, distance: int, direction: int = 1) -> list[list[int]]:
    """Walk only on continuous solid support, then walk the same path back.

    Bounds are relative to the actor anchor. Turn before walls, pits or uncertain
    support. One pixel per tick; any unused ticks are an authored hold at spawn.
    """
    if period < 1 or distance < 0 or direction not in (-1, 1) or min(bounds[2:]) < 1:
        raise ValueError("Invalid patrol settings")
    ox, oy, width, height = bounds
    x, y = origin[0] + ox, origin[1] + oy

    def supported(at: int) -> bool:
        return (not terrain.intersects(at, y, width, height)
                and terrain.intersects(at, y + height, 1, 1)
                and terrain.intersects(at + width - 1, y + height, 1, 1))

    if not supported(x):
        raise ValueError("Patrol origin needs collision-free body and solid support at both feet")
    outward = [[0, 0]]
    for i in range(1, min(distance, period // 2) + 1):
        shift = i * direction
        if not supported(x + shift):
            break
        outward.append([shift, 0])
    route = palindrome(outward)
    return route + [[0, 0]] * (period - len(route))


def sample_track(samples: list, period: int) -> list:
    if not samples or period < 1:
        raise ValueError("Track requires samples and a positive period")
    return [samples[i * len(samples) // period] for i in range(period)]


def _periods(actor: dict) -> tuple[int, int, int]:
    motion, animation, life = actor['motion'], actor['animation'], actor['lifecycle']
    movement = len(motion['offsets'])
    poses = len(animation['frames'])
    active, hidden, puff = (life[k] for k in ('active_ticks', 'hidden_ticks', 'puff_ticks'))
    if (not all(type(n) is int for n in (active, hidden, puff))
            or movement < 1 or poses < 1 or active < 1 or min(hidden, puff) < 0):
        raise ValueError("Actor tracks and active life must be nonempty; hidden and puff ticks cannot be negative")
    return movement, poses, active + hidden + 2 * puff


def scene_period(actors: list[dict], background: int, step: int = 1,
                 requested: int = 0, cap: int = 2400) -> int:
    """Exact common multiple. Reject a duration that would cut any clock."""
    if min(background, step, cap) < 1 or requested < 0:
        raise ValueError("Invalid scene timing")
    periods = [background, step]
    for actor in actors:
        periods.extend(_periods(actor))
    total = requested or lcm(*periods)
    if total > cap or any(total % p for p in periods):
        raise ValueError(f"Scene duration {total} does not fit every actor/background/export clock within {cap} ticks")
    return total


def choose_phase(total: int, step: int, transition_score, candidates: int = 16) -> int:
    """Select a low-change edit point on an otherwise complete cyclic sequence."""
    if min(total, step, candidates) < 1 or total % step:
        raise ValueError('Invalid export phase sampling')
    count = total // step
    phases = [i * count // min(count, candidates) * step for i in range(min(count, candidates))]
    return min(phases, key=lambda phase: transition_score((phase-step) % total, phase))


def actor_state(actor: dict, tick: int) -> dict:
    movement, poses, lifespan = _periods(actor)
    motion, animation, life = actor['motion'], actor['animation'], actor['lifecycle']
    active, hidden, puff = (life[k] for k in ('active_ticks', 'hidden_ticks', 'puff_ticks'))
    clock = tick + actor.get('phase', 0)
    local = (clock + life.get('phase', 0)) % lifespan
    life_tick = local - puff
    # A respawn starts at the beginning of its individual authored movement.
    frame = life_tick if life.get('respawn', False) or hidden or puff else clock
    mt = (frame + motion.get('phase', 0)) % movement
    at = (frame + animation.get('phase', 0)) % poses
    offset = motion['offsets'][mt]
    x, y = actor['origin']
    result = {'position': (x + offset[0], y + offset[1]), 'pose': animation['frames'][at],
              'motion_tick': mt, 'animation_tick': at, 'life_tick': local, 'visible': True,
              'puff': None, 'flip': False}
    # The facing of a patrol follows the direction of its next actual movement.
    if motion.get('kind') == 'patrol':
        following = motion['offsets'][(mt + 1) % movement][0]
        preceding = motion['offsets'][(mt - 1) % movement][0]
        direction = following - offset[0] or offset[0] - preceding
        result['flip'] = bool(direction and direction * motion.get('source_direction', 1) < 0)
    if local < puff:
        start = motion['offsets'][motion.get('phase', 0) % movement]
        result.update(position=(x + start[0], y + start[1]), visible=False, puff=local)
    elif life_tick >= active:
        result['visible'] = False
        if life_tick < active + puff:
            last = motion['offsets'][(active - 1 + motion.get('phase', 0)) % movement]
            result.update(position=(x + last[0], y + last[1]), puff=life_tick - active)
    return result
