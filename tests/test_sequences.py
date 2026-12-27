"""Sequence splitting on synthetic captures (no ROM, no game art)."""
import json

from spritemine import animbundle, sequences as q
from test_animbundle import make_library


def pose(flip=False):
    return {"sprites": [{"flip_h": flip}, {"flip_h": flip}], "sheet_rect": [0, 0, 8, 8]}


def record(owner="player", name="small", steps=(), poses=None, first=100):
    return {"owner": owner, "name": name, "id": 1, "poses": poses or [pose(), pose(), pose(), pose(True)],
            "animations": [{"run": "player_land_small", "slot": 0, "first_frame": first,
                            "frames": sum(f for _, f, *_ in steps),
                            "steps": [{"pose": p, "frames": f, "object_state": st[0] if st else None} for p, f, *st in steps]}]}


def log_for(steps, values, first=100):
    """player.csv as a dict: each step's frames get its value, one frame early (the capture's lag)."""
    out, f = {}, first
    for (p, n, *_), v in zip(steps, values):
        for t in range(n):
            out[f - q.PF_LAG + t] = v
        f += n
    return out


def test_walk_then_jump_are_separate_sequences():
    steps = [(0, 4), (1, 4), (0, 4), (1, 4), (2, 10)]
    rec = record(steps=steps)
    r = q.build_sequences(rec, {"player_land_small": log_for(steps, [0x3E, 0x3F, 0x3E, 0x3F, 0x40])})
    by = {s["action"]: s for s in r["sequences"]}
    assert set(by) == {"walk", "jump"}
    assert by["walk"]["kind"] == "cycle" and by["walk"]["poses"] == [0, 1] and by["jump"]["kind"] == "hold"


def test_value_the_reference_does_not_name_leaves_action_null():
    steps = [(0, 4), (1, 4), (0, 4), (1, 4)]
    r = q.build_sequences(record(steps=steps), {"player_land_small": log_for(steps, [0x70, 0x71, 0x70, 0x71])})
    assert all(s["action"] is None for s in r["sequences"])


def test_swim_values_need_a_water_run():
    assert q.value_actions(0x46, "small", water=False) == {}
    assert "swim" in q.value_actions(0x46, "small", water=True)


def test_missing_log_is_reported_not_guessed():
    steps = [(0, 4), (1, 4)]
    r = q.build_sequences(record(steps=steps), {})
    assert r["notes"] and all(s["action"] is None for s in r["sequences"])


def test_orientation_splits_sequences():
    steps = [(0, 4), (1, 4), (3, 4), (3, 4)]
    r = q.build_sequences(record(steps=steps), {"player_land_small": log_for(steps, [0x3E, 0x3F, 0x3E, 0x3F])})
    assert {s["orientation"] for s in r["sequences"]} == {"native", "mirrored"}


def test_enemy_states_split():
    steps = [(0, 4, "normal"), (1, 4, "normal"), (2, 4, "killed"), (2, 4, "killed")]
    rec = record("object", "GOOMBA", steps=steps)
    rec["animations"][0]["run"] = "r"
    r = q.build_sequences(rec)
    assert sorted(tuple(s["object_states"]) for s in r["sequences"]) == [("killed",), ("normal",)]


def test_entries_without_sequence_are_listed():
    out = q.build_all([{"owner": "object", "name": "THWOMP", "poses": [1], "animations": []}])
    assert out["without_sequence"][0]["name"] == "THWOMP" and out["summary"]["records"] == 0


def test_export_uses_split_cycles(tmp_path):
    lib = make_library(tmp_path / "lib")
    detail = json.loads((lib / "sprites" / "catalogue.json").read_text())
    seqs = q.build_all(detail)
    seqs["records"][0]["sequences"] = [{**s, "kind": "cycle"} for s in seqs["records"][0]["sequences"]]
    summary = animbundle.export_all_bundles(lib, tmp_path / "out", sequences=seqs)
    assert summary["bundles"] >= 1
    b = json.loads(next((tmp_path / "out").glob("*/bundle.json")).read_text())
    assert "split" in b["extra"] and b["extra"]["split"]["orientation"] in ("native", "mirrored")
    assert (tmp_path / "out" / "classification.json").is_file()


