"""Whole-library bundle export and the ROM-to-bundles command, on synthetic data (no ROM art, no emulator)."""
import hashlib
import json
import sys
import threading
from pathlib import Path

import pytest
from PIL import Image

from spritemine import animbundle, bundle_build
from spritemine.cli import main
from test_animbundle import _sha, make_library

ROM = bytes((1, 1, 0x40, 0)) + bytes(8)
ROM_BYTES = b"NES\x1a" + ROM + bytes(16384) + bytes(8192)
ROM_SHA = hashlib.sha256(ROM_BYTES).hexdigest()


def rom_file(tmp_path):
    path = tmp_path / "test.nes"
    path.write_bytes(ROM_BYTES)
    return path


def library_with(root, names, rom_sha):
    """A library holding one sprite entry per name; names ending in '!' have no captured sequence, '?' a bad pose."""
    make_library(root)
    cat = json.loads((root / "catalog.json").read_text())
    detail = json.loads((root / "sprites" / "catalogue.json").read_text())
    base_row, base_rec = cat["entries"][0], detail[0]
    cat["entries"], detail_out = [], []
    sheet = (root / "sprites" / "sheets" / "s.png").read_bytes()
    for number, raw in enumerate(names, 1):
        name = raw.rstrip("!?")
        rec = json.loads(json.dumps(base_rec))
        rec.update(id=number, name=name)
        if raw.endswith("!"):
            rec["animations"] = []
        if raw.endswith("?"):
            rec["animations"][0]["steps"][0]["pose"] = 9
        detail_out.append(rec)
        row = json.loads(json.dumps(base_row))
        row.update(id=f"sprite:object:{number}:{name}", name=name)
        row["meta"]["object_id"] = number
        cat["entries"].append(row)
    data = json.dumps(detail_out).encode()
    (root / "sprites" / "catalogue.json").write_bytes(data)
    cat["detail_files"] = [{"path": "sprites/catalogue.json", "sha256": _sha(data), "bytes": len(data)}]
    cat["rom_sha256"] = rom_sha
    (root / "catalog.json").write_text(json.dumps(cat))
    return root


def test_export_all_reports_exported_skipped_and_failed(tmp_path):
    lib = library_with(tmp_path / "lib", ["A", "B!", "C?", "D"], "ab" * 32)
    seen = []
    summary = animbundle.export_all_bundles(lib, tmp_path / "out", progress=lambda d, t, e: seen.append((d, t, e)))
    assert [e["entry"] for e in summary["exported"]] == ["sprite:object:1:A", "sprite:object:4:D"]
    assert summary["bundles"] == 2 and not summary["cancelled"]
    assert [s["entry"] for s in summary["skipped"]] == ["sprite:object:2:B"]
    assert [f["entry"] for f in summary["failed"]] == ["sprite:object:3:C"] and "not on the sheet" in summary["failed"][0]["reason"]
    assert seen[0] == (0, 4, "sprite:object:1:A") and len(seen) == 4
    assert not (tmp_path / "out" / "sprite_object_3_C.seq0").exists()      # a failed entry leaves no half bundle


def test_export_all_stops_between_entries_on_cancel(tmp_path):
    lib = library_with(tmp_path / "lib", ["A", "B", "C"], "ab" * 32)
    cancel = threading.Event()
    summary = animbundle.export_all_bundles(lib, tmp_path / "out", progress=lambda d, t, e: cancel.set() if d == 1 else None, cancel=cancel)
    # cancel is noticed between entries: the entry in flight (B) finishes whole, C is never started
    assert summary["cancelled"] and [e["entry"] for e in summary["exported"]] == ["sprite:object:1:A", "sprite:object:2:B"]
    assert not any("C" in f.name for f in (tmp_path / "out").iterdir())


