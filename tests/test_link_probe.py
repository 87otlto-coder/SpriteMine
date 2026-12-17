"""Synthetic tests for the link probe's comparison logic. No emulator, ROM or reference needed."""
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "link_probe", Path(__file__).resolve().parent.parent / "tools" / "m4_levels" / "link_probe.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


def row(**kw):
    base = dict.fromkeys(probe.WATCH, 0)
    base.update(kw)
    return base


def junction_rows():
    return [row(), row(Level_PipeMove=0x0D), row(Level_PipeMove=0x0D, Level_JctCtl=3),
            row(Level_JctCtl=3), row(Level_JctCtl=0, Level_LayPtrOrig_AddrL=0x93, Level_LayPtrOrig_AddrH=0xBC,
                                     Level_Tileset=1, Player_X=0x88, Player_Y=0xF0, Level_PipeExitDir=2)]


EDGE = {"type": "alt_area", "arrival": {"x": 0x88, "x_hi": 0, "layout_address": 0xBC93, "tileset": 1,
                                        "exit_direction_code": 2}}


def test_observe_reports_the_junction_the_game_completed():
    seen = probe.observe(junction_rows())
    assert seen["pipe_or_door_entered"] and seen["level_jct_ctl_values"] == [3] and not seen["exit_to_map"]
    assert seen["after"]["layout_address"] == 0xBC93 and seen["after"]["x"] == 0x88


def test_judge_matches_and_flags_differences():
    seen = probe.observe(junction_rows())
    assert probe.judge(EDGE, seen)["verdict"] == "match"
    wrong = dict(EDGE, arrival=dict(EDGE["arrival"], x=0x10))
    result = probe.judge(wrong, seen)
    assert result["verdict"] == "differs" and not result["checks"]["x"]


def test_exit_to_map_and_probe_failure():
    rows = [row(), row(Level_PipeMove=5), row(Level_JctCtl=1, Level_ExitToMap=1)]
    assert probe.judge({"type": "exit_to_map"}, probe.observe(rows))["verdict"] == "match"
    assert probe.judge({"type": "exit_to_map"}, probe.observe([row(), row()]))["verdict"] == "not_entered"
    assert probe.judge({"type": "alt_area"}, probe.observe(rows))["verdict"] == "differs"


def test_entering_is_a_door_junction_or_a_pipe_movement_that_begins():
    door = [row(), row(Level_JctCtl=3), row()]
    assert probe.observe(door)["pipe_or_door_entered"]
    leaving_the_start_pipe = [row(Level_PipeMove=0x83), row(), row()]
    assert not probe.observe(leaving_the_start_pipe)["pipe_or_door_entered"]


def test_an_exit_long_after_the_junction_is_not_the_entrance_exiting():
    fell = [row(), row(Level_JctCtl=1), row(Level_JctCtl=1), row(), row(), row(), row(Level_ExitToMap=1)]
    seen = probe.observe(fell)
    assert not seen["exit_to_map"] and seen["after"]
    assert probe.judge({"type": "exit_to_map"}, seen)["verdict"] == "differs"


def test_retry_takes_only_unentered_entrances_and_keeps_the_first_verdict():
    def result(x, verdict, link="alt_area"):
        return {"prg_offset": 1, "tileset": 2, "link": link, "trigger": {"x": x, "y": 3, "entry": "door"},
                "verdict": verdict}
    earlier = [result(1, "match"), result(2, "not_entered"), result(3, "not_entered", "big_question_return")]
    keys = probe.retry_keys({}, {"rom_sha256": probe.inventory.ROM_SHA256, "results": earlier})
    assert keys == {(1, 2, "alt_area", 2, 3, "door")}
    merged = probe.merge_retry(earlier, [result(2, "match")])
    assert [(r["verdict"], r["original_verdict"], r["mode"]) for r in merged] == [
        ("match", "match", "drop"), ("match", "not_entered", "star_drag"),
        ("not_entered", "not_entered", "drop")]


