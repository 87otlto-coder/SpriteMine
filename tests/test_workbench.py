import copy

import pytest
from PIL import Image

from spritemine.unified.catalog import Builder
from spritemine.workbench_model import Library, Scene, new_scene, export_scene


def library(tmp_path):
    source = tmp_path / "actor.gif"
    frames = [Image.new("RGB", (2, 2), color) for color in ("red", "blue")]
    frames[0].save(source, save_all=True, append_images=frames[1:], duration=40, loop=0)
    builder = Builder(tmp_path / "library", rom_sha256="a" * 64)
    media = builder.copy(source, "sprites/actor.gif")
    builder.add("sprite:actor", "sprites", "sprite", "Actor", "captured", [media], provenance={"stage": "sprites", "source_file": "actor.gif"}, meta={"object_id": 1})
    builder.finish()
    return Library(builder.out)


def test_scene_closure_and_export(tmp_path):
    lib = library(tmp_path)
    recipe = new_scene()
    recipe["size"] = [12, 4]
    recipe["duration_ms"] = 160
    ref = lib.reference("sprite:actor", "sprites/actor.gif")
    recipe["layers"] = [{"asset": ref, "x": 0, "y": 0, "to_x": 8, "to_y": 0,
                         "period_ms": 80, "phase_ms": 0, "scale": 1, "visible": True}]
    scene = Scene(lib, recipe)
    assert scene.at(0).getpixel((0, 0)) == (255, 0, 0)
    assert scene.at(40).getpixel((8, 0)) == (0, 0, 255)
    assert scene.at(0).tobytes() == scene.at(160).tobytes()
    scene.close()
    for fmt, name in (("GIF", "scene.gif"), ("APNG", "scene.png"), ("PNG", "still.png")):
        out = tmp_path / name
        export_scene(lib, recipe, out, fmt)
        assert out.is_file()
        with Image.open(out) as image:
            assert getattr(image, "n_frames", 1) == (1 if fmt == "PNG" else 4)
        assert out.with_name(out.name + ".json").is_file()
    invalid = copy.deepcopy(recipe)
    invalid["layers"][0]["period_ms"] = 79
    with pytest.raises(ValueError, match="divide"):
        Scene(lib, invalid)
    invalid = copy.deepcopy(recipe)
    invalid["layers"][0]["asset"]["sha256"] = "b" * 64
    with pytest.raises(ValueError, match="identity"):
        Scene(lib, invalid)
