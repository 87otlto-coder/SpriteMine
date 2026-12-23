import json

import pytest
from PIL import Image

from spritemine import enemy_loops, terrain_anim


def picture(color, size=(64, 32), spot=None):
    im = Image.new("RGB", size, (10, 20, 30))
    if spot:
        im.paste(color, (spot[0], spot[1], spot[0] + 16, spot[1] + 16))
    return im


def test_animated_cells_counts_16_pixel_cells_that_differ():
    a, b = picture((0, 0, 0)), picture((200, 0, 0), spot=(16, 0))
    assert terrain_anim.animated_cells([a, b]) == 1
    c = picture((0, 200, 0), spot=(32, 16))
    assert terrain_anim.animated_cells([a, b, c]) == 2
    assert terrain_anim.animated_cells([a, a.copy()]) == 0


def test_compose_makes_a_closed_loop_of_the_page_cycle_with_game_timing():
    pages = [picture((200, 0, 0), spot=(0, 0)), picture((0, 200, 0), spot=(0, 0)), picture((200, 0, 0), spot=(0, 0)), picture((0, 0, 200), spot=(0, 0))]
    spec, files, report = terrain_anim.compose("T", pages, 8, still=pages[0])
    assert report["animated"] and report["steps"] == 4 and report["distinct_pictures"] == 3 and report["animated_cells"] == 1
    assert report["still_matches_a_page"] is True and report["cycle_game_frames"] == 32
    frames = spec["sequences"]["terrain"]["frames"]
    assert len(frames) == 4 and sum(f["duration_ms"] for f in frames) == spec["duration_ms"] == enemy_loops.ms(32)
    assert frames[0]["path"] == frames[2]["path"] and len(files) == 3         # equal pictures share one data file
    assert spec["entities"][0]["id"] == "foreground-terrain" and spec["version"] == 5
    assert spec["background"]["path"] == frames[0]["path"]


def test_a_level_with_no_animated_tiles_gets_no_scene():
    page = picture((200, 0, 0), spot=(0, 0))
    spec, files, report = terrain_anim.compose("T", [page, page.copy()], 8)
    assert spec is None and files == {} and report["animated"] is False and report["animated_cells"] == 0


def test_a_still_that_is_not_one_of_the_pages_is_reported():
    pages = [picture((200, 0, 0), spot=(0, 0)), picture((0, 200, 0), spot=(0, 0))]
    _, _, report = terrain_anim.compose("T", pages, 4, still=picture((9, 9, 9)))
    assert report["still_matches_a_page"] is False


def test_bad_input_is_refused():
    with pytest.raises(ValueError):
        terrain_anim.compose("T", [], 8)
    with pytest.raises(ValueError):
        terrain_anim.compose("T", [picture((0, 0, 0)), picture((0, 0, 0), size=(32, 32))], 8)


def test_bundle_writer_takes_a_label_and_note(tmp_path):
    pages = [picture((200, 0, 0), spot=(0, 0)), picture((0, 200, 0), spot=(0, 0))]
    spec, files, _ = terrain_anim.compose("T", pages, 8)
    source = {"catalog_entry": "level:terrain-animated:T", "part": "terrain-animated"}
    enemy_loops.write_composed_bundle(tmp_path / "b", "T", spec, files, terrain_anim.picture_bytes(pages[0]), source, label="rendered", note="n")
    doc = json.loads((tmp_path / "b" / "bundle.json").read_text("utf-8"))
    assert doc["label"] == "rendered" and doc["note"] == "n" and doc["extra"]["composed_scene"] == "scene/scene.json"
    assert (tmp_path / "b" / "scene" / "scene.json").exists()
