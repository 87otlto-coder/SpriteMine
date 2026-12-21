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


def test_media_random_access_and_cache_budget(tmp_path):
    from spritemine.workbench_model import Media
    path = tmp_path / "m.gif"
    frames = [Image.new("RGB", (4, 4), (i * 20, 0, 0)) for i in range(8)]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=40, loop=0)
    for budget in (10**9, 4 * 4 * 4 * 3):  # roomy cache and a three-frame cache
        media = Media(path, budget=budget)
        for index in (5, 2, 7, 0, 3, 3, 6, 1):
            assert media.frame(index * 40).getpixel((0, 0))[0] == index * 20
        assert media.frame(8 * 40 + 80).getpixel((0, 0))[0] == 40  # wraps
        if budget < 10**9:
            assert len(media.cache) <= 3
        media.close()


def test_export_overwrite_is_explicit_and_atomic(tmp_path):
    lib = library(tmp_path)
    recipe = new_scene()
    recipe["size"] = [4, 4]
    recipe["duration_ms"] = 80
    out = tmp_path / "still.png"
    export_scene(lib, recipe, out, "PNG")
    first = out.read_bytes()
    with pytest.raises(FileExistsError):
        export_scene(lib, recipe, out, "PNG")
    recipe["background"] = lib.reference("sprite:actor", "sprites/actor.gif")
    export_scene(lib, recipe, out, "PNG", overwrite=True)
    assert out.read_bytes() != first
    assert sorted(p.name for p in tmp_path.glob(".*partial")) == []
    bad = copy.deepcopy(recipe)
    bad["duration_ms"] = 79
    with pytest.raises(ValueError):
        export_scene(lib, bad, out, "PNG", overwrite=True)
    assert out.is_file()


def test_run_build_streams_and_cancels(tmp_path):
    import sys, threading
    from spritemine.workbench_model import Cancelled, run_build
    lines = []
    code = run_build([sys.executable, "-c", "print('one'); print('two')"], tmp_path / "a.log", lines.append)
    assert code == 0 and lines == ["one", "two"]
    assert (tmp_path / "a.log").read_text().split() == ["one", "two"]
    assert run_build([sys.executable, "-c", "raise SystemExit(3)"], tmp_path / "b.log") == 3
    cancel = threading.Event()
    threading.Timer(0.5, cancel.set).start()
    with pytest.raises(Cancelled):
        run_build([sys.executable, "-c", "import time; time.sleep(60)"], tmp_path / "c.log", cancel=cancel)


def _alive(pid):
    import os, subprocess
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_cancel_kills_descendants_that_keep_spawning(tmp_path):
    """Cancelling must kill the whole tree, including workers that keep starting new children."""
    import sys, threading, time
    from spritemine.workbench_model import Cancelled, run_build
    pids = tmp_path / "pids.txt"
    script = (
        "import subprocess, sys, time\n"
        f"pids = r'{pids}'\n"
        "sleeper = [sys.executable, '-c', 'import time; time.sleep(300)']\n"
        "print('ready', flush=True)\n"
        "while True:\n"
        "    p = subprocess.Popen(sleeper)\n"
        "    open(pids, 'a').write(str(p.pid) + chr(10))\n"
        "    time.sleep(0.05)\n"
    )
    cancel = threading.Event()
    threading.Timer(1.5, cancel.set).start()
    with pytest.raises(Cancelled):
        run_build([sys.executable, "-u", "-c", script], tmp_path / "d.log", cancel=cancel)
    time.sleep(1.0)
    spawned = [int(line) for line in pids.read_text().split()]
    assert len(spawned) > 3
    assert not [pid for pid in spawned if _alive(pid)]


def test_remove_tree_retries(tmp_path):
    from spritemine.workbench_model import remove_tree
    target = tmp_path / "staging"
    (target / "work").mkdir(parents=True)
    (target / "work" / "f.bin").write_bytes(b"x")
    assert remove_tree(target) and not target.exists()
