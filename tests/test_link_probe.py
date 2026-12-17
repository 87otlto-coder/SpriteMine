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


def test_attempts_drop_the_player_above_the_entrance():
    tries = list(probe.attempts({"x": 10, "y": 20, "entry": "vertical"}))
    assert tries[0] == (176, 272, "down") and tries[3] == (168, 320, "up,a") and len(tries) == 6
    assert [(t[0], t[2]) for t in probe.attempts({"x": 10, "y": 20, "entry": "door"})] == [(160, "up"), (164, "up"), (156, "up")]
    assert next(probe.attempts({"x": 10, "y": 20, "entry": "door"}))[1] == 320
    assert [t[2] for t in probe.attempts({"x": 10, "y": 20, "entry": "horizontal"})] == ["right", "left"]