def motion_for(steps, flips, xvels, first=100):
    out, f = {}, first
    for (p, n, *_), fl, xv in zip(steps, flips, xvels):
        for t in range(n):
            out[f - q.PF_LAG + t] = (fl, xv, 0)
        f += n
    return out


def test_facing_and_standing_come_from_the_motion_log():
    steps = [(0, 30), (0, 4), (1, 4), (0, 4), (1, 4), (0, 4), (1, 4), (2, 4), (3, 4), (2, 4), (3, 4)]
    vals = [0x3E] + [0x3E, 0x3F] * 3 + [0x3E, 0x3F, 0x3E, 0x3F]
    flips = [0x40] * 7 + [0x00] * 4
    xvel = [0] + [10] * 6 + [-10] * 4
    rec = record(steps=steps, poses=[pose(), pose(), pose(), pose()])
    r = q.build_sequences(rec, {"player_land_small": log_for(steps, vals)},
                          motion={"player_land_small": motion_for(steps, flips, xvel)})
    got = {(s["action"], s["orientation"]) for s in r["sequences"]}
    assert ("stand", "right") in got and ("walk", "right") in got and ("walk", "left") in got
    assert all(s["orientation_basis"] == "Player_FlipBits" for s in r["sequences"])


def test_older_log_without_motion_columns_gives_none(tmp_path):
    p = tmp_path / "player.csv"
    p.write_text("frame,player_frame,suit,kuribo\n1,62,0,0\n")
    assert q.read_player_motion(p) is None
    p.write_text("frame,player_frame,suit,kuribo,flipbits,xvel,inair\n1,62,0,0,64,246,0\n")
    assert q.read_player_motion(p) == {1: (64, -10, 0)}
    assert q.facing_of(0x40) == "right" and q.facing_of(0) == "left"


def test_tail_attack_stays_one_sequence_across_its_two_turns():
    """The game flips facing twice inside one 18-frame tail attack (Player_TailAttackAnim); it must not be cut at each flip."""
    steps = [(0, 3), (1, 4), (2, 4), (1, 4), (0, 3)]
    rec = record(name="raccoon", steps=steps)
    log = log_for(steps, [0x03, 0x03, 0x04, 0x03, 0x05])
    motion = {t: (0x40 if i in (0, 1, 4) else 0x00, 0, 0) for i, t in enumerate(sorted(log))}
    # facing right for the first 7 and last 3 frames, left in between
    ts = sorted(log)
    motion = {t: (0x00 if 7 <= i < 15 else 0x40, 0, 0) for i, t in enumerate(ts)}
    r = q.build_sequences(rec, {"player_land_small": log}, motion={"player_land_small": motion})
    atk = [s for s in r["sequences"] if s["action"] == "tail-attack"]
    assert len(atk) == 1 and sum(x["frames"] for x in atk[0]["steps"]) == 18


def test_long_cycles_are_not_cut_at_24_steps():
    steps = [(i % 2, 2) for i in range(60)]
    rec = record(steps=steps)
    r = q.build_sequences(rec, {"player_land_small": log_for(steps, [0x3E, 0x3F] * 30)})
    cyc = [s for s in r["sequences"] if s["kind"] == "cycle"][0]
    assert len(cyc["steps"]) == 60


