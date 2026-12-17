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


def load_enemies():
    import importlib.util, sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for d in ("m4_levels", "m4_sprites", "m5_objects"):
        sys.path.insert(0, str(root / "tools" / d))
    sys.path.insert(0, str(root / "src"))
    spec = importlib.util.spec_from_file_location("asset_enemies_tool", root / "tools" / "m5_objects" / "asset_enemies.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def oam(*sprites, entry=0):
    data = bytearray([0xF0] * 256)
    for n, (y, tile, x) in enumerate(sprites):
        k = (n + entry) % 64
        data[4 * k:4 * k + 4] = bytes([y, tile, 0, x])
    return bytes(data)


def test_repeat_period_finds_exact_repeats_only():
    tool = load_enemies()
    plant = [{"x": 10, "y": 20, "oam": oam((k % 7, 1, 8))} for k in range(100)]     # period 7 from the start
    assert tool.repeat_period(plant) == (0, 7)
    shifted = [{"x": 10, "y": 20, "oam": oam((k % 7, 1, 8), entry=k % 5)} for k in range(100)]
    assert tool.repeat_period(shifted) == (0, 7)           # the game moves the sprite between entries: same picture
    scrolling = [{"x": 10, "y": 20, "camera_x": 100 - k, "oam": oam((k % 7, 1, 8))} for k in range(100)]
    assert tool.repeat_period(scrolling) is None                      # the sprite drifts across the world as well
    held = [{"x": 10, "y": 20, "camera_x": 100 - min(k, 30), "oam": oam((k % 7, 1, 8))} for k in range(150)]
    assert tool.repeat_period(held) == (60, 7)                        # same world place while the camera scrolls, then a repeat
    walker = [{"x": k, "y": 0, "oam": oam((0, 1, 8))} for k in range(100)]
    assert tool.repeat_period(walker) is None
    assert tool.repeat_period(plant[:10]) is None          # fewer than two periods


def test_plant_loop_repeats_its_cycle_to_fill_the_loop():
    tool = load_enemies()
    # 20-frame cycle: hidden for 12 frames, then up (y 4,3,2,1) and down (1,2,3,4); the mouth tile flips on its own timer
    cycle = [0xF0] * 12 + [4, 3, 2, 1, 1, 2, 3, 4]
    frames = [{"x": 5, "y": 5, "oam": oam((cycle[k % 20], 1 + (k // 3) % 2, 8)) if cycle[k % 20] != 0xF0 else oam()}
              for k in range(100)]
    assert tool.repeat_period(frames) is None               # the mouth timer does not divide the cycle
    spec = tool.plant_loop(frames, loop=70)
    assert spec["mode"] == "cycle" and spec["length"] == 20 and spec["pad_to"] == 70 and spec["pad"] == "repeat"
    import loop_config as lc
    loop = lc.apply(frames, spec)
    assert len(loop) == 70
    where = [tool.places(f) for f in loop]
    assert where[:20] == where[20:40] == where[40:60]       # three whole cycles, starting as the plant leaves its wait
    assert all(w == where[59] for w in where[59:])           # the remaining 10 frames hold the last picture
    assert tool.plant_loop(frames[:20], loop=64) is None     # fewer than two cycles recorded


def test_pad_repeat_and_hold():
    frames = [{"n": k} for k in range(5)]
    assert [f["n"] for f in lc.apply(frames, {"length": 3, "pad_to": 8, "pad": "repeat"})] == [0, 1, 2, 0, 1, 2, 2, 2]
    assert [f["n"] for f in lc.apply(frames, {"length": 3, "pad_to": 8})] == [0, 1, 2, 2, 2, 2, 2, 2]
    try:
        lc.merge({}, {"pad": "loop"})
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown pad mode must be refused")


def test_loop_is_a_whole_number_of_terrain_cycles():
    tool = load_enemies()
    assert tool.loop_for(32) == 640                       # ordinary tilesets: 4 pages of 8 frames
    assert tool.loop_for(26 * 8) == 832                   # plant levels: the game shows 26 pages, not the 27th marker byte
    assert tool.PLANT_PAGES == 26
