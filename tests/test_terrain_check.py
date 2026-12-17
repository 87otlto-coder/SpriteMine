import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m5_objects"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m4_levels"))
import asset_enemies as ae  # noqa: E402
import native_check  # noqa: E402
import terrain_check as tc  # noqa: E402

REGULAR, PLANT = [0x60, 0x62, 0x64, 0x66], [0x60, 0x3E, 0x06]


def test_pass_needs_every_pixel_and_reports_how_much_was_seen():
    assert tc.status(100, 100, 3, 60, 100) == "passed"
    assert tc.status(100, 99, 3, 100, 100) == "failed"
    assert tc.status(100, 100, 3, 49, 100) == "passed_partly_seen"
    assert tc.status(0, 0, 0, 0, 100) == "not_compared"


def test_animation_pages_follow_the_tileset():
    assert ae.animation_pages(1, 0x60, REGULAR, PLANT) == (REGULAR, 8)
    assert ae.animation_pages(10, 0x6A, REGULAR, PLANT) == ([0x6A], 4)
    assert ae.animation_pages(10, 0x70, REGULAR, PLANT) == ([0x70, 0x72, 0x74], 4)
    assert ae.animation_pages(7, 0x5C, REGULAR, PLANT) == ([0x5C], 8)
    assert ae.animation_pages(5, 0x60, REGULAR, PLANT) == (PLANT, 8)


def test_table_lists_errors_and_shares():
    rows = [{"level": "A", "world": 1, "status": "passed", "compared": 10, "equal": 10, "frames": 1, "cells_seen": 1,
             "cells": 2, "random_cells_excluded": 0}, {"level": "B", "world": 2, "error": "no capture"}]
    text = tc.table(rows)
    assert "100.000%" in text and "no capture" in text


def test_later_captures_replace_earlier_ones(tmp_path):
    levels = tmp_path / "levels" / "world1"
    levels.mkdir(parents=True)
    for name in ("a", "b", "empty"):
        objects = [] if name == "empty" else [{"x": 1, "y": 1}]
        (levels / f"{name}.json").write_text('{"name": "%s", "object_lists": [{"objects": %s}]}' % (name, str(objects).replace("'", '"')))
    first, second = tmp_path / "one", tmp_path / "two"
    for folder in (first / "a", first / "b", second / "b"):
        folder.mkdir(parents=True)
        (folder / "tile_mem.bin").write_bytes(b"")
    jobs = tc.jobs_for(tmp_path / "levels", [first, second], [])
    assert [(p.stem, c) for p, c in jobs] == [("a", first / "a"), ("b", second / "b")]


def _capture(folder, at_load, frames):
    folder.mkdir()
    if at_load is not None:
        (folder / "palette.bin").write_bytes(at_load)
    rows = ["frame,capture,scroll_x,scroll_y,raster"]
    for n, data in enumerate(frames, 1):
        rows.append(f"{n},c{n:03d},0,0,0")
        (folder / f"c{n:03d}_pal.bin").write_bytes(data)
    (folder / "frames.csv").write_text("\n".join(rows) + "\n")
    return folder


def test_palette_change_looks_at_shown_background_entries_only(tmp_path):
    base = bytes(range(32))
    hidden = bytearray(base)
    hidden[4], hidden[8], hidden[12], hidden[17] = 60, 61, 62, 63          # never shown, or a sprite colour
    assert tc.palette_change(_capture(tmp_path / "a", base, [base, bytes(hidden)])) == ("unchanged", [])
    moved = bytearray(base)
    moved[7] = 39
    status, records = tc.palette_change(_capture(tmp_path / "b", base, [base, bytes(moved), bytes(moved)]))
    assert status == "changed"
    assert records == [{"entries_index_load_now": [[7, 7, 39]], "captures": ["c002", "c003"]}]


def test_a_fade_out_is_told_apart_and_frames_after_leaving_the_level_are_ignored(tmp_path):
    base = bytes([0x3C, 0x0F, 0x30, 0x27] * 8)
    faded = bytes([0x0C, 0x0F, 0x00, 0x0F] * 8)
    other = bytes([0x12] * 32)
    folder = _capture(tmp_path / "fade", base, [faded])
    assert tc.palette_change(folder)[0] == "faded"
    folder = _capture(tmp_path / "left", base, [base, other])
    (folder / "c002_mem.bin").write_bytes(b"gone")
    assert tc.palette_change(folder)[0] == "changed"
    assert tc.palette_change(folder, lambda memory: memory != b"gone") == ("unchanged", [])


def test_palette_of_an_older_capture_is_not_recorded(tmp_path):
    assert tc.palette_change(_capture(tmp_path / "old", None, [])) == ("not_recorded", [])


def test_a_running_p_switch_changes_the_second_background_bank_except_in_two_tilesets():
    assert native_check.pswitch_pages(1, (0x08, 0x09, 0x60, 0x61)) == (0x08, 0x09, 0x3E, 0x3F)
    for tileset in (5, 7):
        assert native_check.pswitch_pages(tileset, (0x08, 0x09, 0x60, 0x61)) == (0x08, 0x09, 0x60, 0x61)


def test_height_sweep_visits_every_height_and_ends_at_the_far_side():
    path = native_check.height_sweep(1280, [48, 200, 288])
    assert {y for _, y in path} == {48, 200, 288}
    assert path[:4] == [(24, 48), (960, 48), (960, 200), (24, 200)]
    assert path[-3:] == [(1256, 288), (1256, 200), (1256, 48)]
    even = native_check.height_sweep(640, [48, 288])
    assert even[:5] == [(24, 48), (320, 48), (320, 288), (24, 288), (320, 288)]


def test_plant_table_stops_at_the_limit_the_game_keeps_in_front_of_it():
    assert ae.plant_pages(bytes([9, 2, 0x60, 0x3E, 0x06]), 2) == [0x60, 0x3E]
