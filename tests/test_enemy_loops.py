"""Composed enemy loops on a synthetic terrain and a synthetic recorded walk (no ROM data)."""
from __future__ import annotations

import json

import pytest
from PIL import Image

from spritemine import enemy_loops as el
from spritemine.terrain_motion import Terrain


def art(colour, size=(14, 14)):
    return Image.new("RGBA", size, colour)


A, B = art((200, 0, 0, 255)), art((0, 200, 0, 255))


def floor(first, last, row=10):
    """Solid 16 px tiles in ``row`` from column ``first`` to ``last``."""
    return Terrain((16, 16), (0, 0), frozenset((c, row) for c in range(first, last + 1)))


def goomba_frames(width=2816, y=144, left_x=100, turn_frames=200):
    """A walker recorded going left at half a pixel a frame, then right: two poses of 8 frames each, with the x offset
    of the art jittering by one pixel (the camera artefact)."""
    frames, x = [], left_x + turn_frames // 2
    for t in range(turn_frames * 2):
        x += -1 if t < turn_frames and t % 2 == 0 else (1 if t >= turn_frames and t % 2 == 0 else 0)
        pose = (t // 8) % 2
        frames.append({"x": x, "y": y, "image": A if pose == 0 else B, "offset": (1 + (t % 2), 0)})
    return frames


def test_walker_and_plant_name_rules():
    for name in ("OBJ_GOOMBA", "OBJ_REDTROOPA", "OBJ_GREENTROOPA", "OBJ_DRYBONES", "OBJ_BUZZYBEATLE", "OBJ_SPINY"):
        assert el.is_walker(name), name
    for name in ("OBJ_PARAGOOMBA", "OBJ_FLYINGREDPARATROOPA", "OBJ_SPINYEGG", "OBJ_BIGGOOMBA", "OBJ_TWIRLINGBUZZY",
                 "OBJ_BOSS_KOOPALING", "OBJ_PARATROOPAGREENHOP", "OBJ_GREENPIRANHA", None):
        assert not el.is_walker(name), name
    assert el.is_plant("OBJ_GREENPIRANHA_FIRE") and el.is_plant("OBJ_VENUSFIRETRAP") and not el.is_plant("OBJ_GOOMBA")


def test_platform_stops_at_pit_wall_and_level_edge():
    t = floor(0, 7)                                   # ground x 0..127 at y=160
    assert el.find_platform(t, 40, 144, 2816) == (0, 119)   # the middle of the body (x+8) must stay on ground x < 128
    wall = Terrain((16, 16), (0, 0), t.solid | {(5, 9)})  # a block on the ground at x 80..95
    left, right = el.find_platform(wall, 20, 144, 2816)
    assert left == 0 and right == 66                  # body box (x+2 .. x+13) touches the block at x=67
    assert el.find_platform(t, 300, 144, 2816) is None  # not on ground


def test_normalise_offsets_removes_the_one_pixel_jitter():
    renders = [[A, (1, 0)], [A, (2, 0)], [A, (1, 0)], [B, (5, 0)]]
    keys = el.normalise_offsets(renders)
    assert [r[1][0] for r in renders[:3]] == [1, 1, 1] and renders[3][1] == (5, 0)
    assert keys[0] == keys[1] == keys[2] != keys[3]


def test_moving_run_and_pose_cycle():
    frames = goomba_frames()
    xs, ys = [f["x"] for f in frames], [f["y"] for f in frames]
    left, right = el.moving_run(xs, ys, -1), el.moving_run(xs, ys, 1)
    assert left[0] == 0 and 190 <= left[1] <= 200 and right[0] >= 190
    keys = el.normalise_offsets([[f["image"], f["offset"]] for f in frames])
    assert el.pose_cycle(keys, left)[0] == 16


def test_divisor_fit_and_scene_length():
    assert el.divisors_near(120_000, 23_000) == 24_000
    assert 120_000 <= el.choose_scene_ms([23_000, 6_300, 330])[0] <= 300_000
    scene, worst = el.choose_scene_ms([22_496, 15_141, 6_423, 27_122, 332, 797, 2_447])
    assert worst < 0.03
    for c in (22_496, 15_141, 6_423, 27_122, 332, 797, 2_447):
        assert scene % el.divisors_near(scene, c) == 0


def test_patrol_track_closes_at_the_scene_ends():
    track = el.patrol_track(0, 100, 144, 20_000, 120_000, 0.37)
    assert track["times"][0] == 0 and track["times"][-1] == 120_000
    assert track["positions"][0] == track["positions"][-1]
    assert all(0 <= x <= 100 for x, _ in track["positions"])
    assert [l["direction"] for l in track["legs"][:3]] in ([-1, 1, -1], [1, -1, 1])
    with pytest.raises(ValueError):
        el.patrol_track(0, 100, 144, 7_000, 120_000, 0)


def test_closed_window_needs_same_picture_and_position():
    keys = ["a", "b", "c", "b", "a", "b"]
    pos = [(0, 0)] * 6
    assert el.closed_window(keys, pos, min_len=2) == (1, 3)         # the shortest window that shows two pictures
    moved = [(0, 0), (0, 0), (0, 0), (9, 0), (0, 0), (0, 0)]   # frame 3 is somewhere else
    assert el.closed_window(keys, moved, min_len=2) in ((0, 4), (1, 5))
    assert el.closed_window(["a", "a", "a"], [(0, 0)] * 3, min_len=1) is None   # one picture only


def level_entries():
    return [{"entry": 0, "name": "OBJ_GOOMBA", "frames": goomba_frames()},
            {"entry": 1, "name": "OBJ_PARAGOOMBA", "frames": goomba_frames()},
            {"entry": 2, "name": "OBJ_GREENPIRANHA", "frames": [{"x": 50, "y": 100, "image": A if (t // 5) % 2 else B, "offset": (0, 0)} for t in range(80)]},
            {"entry": 3, "name": "OBJ_GOOMBA", "frames": goomba_frames(y=48)},      # floating, no ground under it
            {"entry": 4, "name": "OBJ_GREENPIRANHA", "frames": [{"x": 50, "y": 100, "image": A, "offset": (0, 0)}] * 40}]


def test_compose_level_scene_report_and_seams(tmp_path):
    terrain = floor(0, 40)                              # ground x 0..655
    background = Image.new("RGBA", (656, 176), (10, 10, 10, 255))
    spec, files, report = el.compose_level("TESTL", level_entries(), terrain, 656, background)
    rows = {r["entry"]: r for r in report["entries"]}
    assert rows[0]["verdict"] == "patrol" and rows[0]["art"] == "native left and right" or rows[0]["art"].startswith("right is")
    assert rows[0]["platform_px"][0] == 0 and rows[0]["pose_period_frames"] == 16
    assert rows[1]["verdict"] == "skipped" and "not a ground walker" in rows[1]["reason"]
    assert rows[2]["verdict"] == "loop" and rows[2]["kind"] == "plant"
    assert rows[3]["verdict"] == "standing" and "solid ground" in rows[3]["reason"]
    assert rows[4]["verdict"] == "skipped" and "same picture" in rows[4]["reason"]
    assert report["summary"] == {"level": "TESTL", "scene_ms": spec["duration_ms"], "patrols": 1, "plants": 1, "cycles": 0, "strides": 0, "standing": 1, "skipped": 2, "terrain_cycle_ms": None, "terrain_loop_closes": True, "worst_stretch": report["summary"]["worst_stretch"]}
    # the scene is plain JSON, every sequence says composed, entities are named for the Workbench's Foreground track
    json.dumps(spec)
    assert all(e["id"].startswith("foreground-") for e in spec["entities"])
    assert all(s["provenance"]["kind"] == "composed" for s in spec["sequences"].values())
    for ref in [f for s in spec["sequences"].values() for f in s["frames"]] + [spec["background"]]:
        assert ref["path"] in files
    motion = spec["motion"]["foreground-00-goomba"]
    assert motion["times"][-1] == spec["duration_ms"] and motion["positions"][0] == motion["positions"][-1]
    # cycle divides the scene; speed change small; own phase
    assert spec["duration_ms"] % rows[0]["cycle_ms"] == 0 and abs(rows[0]["speed_change_percent"]) < 10
    assert spec["duration_ms"] % rows[2]["cycle_ms"] == 0 and abs(rows[2]["stretch_percent"]) < 10


def test_seam_test_passes_a_periodic_state_and_fails_a_jump():
    scene, cycle = 12_000, 3_000

    def good(t):
        return ("k", (0, 0), (t % cycle // 100, 0))

    assert el.seam_test(good, scene, cycle)["passed"]
    broken = el.seam_test(lambda t: ("k", (0, 0), ((t % cycle) // 100 + (5 if t >= scene - cycle else 0), 0)), scene, cycle)
    assert not broken["passed"] and broken["fails"] > 0
    assert not el.seam_test(lambda t: ("a" if t > 7000 else "b", (0, 0), (0, 0)), scene, cycle)["passed"]


def test_entity_signature_matches_the_scene_rules_and_every_loop_passes_its_seam_test(tmp_path):
    terrain = floor(0, 40)
    background = Image.new("RGBA", (656, 176), (10, 10, 10, 255))
    spec, files, report = el.compose_level("TESTL", level_entries(), terrain, 656, background, scene_ms=120_000)
    el.run_seam_tests(spec, report)
    assert report["summary"]["seam_passed"] == 2 and report["summary"]["seam_failed"] == 0
    sig = el.entity_signature(spec, "foreground-00-goomba")
    first, last = sig(0), sig(spec["duration_ms"] - 1)
    assert abs(first[2][0] - last[2][0]) <= 1
    xs = {sig(t)[2][0] for t in range(0, 40_000, 500)}
    assert min(xs) >= report["entries"][0]["platform_px"][0] and max(xs) <= report["entries"][0]["platform_px"][1] and len(xs) > 10


def test_write_composed_bundle_layout(tmp_path):
    import io
    terrain = floor(0, 40)
    background = Image.new("RGBA", (656, 176), (10, 10, 10, 255))
    spec, files, report = el.compose_level("TESTL", level_entries(), terrain, 656, background, scene_ms=120_000)
    png = io.BytesIO(); background.save(png, format="PNG")
    source = {"tool": "spritemine", "catalog_entry": "level:composed:TESTL_1_ts1", "part": "composed", "game": "g", "edition": "e", "rom_sha256": "0" * 64}
    el.write_composed_bundle(tmp_path / "b.pic0", "TESTL", spec, files, png.getvalue(), source)
    doc = json.loads((tmp_path / "b.pic0" / "bundle.json").read_text("utf-8"))
    assert doc["schema"] == "animbundle/1" and doc["extra"]["composed_scene"] == "scene/scene.json" and doc["id"].startswith("smb3:level:composed:")
    scene = json.loads((tmp_path / "b.pic0" / "scene" / "scene.json").read_text("utf-8"))
    assert all((tmp_path / "b.pic0" / "scene" / f["path"]).exists() for s in scene["sequences"].values() for f in s["frames"])


def test_a_frame_with_nothing_drawn_becomes_a_transparent_pixel():
    frames = [{"x": 50, "y": 100, "image": None if t % 10 == 0 else (A if (t // 5) % 2 else B), "offset": (0, 0)} for t in range(80)]
    spec, files, report = el.compose_level("T", [{"entry": 0, "name": "OBJ_GREENPIRANHA", "frames": frames}], floor(0, 40), 656,
                                           Image.new("RGBA", (656, 176)))
    assert report["entries"][0]["verdict"] == "loop"
    assert any(Image.open(__import__("io").BytesIO(files[f["path"]])).size == (1, 1) for f in spec["sequences"]["foreground-00-greenpiranha"]["frames"])


def test_cli_refuses_an_existing_output_folder(tmp_path, capsys):
    from spritemine.cli import main
    assert main(["enemy-loops", "rom.zip", str(tmp_path), str(tmp_path), str(tmp_path), "--rgb-profile", "x.bin", "--reference-dir", str(tmp_path)]) == 2
    assert "refusing to write into the existing folder" in capsys.readouterr().err


def test_every_phase_and_odd_cycle_passes_its_seam_test():
    """Different entry numbers give different phases; odd cycle lengths and fractional turn times must not break a seam."""
    entries = []
    for n in range(12):
        entries.append({"entry": n, "name": "OBJ_GOOMBA" if n % 2 else "OBJ_REDTROOPA",
                        "frames": goomba_frames(left_x=60 + 7 * n, turn_frames=180 + 13 * n)})
    spec, files, report = el.compose_level("T", entries, floor(0, 60), 976, Image.new("RGBA", (976, 176)), scene_ms=120_000)
    el.run_seam_tests(spec, report)
    assert report["summary"]["patrols"] == 12
    assert report["summary"]["seam_failed"] == 0 and report["summary"]["seam_passed"] == 12
    assert len({r["phase"] for r in report["entries"]}) >= 8


def rising_plant(frames=80):
    """A plant whose object y falls one pixel in two (it rises) while the world-fixed pipe cover stays put: the cover art is
    recorded at an offset that grows to cancel the movement."""
    out = []
    for t in range(frames):
        dy = t // 2 if t < 40 else (79 - t) // 2
        out.append({"x": 50, "y": 100 - dy, "image": A if (t // 5) % 2 else B, "offset": (0, 0),
                    "front": A if (t // 5) % 2 else B, "front_offset": (0, 0),
                    "behind": art((0, 0, 200, 255), (8, 8)), "behind_offset": (4, dy)})
    return out


def test_plant_offsets_are_world_offsets_and_the_cover_is_occluded_by_the_terrain():
    background = Image.new("RGBA", (656, 176), (10, 10, 10, 255))
    background.paste((90, 90, 90, 255), (40, 100, 70, 130))                      # a pipe
    entries = [{"entry": 0, "name": "OBJ_GREENPIRANHA", "frames": rising_plant()}]
    spec, files, report = el.compose_level("TESTL", entries, None, 656, background, backdrop=(10, 10, 10))
    assert report["entries"][0]["verdict"] == "loop"
    seq = spec["sequences"]["foreground-00-greenpiranha-behind"]
    ys = {tuple(f["offset"]) for f in seq["frames"]}
    assert len(ys) == 1                                                           # the world-fixed cover does not move
    front = {tuple(f["offset"]) for f in spec["sequences"]["foreground-00-greenpiranha"]["frames"]}
    assert len({o[1] for o in front}) > 1                                         # the head moves with the object
    mask = Image.open(__import__("io").BytesIO(files[spec["occlusion_masks"]["terrain-cover"]["path"]])).getchannel("A")
    assert mask.getpixel((45, 105)) == 255 and mask.getpixel((5, 5)) == 0
    behind = next(e for e in spec["entities"] if e["id"].endswith("-behind"))
    assert behind["states"][0]["occlusion_mask"] == "terrain-cover"
    assert behind["states"][0]["draw_order"] > next(e for e in spec["entities"] if not e["id"].endswith("-behind"))["states"][0]["draw_order"]


def test_scene_policy_is_a_multiple_of_the_terrain_cycle_and_short_when_it_fits():
    scene, worst = el.choose_scene_policy([1066, 2132], 533, low=1)
    assert scene % 533 == 0 and scene <= 30_000 and worst <= 0.08
    scene, worst = el.choose_scene_policy([9_999, 1_234, 777], 533)               # no short scene fits; the long window is used
    assert scene % 533 == 0 and scene <= 60_000


def test_composed_scene_plays_the_terrain_cycle_under_the_actors():
    background = Image.new("RGBA", (656, 176), (10, 10, 10, 255))
    pages = [(Image.new("RGBA", (656, 176), (10, 10, c, 255)), 266 + n) for n, c in enumerate((10, 20, 30, 40))]
    spec, files, report = el.compose_level("TESTL", level_entries(), floor(0, 40), 656, background, terrain_pages=pages)
    cycle = sum(d for _, d in pages)
    assert (spec["duration_ms"] % cycle == 0) == report["summary"]["terrain_loop_closes"] and report["summary"]["terrain_cycle_ms"] == cycle
    ids = [e["id"] for e in spec["entities"]]
    assert ids[0] == "foreground-terrain" and spec["entities"][0]["states"][0]["draw_order"] == 0
    assert all(e["states"][0]["draw_order"] >= 1 for e in spec["entities"][1:])
    assert sum(f["duration_ms"] for f in spec["sequences"]["terrain"]["frames"]) == cycle


def test_seam_test_of_a_scene_that_holds_one_turn():
    def sig(t):                                       # a walker going out and back in 1000 ms, one turn in the scene
        phase = (t % 1000) / 1000
        return ("a", (0, 0), (round(100 * (phase * 2 if phase < 0.5 else 2 - phase * 2)), 0))

    assert el.seam_test(sig, 1000, 1000)["passed"]
    assert not el.seam_test(lambda t: ("a", (0, 0), (min(t, 1000), 0)), 1000, 1000)["passed"]       # jumps from 999 to 0
    turn = lambda t: ("l" if t < 500 else "r", (0, 0), (round(100 * (t / 500 if t < 500 else 2 - t / 500)), 0))
    assert el.seam_test(turn, 1000, 1000)["passed"]                                              # a turn is not a jump


def test_a_patrol_over_the_cap_is_sped_up_not_the_scene_stretched():
    assert el.PATROL_CAP_MS == 50_000
    scene, worst = el.choose_scene_policy([18_400, el.PATROL_CAP_MS], 532)
    assert scene <= 60_000 and worst <= 0.08
