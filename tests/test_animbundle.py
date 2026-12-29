"""animbundle/1 export from a small synthetic library (no ROM, no game art)."""
import hashlib
import json

import pytest
from PIL import Image

from spritemine import animbundle
from spritemine.cli import main


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def make_library(root, with_sequence=True, extra_pose=False):
    (root / "sprites" / "sheets").mkdir(parents=True)
    sheet = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
    sheet.paste((255, 0, 0, 255), (0, 0, 8, 8))        # pose 0: 8x8 red
    sheet.paste((0, 255, 0, 255), (10, 0, 20, 16))     # pose 1: 10x16 green
    sheet.paste((0, 0, 255, 255), (22, 0, 30, 8))      # pose 2 (only when extra_pose): 8x8 blue
    sheet.save(root / "sprites" / "sheets" / "s.png")
    detail = [{"owner": "object", "id": 1, "name": "TESTER", "sheet": "sheets/s.png",
               "animation": {"anchor": "bottom"},
               "animations": ([{"run": "r", "slot": 2, "first_frame": 10, "frames": 12,
                                "steps": [{"pose": 0, "frames": 4, "object_state": "normal"},
                                          {"pose": 1, "frames": 8, "object_state": "normal"}]}] if with_sequence else []),
               "poses": [{"sheet_rect": [0, 0, 8, 8]}, {"sheet_rect": [10, 0, 10, 16]}]
               + ([{"sheet_rect": [22, 0, 8, 8], "times_seen": 5}] if extra_pose else [])}]
    d = json.dumps(detail).encode()
    (root / "sprites" / "catalogue.json").write_bytes(d)
    sb = (root / "sprites" / "sheets" / "s.png").read_bytes()
    rom = "ab" * 32
    cat = {"schema": 2, "rom_sha256": rom, "entries": [{
        "id": "sprite:object:1:TESTER", "section": "sprites", "kind": "object", "name": "TESTER", "label": "captured",
        "files": [{"path": "sprites/sheets/s.png", "sha256": _sha(sb), "bytes": len(sb)}],
        "provenance": {"builder_commit": "deadbeef"}, "meta": {"object_id": 1, "detail": "sprites/catalogue.json"}}],
        "detail_files": [{"path": "sprites/catalogue.json", "sha256": _sha(d), "bytes": len(d)}]}
    (root / "catalog.json").write_text(json.dumps(cat))
    return root


def test_export_writes_timed_frames_and_provenance(tmp_path):
    lib = make_library(tmp_path / "lib")
    (folder,) = animbundle.export_sprite_bundles(lib, "TESTER", tmp_path / "out")
    b = json.loads((folder / "bundle.json").read_text())
    assert b["schema"] == "animbundle/1" and b["label"] == "captured"
    assert [f["ticks"] for f in b["frames"]] == [4, 8]
    assert b["canvas"] == {**b["canvas"], "width": 10, "height": 16}
    assert b["source"]["rom_sha256"] == "ab" * 32 and b["source"]["catalog_entry"] == "sprite:object:1:TESTER"
    assert b["playback"]["loop"]["verified"] is False
    for f in b["frames"]:
        data = (folder / f["file"]).read_bytes()
        assert _sha(data) == f["sha256"]
    first = Image.open(folder / b["frames"][0]["file"])
    assert first.size == (10, 16) and first.getpixel((1, 15)) == (255, 0, 0, 255) and first.getpixel((0, 0))[3] == 0
    assert b["frames"][0]["anchor"] == [5, 16]


def test_changed_library_file_is_refused(tmp_path):
    lib = make_library(tmp_path / "lib")
    (lib / "sprites" / "sheets" / "s.png").write_bytes(b"x")
    with pytest.raises(animbundle.BundleError, match="catalog hash"):
        animbundle.export_sprite_bundles(lib, "TESTER", tmp_path / "out")


def test_unknown_entry_and_no_sequence_are_explicit(tmp_path):
    lib = make_library(tmp_path / "lib", with_sequence=False)
    with pytest.raises(animbundle.BundleError, match="no sprite entry"):
        animbundle.export_sprite_bundles(lib, "NOPE", tmp_path / "out")
    with pytest.raises(animbundle.BundleError, match="no captured animation"):
        animbundle.export_sprite_bundles(lib, "TESTER", tmp_path / "out")


def test_cli(tmp_path, capsys):
    lib = make_library(tmp_path / "lib")
    assert main(["bundle", "export", "--library", str(lib), "--entry", "TESTER", "--out", str(tmp_path / "o")]) == 0
    assert (tmp_path / "o" / "sprite_object_1_TESTER.seq0" / "bundle.json").is_file()
    assert main(["bundle", "export", "--library", str(lib), "--entry", "X", "--out", str(tmp_path / "o2")]) == 2


def test_stills_export_one_frame_bundles_for_sprites_without_a_sequence(tmp_path):
    lib = make_library(tmp_path / "lib", with_sequence=False)
    plain = animbundle.export_all_bundles(lib, tmp_path / "a")
    assert plain["skipped"] and not plain["exported"]
    summary = animbundle.export_all_bundles(lib, tmp_path / "b", stills=True)
    assert not summary["skipped"] and summary["bundles"] == 2
    b = json.loads(sorted((tmp_path / "b").glob("*/bundle.json"))[0].read_text())
    assert len(b["frames"]) == 1 and b["extra"]["split"]["kind"] == "still" and "no animation" in b["note"]
    assert b["playback"]["loop"]["enabled"] is False


def test_a_pose_no_sequence_uses_gets_a_still_only_with_all_poses(tmp_path):
    lib = make_library(tmp_path / "lib", extra_pose=True)
    default = animbundle.export_all_bundles(lib, tmp_path / "a", stills=True)
    full = animbundle.export_all_bundles(lib, tmp_path / "b", stills=True, all_poses=True)
    assert default["bundles"] == 1 and full["bundles"] == 2
    titles = sorted(json.loads(p.read_text())["name"] for p in (tmp_path / "b").glob("*/bundle.json"))
    assert any("single pose 3 of 3" in t for t in titles)