def test_export_all_cli_writes_summary_and_fails_on_a_failed_entry(tmp_path, capsys):
    lib = library_with(tmp_path / "lib", ["A", "B!"], "ab" * 32)
    assert main(["bundle", "export-all", "--library", str(lib), "--out", str(tmp_path / "o")]) == 0
    assert json.loads((tmp_path / "o" / "export_summary.json").read_text())["bundles"] == 1
    lib2 = library_with(tmp_path / "lib2", ["C?"], "ab" * 32)
    assert main(["bundle", "export-all", "--library", str(lib2), "--out", str(tmp_path / "o2")]) == 1


def test_build_uses_a_matching_library_and_publishes_atomically(tmp_path, capsys):
    rom = rom_file(tmp_path)
    lib = library_with(tmp_path / "libs" / "Library-1", ["A", "B"], ROM_SHA)
    library_with(tmp_path / "libs" / "Library-0", ["Z"], "cd" * 32)          # another ROM: ignored
    out = tmp_path / "out"
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "cache"), "--out", str(out),
                 "--search", str(tmp_path / "libs"), "--parts", "sprites"]) == 0
    assert (out / "bundles" / "sprite_object_1_A.seq0" / "bundle.json").is_file() and (out / "export_summary.json").is_file()
    assert not (tmp_path / "out.partial").exists()
    lines = [l.split("\t") for l in capsys.readouterr().out.splitlines() if l.startswith("PROGRESS")]
    assert float(lines[-1][1]) == 1.0 and "2 bundles" in lines[-1][2]
    assert [float(l[1]) for l in lines] == sorted(float(l[1]) for l in lines)
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "cache"), "--out", str(out),
                 "--library", str(lib), "--parts", "sprites"]) == 2                              # never overwrites an existing output


def test_explicit_library_for_another_rom_is_refused(tmp_path, capsys):
    rom = rom_file(tmp_path)
    lib = library_with(tmp_path / "lib", ["A"], "cd" * 32)
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "c"), "--out", str(tmp_path / "o"),
                 "--library", str(lib)]) == 2
    assert "different ROM" in capsys.readouterr().err and not (tmp_path / "o").exists()


def test_a_missing_library_is_built_from_sprite_stages_only_and_cached(tmp_path, monkeypatch):
    rom = rom_file(tmp_path)
    cache = tmp_path / "cache"
    commands = []

    def fake_run_build(command, log, progress=None, cancel=None, cwd=None):
        commands.append(command)
        out = Path(command[command.index("--out") + 1])
        library_with(out, ["A"], ROM_SHA)
        for line in ("[levels] x", "[sprites] y", '{"run": "r1", "poses": 3}', "[assemble] done"):
            progress(line)
        Path(log).write_text("log")
        return 0

    monkeypatch.setattr(bundle_build, "run_build", fake_run_build)
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(cache), "--out", str(tmp_path / "o1"), "--parts", "sprites"]) == 0
    command = commands[0]
    assert command[command.index("--skip") + 1:] == ["links", "graphics", "audio", "panoramas"]
    assert (tmp_path / "o1" / "bundles").is_dir() and not list(cache.glob("build-*"))
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(cache), "--out", str(tmp_path / "o2"), "--parts", "sprites"]) == 0
    assert len(commands) == 1                                            # second run reused the cached library


def test_cancel_during_build_removes_staging_and_output(tmp_path, monkeypatch, capsys):
    rom = rom_file(tmp_path)
    flag = tmp_path / "cancel.flag"

    def fake_run_build(command, log, progress=None, cancel=None, cwd=None):
        flag.write_text("x")
        assert cancel.wait(5), "the cancel file was not noticed"
        raise bundle_build.Cancelled("Cancelled")

    monkeypatch.setattr(bundle_build, "run_build", fake_run_build)
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "cache"), "--out", str(tmp_path / "o"),
                 "--cancel-file", str(flag)]) == 3
    assert not (tmp_path / "o").exists() and not (tmp_path / "o.partial").exists()
    assert not list((tmp_path / "cache").glob("build-*")) and not list((tmp_path / "cache").glob("*-sprites*-v2"))