def test_missing_facing_of_a_tail_attack_is_derived_by_mirroring():
    seq = {"kind": "cycle", "action": "tail-attack", "action_basis": "reference-equate", "orientation": "right", "orientation_basis": "Player_FlipBits",
           "player_frames": ["0x03"], "object_states": [], "occurrences": 4, "poses": [0, 1], "id": "raccoon.01",
           "steps": [{"pose": 0, "frames": 3}, {"pose": 1, "frames": 4}], "exemplar": {"run": "r", "first_frame": 10, "frames": 7}}
    out = q.as_stretches({"owner": "player", "name": "raccoon", "sequences": [seq]})
    assert [s["_split"]["orientation"] for s in out] == ["right", "left"]
    assert out[1]["_mirror"] and out[1]["steps"] == out[0]["steps"] and out[1]["_split"]["derived_from"] == "raccoon.01"
    both = q.as_stretches({"owner": "player", "name": "x", "sequences": [seq, {**seq, "id": "x.1", "orientation": "left"}]})
    assert len(both) == 2 and not any(s.get("_mirror") for s in both)
    assert len(q.as_stretches({"owner": "object", "name": "x", "sequences": [seq]})) == 1


def object_record(name, stretches, n_poses=6):
    return {"owner": "object", "name": name, "id": 9, "poses": [pose() for _ in range(n_poses)],
            "animations": [{"run": f"r{i}", "slot": 0, "first_frame": 100, "frames": sum(f for _, f in st),
                            "steps": [{"pose": p, "frames": f, "object_state": "normal"} for p, f in st]}
                           for i, st in enumerate(stretches)]}


def test_second_stretch_with_other_poses_becomes_a_variant():
    a = [(0, 8), (1, 8), (0, 8), (1, 8)]
    b = [(2, 4), (3, 4), (2, 4), (3, 4)]
    r = q.build_sequences(object_record("THING", [a, b]))
    covered = {p for s in r["sequences"] for p in s["poses"]}
    assert covered == {0, 1, 2, 3} and sorted(s["variant"] for s in r["sequences"]) == [0, 1]


def test_stretch_adding_no_pose_is_not_a_variant():
    a = [(0, 8), (1, 8), (0, 8), (1, 8)]
    r = q.build_sequences(object_record("THING", [a, a]))
    assert len(r["sequences"]) == 1


def test_walker_named_only_when_capture_matches_the_routine():
    good = [(0, 8), (1, 8), (0, 8), (1, 8)]
    bad = [(0, 3), (1, 3), (0, 3), (1, 3)]
    assert q.build_sequences(object_record("REDTROOPA", [good]))["sequences"][0]["action"] == "walk"
    assert q.build_sequences(object_record("REDTROOPA", [bad]))["sequences"][0]["action"] is None
    assert q.build_sequences(object_record("MYSTERY", [good]))["sequences"][0]["action"] is None


def test_object_titles_are_descriptive_not_unlabelled():
    st = q.as_stretches(q.build_sequences(object_record("THING", [[(0, 8), (1, 8), (0, 8), (1, 8)]])))
    assert st and "unlabelled" not in st[0]["_split"]["title"] and "poses" in st[0]["_split"]["title"]


def test_short_object_sequences_are_exported():
    r = q.build_sequences(object_record("THING", [[(0, 8), (1, 30)]]))
    assert q.as_stretches(r)


def test_closed_loop_cuts_to_where_the_stretch_returns_to_its_first_pose():
    steps = [{"pose": p, "frames": 4} for p in (3, 0, 1, 0, 1, 0, 1, 2)]
    i, j = q.closed_loop(steps)
    assert steps[j]["pose"] == steps[i]["pose"] and j > i + 1
    assert q.closed_loop([{"pose": 0, "frames": 4}, {"pose": 1, "frames": 4}, {"pose": 2, "frames": 4}]) is None


def test_open_object_cycle_is_trimmed_and_the_trim_recorded():
    st = [(3, 4), (0, 4), (1, 4), (0, 4), (1, 4), (0, 4), (1, 4), (2, 4)]
    out = q.as_stretches(q.build_sequences(object_record("THING", [st])))
    assert out and out[0]["_split"]["loop_trim"] and out[0]["steps"][0]["pose"] == out[0]["steps"][0]["pose"]
    assert out[0]["steps"][0]["pose"] in (0, 1)
