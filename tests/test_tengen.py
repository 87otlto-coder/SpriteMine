"""Tengen import regression tests. No ROM or game recordings required."""
import base64
import io
from types import SimpleNamespace
import wave

import pytest

from spritemine import tengen, workbench_model as wb
from spritemine.tengen import __main__ as audio, bridge as tengen_bridge


def synthetic_rows():
    for k in tengen.COMMANDS:
        group, name, note = audio.annotate(k)
        stream = io.BytesIO()
        with wave.open(stream, "wb") as wav:
            wav.setparams((1, 2, audio.RATE, 0, "NONE", "NONE"))
            wav.writeframes(bytes([k, 0]) * 512)
        raw = stream.getvalue()
        yield dict(command=f"{k:02X}", name=name, note=note, group=group, samples=512,
                   loop=4 if group == "Music" else 0, returns=[], digest=audio.sha(raw),
                   wav=base64.b64encode(raw).decode(), peaks=[k]*216)


def test_upgrade_and_reuse_combined_library(tmp_path, monkeypatch):
    digest = tengen.ROM_SHA
    monkeypatch.setattr(wb, "load_rom", lambda path: SimpleNamespace(metadata=SimpleNamespace(rom_sha256=digest)))
    monkeypatch.setattr(tengen, "audio_runtime", lambda: tmp_path / "gme.dll")
    calls = []

    def build(command, *args, **kwargs):
        calls.append(command)
        assert "spritemine.tengen" in command and "--mesen" not in command
        output = command[command.index("--out")+1]
        builder = audio.Builder(output, rom_sha256=digest)
        builder.detail_files.append(dict(what="Visual gallery", **builder.write(b"gallery", tengen.GALLERY)))
        for group, count in tengen.GROUPS.items():
            for i in range(count):
                visual_fixture(builder, group, str(i))
        audio.publish(builder, list(synthetic_rows()), 799, "test")
        return 0

    monkeypatch.setattr(wb, "run_build", build)
    rom = tmp_path / "renamed.zip"
    legacy = tmp_path / f"{digest}-creative-v1"
    audio.publish(audio.Builder(legacy, rom_sha256=digest), list(synthetic_rows()), 799, "test")
    original = wb.Library(legacy)
    assert not wb.full_creative_library(original)
    library = wb.open_rom(rom, tmp_path, existing=original)
    assert library.visual_archive == tengen.GALLERY
    assert library.directory.name.endswith("-v2")
    assert wb.Library(legacy).checked == 22
    assert library.game == "tengen" and library.checked == 111
    assert library.sound_archive == tengen.PLAYER
    assert "__AUDIO__" not in library.path(tengen.PLAYER).read_text("utf8")
    assert wb.full_creative_library(library)
    for key, entry in library.entries.items():
        ref = library.reference(key, entry["files"][0]["path"])
        assert ref["game"] == "tengen" and library.resolve(ref).suffix == (".wav" if key.startswith("audio:") else ".apng")
    monkeypatch.setattr(tengen, "audio_runtime", lambda: pytest.fail("unexpected rebuild"))
    assert wb.open_rom(rom, tmp_path).entries == library.entries
    assert len(calls) == 1
    missing = tengen.visual_id("Pieces", "0")
    saved = library.entries.pop(missing)
    assert not wb.full_creative_library(library)
    library.entries[missing] = saved
    library.entries.pop("audio:tengen:04")
    assert not wb.full_creative_library(library)


def test_command_coverage_and_invalid_inputs(tmp_path):
    from collections import Counter
    rows = list(synthetic_rows())
    assert Counter(r["group"] for r in rows) == {"Music": 4, "Events": 5, "Effects": 12}
    assert 8 not in tengen.COMMANDS
    fake = SimpleNamespace(metadata=SimpleNamespace(rom_sha256="other"))
    with pytest.raises(ValueError, match="Unsupported"):
        audio.adapter(fake, 4)
    with pytest.raises(ValueError, match="Incomplete"):
        audio.publish(audio.Builder(tmp_path, rom_sha256=tengen.ROM_SHA), rows[:-1], 799, "test")


def test_missing_dll(monkeypatch, tmp_path):
    monkeypatch.setenv("SPRITEMINE_TENGEN_GME", str(tmp_path / "missing.dll"))
    with pytest.raises(ValueError, match="SPRITEMINE_TENGEN_GME"):
        tengen.audio_runtime()


