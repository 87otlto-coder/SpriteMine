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


def test_attempts_drop_the_player_above_the_entrance():
    tries = list(probe.attempts({"x": 10, "y": 20, "entry": "vertical"}))
    assert tries[0] == (176, 272, "down") and len(tries) == 3
    assert [t[2] for t in probe.attempts({"x": 10, "y": 20, "entry": "door"})] == ["up"] * 3
    assert [t[2] for t in probe.attempts({"x": 10, "y": 20, "entry": "horizontal"})] == ["right", "left"]
