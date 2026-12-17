import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m5_objects"))
import asset_enemies as ae  # noqa: E402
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