def test_invalid_clock():
    from array import array
    fake = SimpleNamespace(metadata=SimpleNamespace(rom_sha256=tengen.ROM_SHA), prg=bytes(32768))
    silent = SimpleNamespace(render=lambda *args, **kwargs: array("h", [0]) * 2048)
    with pytest.raises(ValueError, match="clock"):
        audio.clock(fake, silent)


def visual_fixture(builder, group, title):
    from PIL import Image
    from spritemine.tengen.visuals import publish_item
    cells = [Image.new("RGBA", (8, 8), color) for color in ("red", (0, 0, 0, 0))]
    sheet = Image.new("RGBA", (16, 8))
    sheet.paste(cells[0])
    buf = io.BytesIO()
    sheet.save(buf, "PNG")
    item = dict(group=group, title=title, kind="Staged", seq=[[0, 3], [1, 6]], take="run",
                start=123, desc="Test animation", cols=2, count=2)
    publish_item(builder, item, cells, buf.getvalue())


def test_transparent_animation_timing(tmp_path):
    builder = audio.Builder(tmp_path, rom_sha256=tengen.ROM_SHA)
    visual_fixture(builder, "Solo dancers", "Row 1")
    entry, = builder.entries
    assert entry["section"] == "sprites"
    media = wb.Media(tmp_path / entry["files"][0]["path"])
    try:
        assert media.ends == [50, 150]
        media.decode(1)
        assert media.cache[1].getpixel((0, 0))[3] == 0
        media.decode(0)
        assert media.cache[0].getpixel((0, 0)) == (255, 0, 0, 255)
    finally:
        media.close()


def test_capture_boundaries(tmp_path):
    from spritemine.tengen.capture import Take
    recipe = dict(interval=2, n=3)
    data = bytes(10784) + b"x"*544 + b"y"*10784
    path = tmp_path / "frames.bin"
    path.write_bytes(data)
    take = Take(tmp_path, recipe)
    assert take[1] == b"x"*544 and take[2] == b"y"*10784
    with pytest.raises(IndexError):
        take[3]
    path.write_bytes(data[:-1])
    with pytest.raises(ValueError, match="Truncated"):
        Take(tmp_path, recipe)


def test_bridge_bundle_parts_ticks_and_cues(tmp_path):
    import json
    from spritemine import animbundle

    library = tmp_path / "library"
    builder = audio.Builder(library, rom_sha256=tengen.ROM_SHA)
    visual_fixture(builder, "Pieces", "Test")
    visual_fixture(builder, "Backgrounds", "Test")
    visual_fixture(builder, "Motion", "Test")
    audio.publish(builder, list(synthetic_rows()), 799, "test")
    out = tmp_path / "bundles"
    summary = animbundle.export_all_bundles(library, out, parts=("sprites", "terrain", "maps", "audio"))
    assert summary["bundles"] == 24 and not summary["failed"]
    animations = [json.loads(p.read_text()) for p in out.glob("*/bundle.json")]
    assert {a["source"]["part"] for a in animations} == {"sprites", "stages", "screens"}
    for a in animations:
        assert a["source"]["game"] == "Tetris (Tengen)"
        assert a["source"]["rom_sha256"] == tengen.ROM_SHA
        assert [f["ticks"] for f in a["frames"]] == [3, 6]
        assert a["timebase"]["hz_num"] == 600988
        assert not a["playback"]["loop"]["verified"]
    sounds = [json.loads(p.read_text()) for p in out.glob("*/sound.json")]
    loops = [s["loop"]["record"]["loop"] for s in sounds if s["loop"]]
    assert len(loops) == 4
    assert all((item["start_sample"], item["end_sample"]) == (4, 512) for item in loops)
    classes = json.loads((out / "classification.json").read_text())
    assert classes["asset_ids"] == "stable"
    assert classes["entries"][tengen.visual_id("Pieces", "Test")]["category"] == "item"
    sound = lambda name: tengen_bridge.classification(dict(section="audio", name=name, id="x"))["category"]
    assert [sound("Events / " + name) for name in ("Title screen", "Event $0D", "Game over")] == ["music", "music", "jingle"]
    assert animbundle.export_all_bundles(library, tmp_path / "only")["bundles"] == 1
    sheet = next(library.rglob("*pieces-test.png"))
    sheet.write_bytes(b"changed")
    failed = animbundle.export_all_bundles(library, tmp_path / "damaged")
    assert not failed["bundles"] and "hash" in failed["failed"][0]["reason"]