def test_merge_keeps_a_decided_verdict_and_adds_new_entrances_with_their_history():
    def result(x, verdict):
        return {"prg_offset": 1, "tileset": 2, "link": "alt_area", "trigger": {"x": x, "y": 3, "entry": "door"},
                "verdict": verdict, "tries": [x]}
    merged = probe.merge_retry([result(1, "match"), result(2, "not_entered")],
                               [result(1, "not_entered"), result(2, "match"), result(9, "match")], "ride")
    assert [r["verdict"] for r in merged] == ["match", "match", "match"]
    assert merged[1]["history"] == [{"mode": "drop", "verdict": "not_entered", "tries": [2]}]
    assert merged[2]["original_verdict"] == "not_probed" and merged[2]["mode"] == "ride"


def test_ceiling_pipes_are_also_tried_from_below_and_switches_are_walked_to():
    below = list(probe.below_attempts({"x": 10, "y": 4, "entry": "vertical"}))
    assert below[0] == (168, 96, "up,a", 0) and {t[3] for t in below} == {0, 16} and len(below) == 18
    assert list(probe.below_attempts({"x": 10, "y": 4, "entry": "door"})) == []
    grid = [[0] * 40 for _ in range(12)]
    grid[5][30], grid[8][4] = 0xF2, 0x70
    steps = probe.switch_stages(grid, 0xF2, 0x70, {"x": 28, "y": 5})
    assert steps == ["480,32,-,walk;480,32,-,switch", "64,160,-,walk;64,160,a,200;64,64,-,switch"]
    assert [t[2] for t in probe.attempts({"x": 10, "y": 20, "entry": "p_switch_door"})] == ["up"] * 3


def test_lift_tries_come_down_beside_a_ceiling_pipe_before_sliding_under_it():
    tries = list(probe.lift_attempts({"x": 10, "y": 4, "entry": "vertical"}))
    assert len(tries) == 9 and tries[0] == (168, 72, "up", 0, "0,64,-,walk;120,64,-,walk;120,72,-,walk")
    assert list(probe.lift_attempts({"x": 10, "y": 4, "entry": "horizontal"})) == []


def test_a_missed_transit_mouth_is_tried_from_underneath_or_from_above_the_level():
    ceiling = {"x": 10, "y": 4, "entry": "vertical"}
    assert list(probe.transit_retry_attempts(ceiling)) == list(probe.below_attempts(ceiling))
    top = list(probe.transit_retry_attempts({"x": 4, "y": 0, "entry": "vertical"}))
    assert len(top) == 9 and top[0] == (72, -32, "down", 0)
    assert list(probe.transit_retry_attempts({"x": 4, "y": 4, "entry": "horizontal"})) == []


def test_each_mode_takes_its_own_entrances_and_object_lists_are_read():
    node = {"prg_offset": 1, "tileset": 2, "vertical": False, "label": "A"}
    tall = {"prg_offset": 2, "tileset": 2, "vertical": True, "label": "B"}
    edge = lambda offset, entry: {"type": "alt_area", "from": [offset, 2], "trigger": {"entry": entry}}
    links = {"nodes": [node, tall], "edges": [edge(1, "vertical"), edge(2, "door"), edge(1, "p_switch_door")]}
    taken = {mode: [(j["node"]["label"], j["edge"]["trigger"]["entry"]) for j in probe.probe_jobs(links, set(), set(), mode)]
             for mode in ("drop", "vertical", "pswitch_door")}
    assert taken == {"drop": [("A", "vertical")], "vertical": [("B", "door")], "pswitch_door": [("A", "p_switch_door")]}
    assert probe.object_ids(bytes([9, 0x01, 0xD3, 5, 6, 0x08, 1, 2, 0xFF]), 1) == [0xD3, 0x08]


