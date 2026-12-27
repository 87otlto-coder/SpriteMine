"""Synthetic inputs only. Private ROM coverage is documented separately."""
import io
import json
from pathlib import Path
import zipfile

from PIL import Image
import pytest

from spritemine.smb1 import ROM_SHA
from spritemine.smb1 import __main__ as extractor
from spritemine.smb1.library import animation, publish
from spritemine.workbench_model import Library


def test_reject_other_game_and_ambiguous_zip(tmp_path):
    rom = tmp_path / "other.nes"
    rom.write_bytes(b"NES\x1a" + bytes([1]) + bytes(11 + 16384))
    with pytest.raises(ValueError, match="Unsupported SMB1"):
        extractor.read_image(rom)
    path = tmp_path / "games.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.write(rom, "a.nes")
        z.write(rom, "b.nes")
    with pytest.raises(ValueError, match="exactly one"):
        extractor.read_image(path)


def test_preview_preserves_transparency_and_timing():
    strip = Image.new("RGBA", (4, 2))
    strip.putpixel((0, 0), (255, 0, 0, 255))
    data = animation(strip, dict(w=2, h=2, seq=[[0, 2], [1, 1]], kind="Loop"))
    with Image.open(io.BytesIO(data)) as im:
        assert im.n_frames == 2 and im.info["loop"] == 0
        assert im.getpixel((0, 0))[-1] == 255
        assert im.info["duration"] == 33
        im.seek(1)
        assert im.getpixel((0, 0))[-1] == 0
        assert im.info["duration"] == 17


def test_worker_resources():
    root = Path(extractor.__file__).parent
    inputs = json.loads((root / "inputs.json").read_text())
    assert len(inputs) == 133
    assert all(set(r) <= {"screens", "pad", "suit", "enemy", "rules"} for r in inputs.values())
    for path in ("states.lua", "capture.lua", "environments/panorama.lua",
                 "environments/atlas.html", "actors.html", "viewer.html"):
        assert (root / path).is_file()


def test_smb1_library_identity(tmp_path):
    import base64
    products = ["inventory.json", "SMB1.html", "actors.html", "atlas.html"]
    for product in products:
        (tmp_path / product).write_text("{}")
    (tmp_path / "actors").mkdir()
    (tmp_path / "Environments").mkdir()
    png = io.BytesIO()
    Image.new("RGBA", (2, 2)).save(png, "PNG")
    pixels = base64.b64encode(png.getvalue()).decode()
    clip = dict(actor="Test", action="Stand", group="Test", kind="Pose", staged=True,
                a=0, b=1, src="test", png=pixels, seq=[[0, 2]])
    actors = dict(rom=ROM_SHA, clips=[clip], runs={"test": {"enemy": None}}, format="test")
    row = dict(stage="1-1", area="01", page=0, label="Test", offset=0, key="a", kind="Level")
    atlas = dict(rom=ROM_SHA, assets={"a": pixels}, rows=[row], palette="test")
    (tmp_path / "actors/archive.json").write_text(json.dumps(actors))
    (tmp_path / "Environments/atlas.json").write_text(json.dumps(atlas))
    publish(tmp_path, tmp_path / "out", products, ROM_SHA)
    library = Library(tmp_path / "out")
    assert len(library.entries) == 2
    for key, entry in library.entries.items():
        ref = library.reference(key, entry["files"][0]["path"])
        assert ref["game"] == "smb1"
        assert library.resolve(ref).read_bytes() == png.getvalue()


def test_bridge_groups_actions_by_actor_and_keeps_ticks_and_loops(tmp_path):
    from spritemine import animbundle
    from spritemine.smb1 import bridge as smb1_bridge
    from spritemine.unified.catalog import Builder

    library = tmp_path / "library"
    builder = Builder(library, rom_sha256=ROM_SHA)
    strip = Image.new("RGBA", (4, 2))
    strip.putpixel((0, 0), (255, 0, 0, 255))
    png = io.BytesIO()
    strip.save(png, "PNG")
    for i, (action, kind) in enumerate([("Walk", "Loop"), ("Jump", "Sequence"), ("Run", "Loop")]):
        actor, group = ("Small Mario", "Mario") if action == "Run" else ("Bowser", "Enemies")
        clip = dict(actor=actor, action=action, group=group, kind=kind, staged=True, note="",
                    w=2, h=2, seq=[[0, 3], [1, 6]])
        files = [builder.write(png.getvalue(), f"sprites/animations/{i:03}.png"),
                 builder.write(json.dumps(clip).encode(), f"sprites/timing/{i:03}.json")]
        builder.add(f"sprite:smb1:{i:03}", "sprites", "animation", actor + " / " + action, "captured", files,
                    tags=[group, kind, "staged"], provenance=dict(stage="sprites", source_file="a"), meta=dict(actor=actor, object_id=45))
    builder.add("level:smb1:1-1-01-0", "levels", "panorama", "1-1 / Start", "composed",
                [builder.write(png.getvalue(), "levels/a.png")], tags=["Level", "World 1"],
                provenance=dict(stage="panoramas", source_file="a"), meta=dict(level="1-1"))
    builder.add("audio:smb1:FB-01", "audio", "music", "Music / Overworld", "captured",
                [builder.write(b"RIFF", "audio/a.wav")], tags=["Music", "Castle", "loop"], provenance=dict(stage="audio", source_file="a"),
                meta=dict(request="FB-01", rate=48000, samples=480, loop_start_sample=48, loop_end_sample=480))
    builder.finish(dict(game="smb1"))
    out = tmp_path / "bundles"
    summary = animbundle.export_all_bundles(library, out, parts=("sprites", "maps", "terrain", "audio"))
    assert summary["bundles"] == 5 and not summary["failed"]
    docs = [json.loads(p.read_text()) for p in sorted(out.glob("*/bundle.json"))]
    level, walk, jump, run = docs
    assert run["source"]["catalog_entry"] == "sprite:smb1:mario-small_mario"
    assert level["source"]["part"] == "stages" and len(level["frames"]) == 1
    assert walk["source"]["catalog_entry"] == jump["source"]["catalog_entry"] == "sprite:smb1:enemies-bowser"
    assert walk["name"] == "Bowser - Walk" and walk["extra"]["split"]["title"] == "Walk"
    assert [f["ticks"] for f in walk["frames"]] == [3, 6]
    assert walk["playback"]["loop"]["verified"] and not jump["playback"]["loop"]["enabled"]
    sound = json.loads(next(out.glob("*/sound.json")).read_text())
    assert sound["loop"]["record"]["loop"]["start_sample"] == 48
    classes = json.loads((out / "classification.json").read_text())
    assert classes["asset_ids"] == "stable"
    assert {k: v["category"] for k, v in classes["entries"].items()} == {
        "sprite:smb1:enemies-bowser": "boss", "sprite:smb1:mario-small_mario": "player", "level:smb1:1-1-01-0": "level", "audio:smb1:FB-01": "music"}
    row = dict(section="levels", tags=["Level", "World 1"], meta=dict(level="1-4"), id="x")
    assert classes["entries"]["sprite:smb1:enemies-bowser"]["subcategory"] == "Boss"
    assert smb1_bridge.classification(row)["subcategory"] == "Castle"
