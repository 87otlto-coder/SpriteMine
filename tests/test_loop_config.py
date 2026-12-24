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


def test_hidden_cycle_holds_whole_appearances_and_keeps_timing():
    period = [0] * 10 + [5] * 20          # out of sight 10 frames, seen 20
    showing = period[5:] + period * 6     # the recording starts partway through a hidden stretch
    spec = lc.hidden_cycle(showing, 100)
    loop = lc.apply(list(enumerate(showing)), spec)
    assert len(loop) == 100
    assert loop[0][1] == loop[-1][1] == 0                       # no pop at the restart
    start = spec["start"]
    assert all(loop[i][0] == i for i in range(start, start + spec["length"]))   # same frame as recorded
    seen = "".join("x" if n else "." for _, n in loop * 2)
    assert {len(part) for part in seen.split(".") if part} == {20}             # never a clipped appearance


def test_hidden_cycle_needs_a_whole_appearance():
    assert lc.hidden_cycle([3] * 50, 40) is None
    assert lc.hidden_cycle([0] * 5 + [3] * 50 + [0], 40) is None


def test_objects_that_ran_out_early_do_not_stretch_the_loop():
    loops = [("cycle", 640), ("cut", 334), ("cycle", 160), ("cut", 640)]
    assert lc.loop_length(lc.cycle_lengths(loops, 640)) == (640, [])
    assert lc.cycle_lengths([("cut", 334)], 640) == [640]
    assert lc.cycle_lengths([], 640) == []


def test_pad_blank_leaves_nothing_drawn_until_the_loop_restarts():
    loop = lc.apply(frames(5), {"mode": "cut", "length": 5, "pad_to": 8, "pad_blank": True})
    assert len(loop) == 8
    assert all(f["oam"][0] < 0xEF for f in loop[:5])
    assert all(f["oam"][4 * k] >= 0xEF for f in loop[5:] for k in range(64))


def _frames(poses):
    return [{"x": 0, "y": 0, "camera_x": 0, "camera_y": 0, "oam": bytes([8, p, 0, 8] + [0xF8, 0, 0, 0] * 63)} for p in poses]


def test_find_period_and_stretch_to_divide_the_loop():
    import loop_config as lc
    cycle = [1] * 150 + [2] * 20 + [3] * 20 + [2] * 20 + [1] * 62          # 272 frames, waits 150 at the start
    frames = _frames(cycle * 8)
    assert lc.find_period(frames)[0] == 272
    assert lc.stretch_for(272, 640) == 48 or lc.stretch_for(272, 640) is None       # 640/2 = 320 is 17 % longer: too much
    assert lc.stretch_for(472, 960) == 8                    # two turns of 480
    assert lc.stretch_for(472, 640) is None                 # 640/1 is 36 % longer, 640/2 shorter than the cycle
    assert lc.choose_loop([472], [1600, 1600]) == (960, 0)
    assert lc.choose_loop([472, 960], [1600, 1300]) == (960, 0)
    assert lc.choose_loop([990], [1700]) == (640, 1)        # cannot close in 640, 960 or 1280: the first candidate stays


def test_hold_lengthens_the_wait_without_touching_the_poses():
    import loop_config as lc
    frames = _frames([1] * 10 + [2] * 3 + [3] * 3)
    at = lc.longest_hold(frames, 0, 16)
    assert at == 9
    out = lc.apply(frames, {"mode": "cycle", "start": 0, "length": 16, "hold_at": at, "hold": 4})
    assert len(out) == 20 and [f["oam"][1] for f in out[:15]] == [1] * 14 + [2]


def test_trigger_starts_first_frame_of_each_approach_and_settle_margin():
    xs = [100, 90, 80, 70, 80, 90, 100, 110]            # approaches a target at 70 and leaves again
    assert lc.trigger_starts(xs, 70, 12, 16, settle=8) == [2]      # the approach at frame 10 is too late
    assert lc.trigger_starts(xs, 70, 12, 16, settle=0) == [2, 10]
    assert lc.trigger_starts(xs, 1000, 12, 16, settle=0) == []


def test_staging_entries_are_well_formed():
    import json, pathlib
    data = json.loads((pathlib.Path(lc.__file__).parent / "staging.json").read_text("utf-8"))
    for level, items in data.items():
        if level.startswith("_"):
            continue
        for item in items:
            assert {"object", "watch", "near"} <= set(item) and item["object"] != item["watch"]
            assert all(isinstance(item[k], int) and item[k] >= 0 for k in item)