def test_a_chained_return_has_to_restore_the_area_it_left():
    rows = [row(LevelJctBQ_Flag=1), row(LevelJctBQ_Flag=1, Level_JctCtl=2),
            row(Level_Tileset=3, Level_LayPtrOrig_AddrL=0x34, Level_LayPtrOrig_AddrH=0x12)]
    edge = {"type": "big_question_return", "arrival": {}, "origin": {"layout_address": 0x1234, "tileset": 3}}
    result = probe.judge(edge, probe.observe(rows))
    assert result["verdict"] == "match" and result["checks"]["left_big_question_area"]
    assert probe.judge(dict(edge, origin={"layout_address": 0x1234, "tileset": 9}), probe.observe(rows))["verdict"] == "differs"


def test_a_transit_pipe_records_where_the_game_put_the_player_out():
    entering, moving = 5 << 2 | 2, 0x82
    rows = [row(), row(Level_PipeMove=entering), row(Level_PipeMove=moving), row(Player_XHi=1, Player_X=32, Player_Y=64),
            row(Player_XHi=1, Player_X=40, Player_Y=64)]
    result = probe.judge_transit(rows)
    assert result["verdict"] == "match" and result["far_end"]["tile"] == [18, 4] and result["pipe_actions"] == [5]
    assert probe.judge_transit(rows[:3])["entered_but_not_out"]
    assert probe.judge_transit([row(), row()])["verdict"] == "not_entered"
    # a stale screen byte on the first frame out is skipped, and a death long after the exit is not the pipe's doing
    late = rows[:3] + [row(Player_XHi=76)] + [row(Player_XHi=1, Player_X=32)] * 40 + [row(Level_ExitToMap=1)]
    result = probe.judge_transit(late)
    assert result["verdict"] == "match" and result["far_end"]["pixel"][0] == 288
    outside = probe.judge_transit(rows, (288, 432))
    assert outside["verdict"] == "not_entered" and outside["came_out_outside_the_map"]
    exit_pipe = [row(), row(Level_PipeMove=1 << 2 | 2), row(Level_JctCtl=1), row()]
    assert probe.judge_transit(exit_pipe)["verdict"] == "differs"


def test_the_return_pipe_is_reached_through_a_pipe_arriving_on_its_screen():
    node = {"prg_offset": 7, "tileset": 14}
    into = {"type": "big_question_area", "to": [7, 14], "from": [1, 2], "arrival": {"x_hi": 3},
            "trigger": {"x": 4, "y": 5}, "world": 1}
    entered = {"link": "big_question_area", "verdict": "match", "prg_offset": 1, "tileset": 2,
               "trigger": {"x": 4, "y": 5}, "tries": [{"verdict": "not_entered"}, {"verdict": "match", "start": [1, 2]}]}
    links = {"edges": [into]}
    assert probe.via_entrance(links, [entered], node, {"screen": 3})[:2] == (into, entered["tries"][1])
    assert "no decoded pipe" in probe.via_entrance(links, [entered], node, {"screen": 4})[2]
    assert "not entered themselves" in probe.via_entrance(links, [dict(entered, verdict="not_entered")], node, {"screen": 3})[2]


def test_frames_before_the_player_is_placed_are_not_judged():
    rows = [row(Level_JctCtl=3, placed=0), row(placed=1), row(placed=1)]
    assert not probe.observe(rows)["pipe_or_door_entered"]


def test_attempts_drop_the_player_above_the_entrance():
    tries = list(probe.attempts({"x": 10, "y": 20, "entry": "vertical"}))
    assert tries[0] == (176, 272, "down") and tries[3] == (168, 320, "up,a") and len(tries) == 6
    assert [(t[0], t[2]) for t in probe.attempts({"x": 10, "y": 20, "entry": "door"})] == [(160, "up"), (164, "up"), (156, "up")]
    assert next(probe.attempts({"x": 10, "y": 20, "entry": "door"}))[1] == 320
    assert [t[2] for t in probe.attempts({"x": 10, "y": 20, "entry": "horizontal"})] == ["right", "left"]
