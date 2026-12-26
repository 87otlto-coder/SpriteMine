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
