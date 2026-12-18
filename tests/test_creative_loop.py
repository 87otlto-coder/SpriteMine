import pytest

from spritemine.creative_loop import actor_state, choose_phase, palindrome, patrol, scene_period
from spritemine.terrain_motion import Terrain


def actor(offsets, poses, *, active=4, hidden=0, puff=0, phase=0, respawn=False):
    return {'origin': [16, 32], 'phase': phase,
            'motion': {'kind': 'patrol', 'offsets': offsets, 'source_direction': 1},
            'animation': {'frames': poses},
            'lifecycle': {'active_ticks': active, 'hidden_ticks': hidden, 'puff_ticks': puff, 'respawn': respawn}}


def test_patrol_turns_before_pit_and_returns_to_spawn():
    # Floor from x=0 through x=31, pit beginning at x=32. Actor is 12px wide.
    terrain = Terrain((16, 16), (0, 0), frozenset({(0, 3), (1, 3), (3, 3)}))
    route = patrol(terrain, (16, 32), (0, 0, 12, 16), 24, 20)
    assert max(x for x, y in route) == 4
    assert route[:9] == [[x, 0] for x in (0, 1, 2, 3, 4, 3, 2, 1, 0)]
    assert route[0] == route[-1] == [0, 0]
    assert len(route) == 24
    with pytest.raises(ValueError, match='solid support'):
        patrol(terrain, (32, 32), (0, 0, 12, 16), 24, 20)


def test_patrol_turns_before_wall():
    terrain = Terrain((16, 16), (0, 0), frozenset({(0, 3), (1, 3), (2, 3), (2, 2)}))
    route = patrol(terrain, (16, 32), (0, 0, 12, 16), 24, 20)
    assert max(x for x, y in route) == 4


def test_independent_actor_clocks_and_exact_export_wrap():
    a = actor([[0, 0], [1, 0], [2, 0], [1, 0]], [1, 2, 3], phase=1)
    b = actor([[0, 0], [1, 0]], [4, 5], active=5, phase=2)
    total = scene_period([a, b], background=8, step=4)
    assert total == 120
    for item in (a, b):
        assert actor_state(item, 0) == actor_state(item, total)
    assert actor_state(a, 1)['pose'] != actor_state(b, 1)['pose']
    assert actor_state(a, 1)['flip']
    with pytest.raises(ValueError, match='does not fit'):
        scene_period([a, b], 8, requested=64)
    with pytest.raises(ValueError, match='does not fit'):
        scene_period([a, b], 8, cap=100)


def test_respawn_with_and_without_puff_uses_own_lifecycle():
    a = actor([[0, 0], [1, 0], [2, 0]], [1, 2, 3], active=3, hidden=2, puff=1, respawn=True)
    assert actor_state(a, 0)['puff'] == 0
    assert actor_state(a, 1)['position'] == (16, 32)
    assert actor_state(a, 4)['position'] == (18, 32)
    assert actor_state(a, 4)['puff'] == 0
    assert not actor_state(a, 5)['visible']
    assert actor_state(a, 0) == actor_state(a, scene_period([a], 1))
    b = actor([[0, 0], [1, 0], [2, 0]], [1, 2], active=2, respawn=True)
    assert actor_state(b, 2)['position'] == (16, 32)
    assert actor_state(b, 2)['puff'] is None
    a['motion']['phase'] = 1
    assert actor_state(a, 0)['position'] == actor_state(a, 1)['position'] == (17, 32)


def test_palindrome_has_contiguous_wrap():
    assert palindrome([0, 1, 2, 3]) == [0, 1, 2, 3, 2, 1]
    assert palindrome([5]) == [5]


def test_scene_phase_chooses_an_actual_sample_and_wrap_transition():
    pairs = []
    def score(before, after):
        pairs.append((before, after))
        return abs(after-8)
    assert choose_phase(16, 4, score) == 8
    assert pairs == [(12, 0), (0, 4), (4, 8), (8, 12)]