def test_failed_build_keeps_only_its_log(tmp_path, monkeypatch, capsys):
    rom = rom_file(tmp_path)

    def fake_run_build(command, log, progress=None, cancel=None, cwd=None):
        Path(log).write_text("boom")
        return 7

    monkeypatch.setattr(bundle_build, "run_build", fake_run_build)
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "c"), "--out", str(tmp_path / "o")]) == 2
    assert "exit 7" in capsys.readouterr().err and len(list((tmp_path / "c").glob("failed-*.log"))) == 1
    assert not list((tmp_path / "c").glob("build-*"))


def picture_library(root, rom_sha, panorama_gif=True):
    """A library holding a 2-frame APNG map, a terrain PNG with an objects overlay, and a 3-frame panorama GIF."""
    (root / "pics").mkdir(parents=True)
    colours = [(200, 0, 0, 255), (0, 200, 0, 255), (0, 0, 200, 255)]
    frames = [Image.new("RGBA", (6, 4), c) for c in colours]
    frames[0].save(root / "pics" / "map.apng", format="PNG", save_all=True, append_images=frames[1:2], duration=[100, 250], loop=0)
    frames[0].save(root / "pics" / "terrain.png")
    frames[1].save(root / "pics" / "terrain_objects.png")
    still = [f.convert("P") for f in frames]
    still[0].save(root / "pics" / "pan.gif", save_all=True, append_images=[still[1], still[0]], duration=[40, 40, 80], loop=0)

    def row(eid, section, kind, label, names, stage):
        files = []
        for n in names:
            data = (root / "pics" / n).read_bytes()
            files.append({"path": f"pics/{n}", "sha256": _sha(data), "bytes": len(data)})
        return {"id": eid, "section": section, "kind": kind, "name": eid.split(":")[-1], "label": label, "files": files,
                "provenance": {"builder_commit": "c0ffee", "stage": stage}, "meta": {}}

    cat = {"schema": 2, "rom_sha256": rom_sha, "entries": [
        row("map:rom:world1:still", "graphics", "animation", "rendered", ["map.apng"], "graphics-library"),
        row("level:terrain:W1", "levels", "terrain-map", "decoded", ["terrain.png", "terrain_objects.png"], "levels"),
        row("level:panorama:W1", "levels", "panorama", "composed", ["pan.gif"], "panoramas"),
        row("link:area:x", "links", "area", "decoded", [], "links")], "detail_files": []}
    (root / "pics" / "theme.wav").write_bytes(b"RIFF....WAVEfake")
    sound = row("audio:theme.wav", "audio", "music", "captured", ["theme.wav"], "audio")
    sound.update(loop="audio:theme.wav", tags=["audio", None, "Theme"], meta={"request": "theme", "seconds": 1.5, "voice": None})
    cat["entries"].append(sound)
    (root / "loops.json").write_text(json.dumps({"audio": {"sample_rate": 48000, "assets": {"theme.wav": {"loop": {"enabled": True}}}}}))
    (root / "catalog.json").write_text(json.dumps(cat))
    return root


def test_picture_parts_become_timed_bundles(tmp_path):
    lib = picture_library(tmp_path / "lib", "ab" * 32)
    summary = animbundle.export_all_bundles(lib, tmp_path / "out", parts=("maps", "terrain"))
    assert summary["bundles"] == 2 and not summary["failed"]
    m = json.loads((tmp_path / "out" / "map_rom_world1_still.pic0" / "bundle.json").read_text())
    assert [f["ticks"] for f in m["frames"]] == [100, 250] and m["timebase"]["hz_num"] == 1000
    assert m["label"] == "rendered" and m["playback"]["loop"]["enabled"] and not m["playback"]["loop"]["verified"]
    assert m["canvas"]["width"] == 6 and m["frames"][0]["anchor"] == [0, 0] and m["source"]["part"] == "maps"
    t = json.loads((tmp_path / "out" / "level_terrain_W1.pic0" / "bundle.json").read_text())
    assert len(t["frames"]) == 1 and not t["playback"]["loop"]["enabled"] and t["source"]["source_file"] == "pics/terrain.png"


