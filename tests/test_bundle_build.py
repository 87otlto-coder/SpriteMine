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
                 "--search", str(tmp_path / "libs")]) == 0
    assert (out / "bundles" / "sprite_object_1_A.seq0" / "bundle.json").is_file() and (out / "export_summary.json").is_file()
    assert not (tmp_path / "out.partial").exists()
    lines = [l.split("\t") for l in capsys.readouterr().out.splitlines() if l.startswith("PROGRESS")]
    assert float(lines[-1][1]) == 1.0 and "2 bundles" in lines[-1][2]
    assert [float(l[1]) for l in lines] == sorted(float(l[1]) for l in lines)
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "cache"), "--out", str(out),
                 "--library", str(lib)]) == 2                              # never overwrites an existing output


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
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(cache), "--out", str(tmp_path / "o1")]) == 0
    command = commands[0]
    assert command[command.index("--skip") + 1:] == ["links", "graphics", "panoramas", "audio"]
    assert (tmp_path / "o1" / "bundles").is_dir() and not list(cache.glob("build-*"))
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(cache), "--out", str(tmp_path / "o2")]) == 0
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
    assert not list((tmp_path / "cache").glob("build-*")) and not list((tmp_path / "cache").glob("*-sprites-v1"))


def test_failed_build_keeps_only_its_log(tmp_path, monkeypatch, capsys):
    rom = rom_file(tmp_path)

    def fake_run_build(command, log, progress=None, cancel=None, cwd=None):
        Path(log).write_text("boom")
        return 7

    monkeypatch.setattr(bundle_build, "run_build", fake_run_build)
    assert main(["bundle", "build", "--rom", str(rom), "--cache", str(tmp_path / "c"), "--out", str(tmp_path / "o")]) == 2
    assert "exit 7" in capsys.readouterr().err and len(list((tmp_path / "c").glob("failed-*.log"))) == 1
    assert not list((tmp_path / "c").glob("build-*"))
