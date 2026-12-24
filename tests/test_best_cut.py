"""The seam search of a panorama loop uses synthetic frames only."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m5_objects"))
lc = pytest.importorskip("loop_config")


def frame(x, tile=1):
    oam = bytearray([0xF8, 0, 0, 0] * 64)
    oam[0:4] = bytes([100, tile, 0, 10])
    return {"x": x, "y": 100, "oam": bytes(oam), "camera_x": 0, "camera_y": 0}


def test_a_periodic_walk_closes_at_the_best_start():
    # a walker that goes 0..99 and back, one pixel a frame, two poses every 5 frames; window 200 closes at any start
    xs = [abs((t % 200) - 100) for t in range(900)]
    frames = [frame(x, 1 + (t // 5) % 2) for t, x in enumerate(xs)]
    start, cost = lc.best_cut(frames, 200)
    assert cost == 0 and start == 0
    # a window that is not the period: the best start is where the end meets the start, here every 200 frames only for 180
    start, cost = lc.best_cut(frames, 190)
    assert cost >= 0 and 0 <= start < len(frames) - 190


def test_a_walker_that_turns_late_starts_where_it_has_turned():
    xs = list(range(0, 300)) + [300 - k for k in range(300)] + list(range(0, 300))
    frames = [frame(x) for x in xs]
    start, cost = lc.best_cut(frames, 300)
    assert cost == 0


def test_a_short_recording_cannot_move():
    assert lc.best_cut([frame(0)] * 10, 640) == (0, -1)