def test_panorama_dedupes_equal_frames_and_is_opt_in(tmp_path):
    lib = picture_library(tmp_path / "lib", "ab" * 32)
    default = animbundle.export_all_bundles(lib, tmp_path / "o1")
    assert default["bundles"] == 0                                        # default part is sprites only
    summary = animbundle.export_all_bundles(lib, tmp_path / "o2", parts=("panoramas",))
    b = json.loads((tmp_path / "o2" / "level_panorama_W1.pic0" / "bundle.json").read_text())
    assert [f["ticks"] for f in b["frames"]] == [40, 40, 80] and b["extra"]["distinct_pictures"] == 2
    assert len(list((tmp_path / "o2" / "level_panorama_W1.pic0" / "frames").iterdir())) == 2 and summary["bundles"] == 1


def test_unknown_part_and_changed_picture_are_refused(tmp_path):
    lib = picture_library(tmp_path / "lib", "ab" * 32)
    with pytest.raises(animbundle.BundleError, match="unknown parts"):
        animbundle.export_all_bundles(lib, tmp_path / "o", parts=("video",))
    (lib / "pics" / "terrain.png").write_bytes(b"x")
    summary = animbundle.export_all_bundles(lib, tmp_path / "o2", parts=("terrain",))
    assert "catalog hash" in summary["failed"][0]["reason"] and summary["bundles"] == 0


def test_build_requires_requested_parts_in_a_found_library(tmp_path):
    rom = rom_file(tmp_path)
    picture_library(tmp_path / "libs" / "L1", ROM_SHA)
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "c"), "--out", str(tmp_path / "o"),
                 "--search", str(tmp_path / "libs"), "--parts", "maps", "terrain", "panoramas"]) == 0
    assert bundle_build.find_library(ROM_SHA, None, [tmp_path / "libs"], tmp_path / "c", ("sprites",)) is None


def test_audio_part_writes_soundbundle_with_loop_data(tmp_path):
    lib = picture_library(tmp_path / "lib", "ab" * 32)
    summary = animbundle.export_all_bundles(lib, tmp_path / "out", parts=("audio",))
    folder = tmp_path / "out" / "sound.audio_theme.wav"
    doc = json.loads((folder / "sound.json").read_text())
    assert summary["bundles"] == 1 and doc["schema"] == "soundbundle/1" and doc["label"] == "captured"
    assert doc["audio"]["sha256"] == _sha((folder / "audio.wav").read_bytes()) and doc["tags"] == ["audio", "Theme"]
    assert doc["loop"]["record"] == {"loop": {"enabled": True}} and doc["loop"]["sample_rate"] == 48000
    assert doc["source"]["rom_sha256"] == "ab" * 32 and "not decoded" in doc["note"]


def test_audio_stage_is_built_only_when_asked():
    assert "audio" in bundle_build.skipped_stages(("sprites", "maps")) and "audio" not in bundle_build.skipped_stages(("audio",))


