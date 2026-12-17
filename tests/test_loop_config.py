import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m5_objects"))
import loop_config as lc  # noqa: E402


def frames(n):
    out = []
    for i in range(n):
        oam = bytearray([0xF0, 0, 0, 0] * 64)
        oam[0:4] = bytes([100, 1, 0x01, 20 + i])
        out.append({"camera_x": 1000, "x": 1020 + i, "y": 100, "oam": bytes(oam), "banks": b"", "var5": 0})
    return out


def test_cut_cycle_pad_reverse_phase():
    f = frames(10)
    spec = {"mode": "cycle", "start": 2, "length": 4, "pad_to": 6}
    loop = lc.apply(f, spec)
    assert [x["x"] for x in loop] == [1022, 1023, 1024, 1025, 1025, 1025]
    assert [x["x"] for x in lc.apply(f, {**spec, "pad_to": 0, "reverse": True})] == [1025, 1024, 1023, 1022]
    assert [x["x"] for x in lc.apply(f, {**spec, "pad_to": 0, "phase": 1})] == [1023, 1024, 1025, 1022]


def test_mirror_is_an_involution_and_flips_the_sprite():
    f = frames(3)
    once = lc.mirror_frame(f[1], 1030)
    assert once["oam"][3] == 248 - 21 and once["oam"][2] & 0x40
    assert once["camera_x"] + once["oam"][3] == 2 * 1030 - 8 - (1000 + 21)      # world x of the mirrored sprite
    twice = lc.mirror_frame(once, 1030)
    assert twice["oam"] == f[1]["oam"] and twice["camera_x"] == f[1]["camera_x"]


def test_sprite_partly_in_view_is_hidden_not_wrapped():
    f = frames(1)[0]
    oam = bytearray(f["oam"]); oam[3] = 252
    assert lc.mirror_frame(dict(f, oam=bytes(oam)), 1000)["oam"][0] == 0xF0


def test_merge_refuses_unknown_settings():
    with pytest.raises(ValueError):
        lc.merge({}, {"speed": 2})
    with pytest.raises(ValueError):
        lc.merge({"mode": "spin"}, None)
    assert lc.merge({"start": 5}, {"flip_x": True, "source": "x"})["flip_x"] is True


def test_loop_length_and_seams():
    assert lc.loop_length([160, 320, 640]) == (640, [])
    assert lc.loop_length([160, 150]) == (2400, [])
    assert lc.loop_length([160, 170]) == (2400, [1])
    assert lc.loop_length([100], requested=300) == (300, [])


def test_repeat_period_finds_exact_repeats_only():
    import importlib.util, sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for d in ("m4_levels", "m4_sprites", "m5_objects"):
        sys.path.insert(0, str(root / "tools" / d))
    sys.path.insert(0, str(root / "src"))
    spec = importlib.util.spec_from_file_location("asset_enemies_tool", root / "tools" / "m5_objects" / "asset_enemies.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)

    def frame(k):
        return {"x": 10, "y": 20, "oam": bytes([k % 7])}
    plant = [frame(k) for k in range(100)]                        # period 7 from the start
    assert tool.repeat_period(plant) == (0, 7)
    walker = [{"x": k, "y": 0, "oam": b"\0"} for k in range(100)]
    assert tool.repeat_period(walker) is None
    settle = [{"x": 1, "y": 1, "oam": b"s"}] * 30 + [frame(k) for k in range(100)]
    assert tool.repeat_period(settle) is None or tool.repeat_period(settle)[0] >= 30   # a settle phase is not a period
    assert tool.repeat_period(plant[:10]) is None                 # fewer than two periods
