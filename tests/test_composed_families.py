"""Composed hoppers, fliers and swimmers on synthetic pictures and terrain (no ROM data)."""
from __future__ import annotations

from PIL import Image, ImageOps

from spritemine import composed_families as cf
from spritemine.terrain_motion import Terrain

A, B = Image.new("RGBA", (14, 14), (200, 0, 0, 255)), Image.new("RGBA", (14, 14), (0, 200, 0, 255))


def mirror(image, offset):
    return ImageOps.mirror(image), (-offset[0], offset[1])


def hops(n=6, length=20, dx=24, y0=144, height=(0, -6, -10, -12, -12, -10, -6, 0)):
    """A hopper recorded going right: one hop of ``length`` frames, x moving 24 px, y following a fixed arc."""
    frames = []
    for h in range(n):
        for t in range(length):
            arc = height[min(len(height) - 1, t * len(height) // length)] if t < length - 2 else 0
            frames.append({"x": 100 + h * dx + t * dx // length, "y": y0 + arc, "image": A if t < length // 2 else B, "offset": (0, 0)})
    return frames


def keys_of(frames):
    return ["a" if f["image"] is A else "b" for f in frames]


def test_family_names_and_exclusions():
    assert cf.classify("OBJ_PODOBOO") == ("jumper", None)
    assert cf.classify("OBJ_GREENCHEEP") == ("swimmer", None)
    assert cf.classify("OBJ_PARATROOPAGREENHOP") == ("hopper", None)
    assert cf.classify("OBJ_ROTODISCCLOCKWISE") == ("fixed flier", None)
    assert cf.classify("OBJ_BOSS_BOWSER")[0] == "excluded" and cf.classify("OBJ_ENDLEVELCARD")[0] == "excluded"
    assert cf.classify(None) == ("other", None)


def test_find_stride_finds_the_recorded_hop_not_a_made_up_one():
    frames = hops()
    s = cf.find_stride(frames, keys_of(frames))
    assert s and s["length"] == 20 and s["dx"] == 24 and s["sign"] == 1 and s["count"] >= 3


def test_find_stride_needs_sideways_travel():
    frames = [{"x": 100, "y": 100, "image": A if (t // 4) % 2 else B, "offset": (0, 0)} for t in range(120)]
    assert cf.find_stride(frames, keys_of(frames)) is None


def test_stride_plan_repeats_whole_strides_inside_the_region():
    frames = hops()
    keys = keys_of(frames)
    s = cf.find_stride(frames, keys)
    plan = cf.stride_plan(frames, keys, s, 100, 270, mirror)
    assert plan["strides"] == 7 and plan["length"] == 20          # 170 // 24 whole strides, never a fraction of a hop
    right = cf.stride_positions(plan, 1, 100)
    assert len(right) == 7 * 20 + 1 and right[0][0] == 100 and right[-1][0] == 100 + 7 * 24   # the last point is where the leg ends
    assert min(y for _, y in right) == 144 - 12 and right[0][1] == 144       # the recorded arc, not a new one
    left = cf.stride_positions(plan, -1, 100 + 7 * 24)
    assert left[0][0] == 100 + 7 * 24
    assert cf.stride_plan(frames, keys, s, 100, 110, mirror) is None         # not even one hop fits


def test_cycle_frames_close_and_the_back_leg_is_mirrored():
    frames = hops()
    keys = keys_of(frames)
    plan = cf.stride_plan(frames, keys, cf.find_stride(frames, keys), 100, 220, mirror)
    cycle = cf.cycle_frames(plan)
    assert len(cycle) == 2 * plan["strides"] * plan["length"]
    first, last = cycle[0], cycle[-1]
    assert abs(first["x"] - last["x"]) <= 24 and first["y"] == 144


def test_pingpong_plays_forward_then_backward_and_turns_the_pictures():
    frames = [{"x": 100 + t, "y": 100, "image": A, "offset": (2, 0)} for t in range(40)]
    plan = cf.pingpong_plan(frames, ["k"] * 40, mirror)
    xs = [f["x"] for f in plan["frames"]]
    assert xs[0] == 100 and max(xs) == 139 and xs[-1] == 101 and len(xs) == 40 + 38
    assert plan["frames"][0]["offset"] == (2, 0) and plan["frames"][-1]["offset"] == (-2, 0)
    assert plan["frames"][-1]["key"] == "m:k"


def test_a_path_that_wraps_exactly_is_a_cycle_and_a_hidden_wrap_closes():
    frames = [{"x": 100, "y": 100 - (t if t < 30 else 60 - t), "image": A, "offset": (0, 0)} for t in range(60)]
    keys = ["k"] * 60
    assert cf.wrap_closes(frames, keys)
    ends_apart = frames[:30]                      # a rise that never comes back: the wrap would be a jump of 29 px, steps are 1 px
    assert not cf.wrap_closes(ends_apart, ["k"] * 30)
    hidden = [dict(frames[0], x=0xFF80) ] + frames[1:-1] + [dict(frames[0], x=0xFF80)]
    assert cf.wrap_closes(hidden, ["empty"] + ["k"] * 58 + ["empty"])


def test_best_window_finds_the_shortest_repeat():
    frames = [{"x": 50, "y": 100 + (t % 30), "image": A, "offset": (0, 0)} for t in range(150)]
    w = cf.best_window(frames, ["k"] * 150, tol=0)
    assert w and w == (0, 30)


def test_liquid_cells_and_the_unbroken_run_of_a_row():
    liquid = {(c, 5) for c in range(3, 9)} | {(c, 5) for c in range(12, 15)}
    assert cf.liquid_span(liquid, 5, 5, 20) == (3, 8)
    assert cf.liquid_span(liquid, 13, 5, 20) == (12, 14)
    assert cf.liquid_span(liquid, 10, 5, 20) is None and cf.liquid_span(liquid, 5, 4, 20) is None


def test_overlap_rate_counts_frames_inside_solid_tiles():
    ground = Terrain((16, 16), (0, 0), frozenset((c, 10) for c in range(0, 20)))
    inside = [{"x": 50, "y": 150, "image": A, "offset": (0, 0)}] * 4
    above = [{"x": 50, "y": 120, "image": A, "offset": (0, 0)}] * 4
    assert cf.overlap_rate(ground, inside) == 1.0 and cf.overlap_rate(ground, above) == 0.0
    assert cf.overlap_rate(ground, inside + above) == 0.5


def test_track_points_repeat_the_cycle_and_close_at_the_scene_ends():
    frames = [{"x": 10 * t, "y": 5, "image": A, "offset": (0, 0)} for t in range(10)] + [{"x": 100 - 10 * t, "y": 5, "image": A, "offset": (0, 0)} for t in range(10)]
    times, pos = cf.track_points(frames, 2000, 6000)
    assert times[0] == 0 and times[-1] == 6000 and pos[0] == pos[-1]
    assert max(p[0] for p in pos) == 100 and len(times) < 3 * 20           # straight runs reduce to their end points


def hopping_snake(n=420, period=70):
    """A recording that hops (height 400 down to 381 and back every ``period`` frames) and drifts left, never repeating in x."""
    out = []
    for t in range(n):
        ph = t % period
        arc = -int(19 * (1 - ((ph - period / 2) / (period / 2)) ** 2)) if ph < period else 0
        out.append({"x": 300 - t // 2, "y": 400 + arc, "image": A if ph < period // 2 else B, "offset": (0, 0)})
    return out


def test_gravity_paths_are_not_played_backwards_but_turned_round():
    frames = hopping_snake()
    keys = keys_of(frames)
    assert cf.has_hops(frames)
    assert not cf.has_hops([{"x": 100 + t, "y": 100 + (t // 40), "image": A, "offset": (0, 0)} for t in range(200)])
    cut = cf.turnaround_cut(frames, keys)
    assert cut and cut >= 280
    plan = cf.turnaround_plan(frames, keys, cut, mirror)
    out = plan["frames"]
    assert len(out) == 2 * cut
    # the second half repeats the hop heights in the same time order (a reversed copy would run them backwards)
    assert [f["y"] for f in out[cut:]] == [f["y"] for f in out[:cut]] and cut == len(out) // 2
    # x turns round: it increases in the second half while it decreased in the first
    assert out[cut - 1]["x"] < out[0]["x"] and out[-1]["x"] > out[cut]["x"]
    assert out[cut]["key"].startswith("m:") and abs(out[cut]["x"] - out[cut - 1]["x"]) <= 2


def test_plan_object_turns_a_hopping_path_round_instead_of_reversing_it():
    frames = hopping_snake()
    keys = keys_of(frames)
    plan, info = cf.plan_object({"entry": 0}, frames, keys, "fixed flier", {}, mirror)
    assert info["rule"] == "turnaround" and plan["turnaround"]


def test_entries_the_decode_cannot_place_are_named():
    from spritemine import enemy_loops as el
    tiles = [[0] * 10 for _ in range(6)]
    tiles[5] = [0xB1] * 10
    assert el.undecoded_spot({"name": "OBJ_GOOMBA", "x": 12, "y": 3}, tiles).startswith("column 12")
    assert el.undecoded_spot({"name": "OBJ_GREENPIRANHA", "x": 4, "y": 3}, tiles).startswith("plant on an empty tile")
    assert el.undecoded_spot({"name": "OBJ_GREENPIRANHA", "x": 4, "y": 5}, tiles) is None
    assert el.undecoded_spot({"name": "OBJ_GOOMBA", "x": 4, "y": 3}, tiles) is None


def test_clean_window_finds_the_stretch_outside_terrain():
    class Terrain:   # solid where x < 100
        pass
    import spritemine.composed_families as m
    calls = []
    real = m.overlap_rate
    m.overlap_rate = lambda terrain, fr: 1.0 if fr[0]["x"] < 100 else 0.0
    try:
        frames = [{"x": 50 if t < 30 else 200, "y": 10} for t in range(400)]
        assert m.clean_window(Terrain(), frames) == (30, 400)
        assert m.clean_window(Terrain(), frames[:100]) is None
    finally:
        m.overlap_rate = real


def test_object_list_for_prefers_the_list_that_fits_the_decoded_map():
    from spritemine import enemy_loops as el
    tiles = [[0] * 64 for _ in range(4)]
    far = {"prg_offset": 1, "objects": [{"name": "OBJ_GOOMBA", "x": 70, "y": 1}, {"name": "OBJ_ENDLEVELCARD", "x": 104, "y": 1}]}
    own = {"prg_offset": 2, "objects": [{"name": "OBJ_ENDLEVELCARD", "x": 56, "y": 1}]}
    assert el.object_list_for({"tiles": tiles, "object_lists": [far, own]}) is own
    assert el.object_list_for({"tiles": tiles, "object_lists": [own, far]}) is own
    assert el.object_list_for({"tiles": tiles, "object_lists": [far]}) is far
    assert el.object_list_for({"tiles": tiles, "object_lists": []}) is None
