"""write_library leaves shapes drawn from another object's tiles out of the library."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_tool():
    sys.path.insert(0, str(ROOT / "tools" / "m4_levels"))
    sys.path.insert(0, str(ROOT / "src"))
    spec = importlib.util.spec_from_file_location("sprite_run_tool", ROOT / "tools" / "m4_sprites" / "sprite_run.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def pose(seen=10):
    sprites = ((0, 0, 0x100, 0x110, 0, (1, 2, 3)),)
    return {"sprites": sprites, "seen": seen, "run": "r", "frame": 1, "checked": 1, "wrong": 0, "runs": {"r"},
            "colours": {(1,): [seen, sprites]}, "states": {2: seen}, "frames": {}, "shape": "x"}


def test_wrong_bank_shapes_are_counted_but_not_in_the_library(tmp_path):
    tool = load_tool()
    library = {
        (("object", 0x70), "a"): pose(),
        (("wrong_bank", 0x70), "b"): pose(),
        (("wrong_bank", 0x6D), "c"): pose(),
    }
    catalogue, not_shown = tool.write_library(library, tmp_path, bytes([0xFF] * 0x400), bytes(192),
                                              {0x70: "BUZZYBEATLE", 0x6D: "BULLETBILL"})
    assert [c["owner"] for c in catalogue] == ["object"] and len(catalogue[0]["poses"]) == 1
    assert not_shown["wrong_bank_poses"] == 2
    assert not_shown["wrong_bank_drawn_for"] == ["BULLETBILL", "BUZZYBEATLE"]
    assert not list((tmp_path / "sheets").glob("wrong_bank*"))
