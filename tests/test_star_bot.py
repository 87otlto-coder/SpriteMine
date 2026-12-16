import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m5_objects"))
import star_bot  # noqa: E402


def test_waypoints_pass_every_entry_in_scroll_order():
    objects = [{"x": 30, "y": 20}, {"x": 5, "y": 2}]
    path = star_bot.waypoints(objects, 1024, 432, False)
    assert path[0] == (24, 368) and path[-1] == (1000, 368)
    assert path[1:3] == [(80, 48), (480, 320)]
    assert star_bot.waypoints(objects, 256, 960, True)[1] == (80, 48)


def test_appeared_matches_by_id_and_place():
    entry = {"x": 10, "y": 10, "id": 7}
    rows = [(1, [(0, 7, 160, 160)]), (2, [(1, 8, 160, 160)]), (3, [(2, 7, 170, 170)])]
    assert star_bot.appeared(rows, entry, (32, 48)) == 3
    assert star_bot.appeared(rows[:2], entry, (32, 48)) is None


def test_camera_reach_ignores_the_junk_rows_before_loading():
    cameras = [(0, 0, 8192), (100, 0, 90), (1616, 239, 3000)]
    assert star_bot.camera_reach([], cameras, False) == 1872
