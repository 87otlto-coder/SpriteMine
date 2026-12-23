import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m5_objects"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m4_levels"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m4_sprites"))
import pytest

ae = pytest.importorskip("asset_enemies")


def test_sweep_goes_out_and_back_one_pixel_a_frame():
    xs = [ae.sweep_mario_x(t, 0) for t in range(ae.SWEEP_SPAN)]
    assert min(xs) == 24 and max(xs) == 24 + ae.SWEEP_SPAN // 2 and ae.SWEEP_SPAN * 2 == 640
    assert all(abs(b - a) == 1 for a, b in zip(xs, xs[1:]))
    assert ae.sweep_mario_x(0, 0) == ae.sweep_mario_x(ae.SWEEP_SPAN, 0)       # closes


def test_sweep_follows_the_camera():
    assert ae.sweep_mario_x(7, 100) == ae.sweep_mario_x(7, 0) + 100


def test_flip_follows_the_direction_of_the_path():
    out = [ae.sweep_mario_flip(t) for t in range(ae.SWEEP_SPAN)]
    assert out[0] == 0x40 and out[ae.SWEEP_SPAN // 2 - 1] == 0x40 and out[ae.SWEEP_SPAN // 2] == 0x00 and out[-1] == 0x00
    assert ae.sweep_mario_flip(ae.SWEEP_SPAN) == out[0]