def fake_smb3_tools(commands, fail=None):
    """run_build stand-in: a library build, then the four steps of make_extras."""
    def run(command, log, progress=None, cancel=None, cwd=None):
        commands.append(command)
        Path(log).write_text("the log")
        script = Path(command[2]).name
        if "library" in command[:6]:
            out = Path(command[command.index("--out") + 1])
            library_with(out, ["A", "B!"], ROM_SHA)
            catalog = json.loads((out / "catalog.json").read_text())
            (out / "t.png").write_bytes((out / "sprites" / "sheets" / "s.png").read_bytes())
            data = (out / "t.png").read_bytes()
            catalog["entries"].append({"id": "level:terrain:W1", "section": "levels", "kind": "terrain-map", "name": "W1", "label": "decoded",
                                       "files": [{"path": "t.png", "sha256": _sha(data), "bytes": len(data)}],
                                       "provenance": {"builder_commit": "c", "stage": "levels"}, "meta": {}})
            (out / "catalog.json").write_text(json.dumps(catalog))
        elif "sequences" in command:
            return main(command[command.index("sequences"):])
        elif script == "dump_batch.py":
            folder = Path(command[6])
            folder.mkdir(parents=True)
            (folder / "status.json").write_text(json.dumps([{"level": "W1", "error": ""}, {"level": "W2", "error": "timeout"}]))
            progress('{"level": "W1"}')
            return 1
        else:
            if fail == script:
                return 5
            out, part = Path(command[6]), "composed" if script == "enemy_loops_run.py" else "terrain-animated"
            folder = out / "bundles" / f"level_{part}_W1.pic0"
            folder.mkdir(parents=True)
            (folder / "bundle.json").write_text(json.dumps({"source": {"catalog_entry": f"level:{part}:W1", "part": part}}))
            (out / "summary.json").write_text(json.dumps({"errors": []}))
        return 0
    return run


def test_a_full_build_adds_split_sequences_stills_and_moving_rooms(tmp_path, monkeypatch):
    rom, commands = rom_file(tmp_path), []
    monkeypatch.setattr(bundle_build, "run_build", fake_smb3_tools(commands))
    arguments = ["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "cache"), "--parts", "sprites", "terrain", "--out"]
    assert main([*arguments, str(tmp_path / "o")]) == 0
    bundles = {p.parent.name for p in (tmp_path / "o" / "bundles").glob("*/bundle.json")}
    assert {"level_terrain_W1.pic0", "level_composed_W1.pic0", "level_terrain-animated_W1.pic0"} <= bundles
    assert any("_B.seq" in name for name in bundles)                    # a sprite without a captured sequence comes as stills
    classes = json.loads((tmp_path / "o" / "bundles" / "classification.json").read_text())["entries"]
    assert classes["level:composed:W1"] == classes["level:terrain-animated:W1"] == classes["level:terrain:W1"]
    summary = json.loads((tmp_path / "o" / "export_summary.json").read_text())
    assert summary["bundles"] == len(bundles)
    assert summary["left_out"] == {"recording enemies": [{"level": "W2", "reason": "timeout"}]}
    count = len(commands)
    assert main([*arguments, str(tmp_path / "again")]) == 0 and len(commands) == count      # all of it came from the cache
    assert {p.parent.name for p in (tmp_path / "again" / "bundles").glob("*/bundle.json")} == bundles


def test_a_step_that_fails_after_the_library_stops_the_build(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(bundle_build, "run_build", fake_smb3_tools([], fail="terrain_anim_run.py"))
    assert main(["bundle", "build", "--rom", str(rom_file(tmp_path)), "--cache", str(tmp_path / "c"), "--out", str(tmp_path / "o"),
                 "--parts", "sprites", "terrain"]) == 2
    assert "animated terrain failed (exit 5)" in capsys.readouterr().err
    assert [p.suffix for p in (tmp_path / "c").iterdir()] == [".log"] and not (tmp_path / "o").exists()


@pytest.mark.parametrize("command", [["sequences"], ["bundle", "build"], ["bundle", "export-all"]])
def test_commands_run_as_a_module(command):
    import os
    import subprocess
    env = dict(os.environ, PYTHONPATH=str(bundle_build.REPO / "src"))
    done = subprocess.run([sys.executable, "-m", "spritemine.cli", *command, "--help"], capture_output=True, text=True, env=env)
    assert done.returncode == 0 and "usage" in done.stdout, done.stderr
