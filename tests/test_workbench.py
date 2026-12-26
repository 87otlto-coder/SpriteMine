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


_STAMP_CODE = """
import os, ctypes
from ctypes import wintypes
def stamp(pid):
    \"\"\"Creation time of a live process (Windows, read through a handle, no process started), 0 elsewhere, None if gone.\"\"\"
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except OSError:
            return None
        return 0
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    h = k32.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        code = wintypes.DWORD()
        k32.GetExitCodeProcess(h, ctypes.byref(code))
        if code.value != 259:                    # STILL_ACTIVE: a finished process whose object lingers is not alive
            return None
        t = [wintypes.FILETIME() for _ in range(4)]
        k32.GetProcessTimes(h, *[ctypes.byref(x) for x in t])
        return (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
    finally:
        k32.CloseHandle(h)
"""
exec(_STAMP_CODE)


def _alive(pid, created):
    """True only if the process that was started with this PID and creation time is still running. Windows reuses PIDs,
    so a PID alone can name an unrelated process (or the tasklist that is asking); the creation time tells them apart."""
    now = stamp(pid)
    return now is not None and now == created


def test_alive_tells_a_survivor_from_a_reused_pid():
    import subprocess, sys, time
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
    try:
        created = stamp(sleeper.pid)
        assert created is not None and _alive(sleeper.pid, created)       # a deliberate escapee is seen
        assert not _alive(sleeper.pid, created + 1)                        # same PID, other creation time: a reused PID
    finally:
        sleeper.kill()
        sleeper.wait()
    assert not _alive(sleeper.pid, created)


def test_cancel_kills_descendants_that_keep_spawning(tmp_path):
    """Cancelling must kill the whole tree, including workers that keep starting new children."""
    import sys, threading, time
    from spritemine.workbench_model import Cancelled, run_build
    pids = tmp_path / "pids.txt"
    script = (
        "import subprocess, sys, time\n"
        + _STAMP_CODE +
        f"pids = r'{pids}'\n"
        "sleeper = [sys.executable, '-c', 'import time; time.sleep(300)']\n"
        "print('ready', flush=True)\n"
        "while True:\n"
        "    p = subprocess.Popen(sleeper)\n"
        "    open(pids, 'a').write(str(p.pid) + ' ' + str(stamp(p.pid)) + chr(10))\n"
        "    time.sleep(0.05)\n"
    )
    cancel = threading.Event()
    threading.Timer(1.5, cancel.set).start()
    with pytest.raises(Cancelled):
        run_build([sys.executable, "-u", "-c", script], tmp_path / "d.log", cancel=cancel)
    time.sleep(1.0)
    spawned = [(int(a), int(b)) for a, b in (line.split() for line in pids.read_text().splitlines() if line.strip())]
    assert len(spawned) > 3
    alive = [(pid, created) for pid, created in spawned if _alive(pid, created)]
    assert not alive, f"still running after the cancel (pid, creation time): {alive}"


def test_remove_tree_retries(tmp_path):
    from spritemine.workbench_model import remove_tree
    target = tmp_path / "staging"
    (target / "work").mkdir(parents=True)
    (target / "work" / "f.bin").write_bytes(b"x")
    assert remove_tree(target) and not target.exists()
