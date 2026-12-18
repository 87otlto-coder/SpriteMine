import hashlib
import json
import wave
from pathlib import Path

import pytest
from PIL import Image

from spritemine.unified import catalog, pipeline
from spritemine.unified.assemble import assemble
from spritemine.unified.cli import main

ROM_SHA = None


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def png(path: Path, color=(10, 20, 30)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color).save(path)


def wav(path: Path, frames=4800):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(48000)
        w.writeframes(b"\0\0" * 2 * frames)


@pytest.fixture()
def rom(tmp_path):
    path = tmp_path / "t.nes"
    chr_ = bytes((i * 7) & 0xFF for i in range(8192))
    path.write_bytes(b"NES\x1a" + bytes((1, 1, 0x40, 0)) + bytes(8) + bytes(16384) + chr_)
    return path


@pytest.fixture()
def rom_sha(rom):
    from spritemine.rom import load_rom
    return load_rom(rom).metadata.rom_sha256


@pytest.fixture()
def stages(tmp_path, rom_sha):
    s = tmp_path / "stages"
    # M3 graphics library (catalog.json schema 1)
    g = s / "graphics"
    png(g / "stage/actors/goomba.png")
    wav(g / "audio/old.wav")
    (g / "catalog.json").write_text(json.dumps({"schema": 1, "rom_sha256": rom_sha, "unavailable": [], "assets": [
        {"id": "stage:goomba", "name": "goomba", "kind": "graphic", "file": "stage/actors/goomba.png",
         "sha256": sha(g / "stage/actors/goomba.png"), "provenance": {"source_class": "decoded"}, "tags": ["world 1-1"]},
        {"id": "audio:old.wav", "name": "old", "kind": "music", "file": "audio/old.wav", "sha256": sha(g / "audio/old.wav"),
         "provenance": {}, "tags": []}]}))
    # sprites
    sp = s / "sprites"
    png(sp / "sheets/o.png"); png(sp / "animations/o.gif"); png(sp / "animations/o_apng.png")
    (sp / "catalogue.json").write_text(json.dumps([{
        "owner": "object", "id": 114, "name": "GOOMBA", "fragments_left_out": 0, "sheet": "sheets/o.png",
        "arrangement": "captured", "palette": "captured", "tiles": "raw",
        "animation_files": {"gif": "animations/o.gif", "apng": "animations/o_apng.png"}, "animations": [{}],
        "poses": [{"screen_pixels_checked": 10, "screen_pixels_wrong": 0}, {"screen_pixels_checked": 5, "screen_pixels_wrong": 0}]}]))
    # level_build levels folder
    lv = s / "levels"
    png(lv / "world1/W101L_1fb82_ts1.png"); png(lv / "world1/W101L_1fb82_ts1_objects.png")
    (lv / "world1/W101L_1fb82_ts1.json").write_text(json.dumps({"name": "W101L", "world": 1, "worlds": [1], "tileset": 1,
        "vertical": False, "screens": 11, "prg_offset": 129922, "random_cells": 85, "objects_outside_map": 0, "method": "m"}))
    (lv / "levels.json").write_text("[]")
    # panoramas + reports
    pn, rp = s / "pan", s / "rep"
    (pn / "W101L").mkdir(parents=True)
    png(pn / "W101L/still_0000.png"); (pn / "W101L/W101L_enemies_panorama.gif").write_bytes(b"GIF89a")
    (rp / "W101L").mkdir(parents=True)
    (rp / "W101L/asset_enemies.json").write_text(json.dumps({"tileset": 1, "decoded_entries": 15, "entries_with_an_instance": 15,
        "loop_frames": 670, "loop_settings": {"3": {"mode": "cycle", "start": 4}}, "labels": {"terrain": "decoded"}}))
    # links
    lk = s / "links"
    png(lk / "special/1ad79_ts14.png")
    (lk / "level_links.json").write_text(json.dumps({"schema": 1, "edges": [{"from": [129922, 1], "to": [129923, 1], "type": "alt_area"}, {"from": "world map", "to": [129922, 1], "type": "map_slot"}], "nodes": [
        {"label": "W101L", "prg_offset": 129922, "tileset": 1, "screens": 11, "entrances": [{}], "exit_objects": [],
         "header": {"vertical": False, "music": 1}, "alt_area": {}, "reference_file": "x.asm"}]}))
    (lk / "special_blocks.json").write_text(json.dumps({"schema": 1, "all_unreached": [], "blocks": [
        {"label": "W8HBA", "prg_offset": 109945, "image": "special/1ad79_ts14.png", "category": "not_reached",
         "built_tileset": 14, "screens": 1, "size": 32, "vertical": False, "reference_file": "y.asm", "bank": 13}]}))
    # audio
    au = s / "audio"
    wav(au / "coin_isolated.wav"); wav(au / "athletic_loop.wav")
    (au / "manifest.json").write_text(json.dumps({"rom_sha256": rom_sha, "sample_rate": 48000, "source": "ref", "requests": [
        {"name": "coin", "category": "effect", "display_name": "Coin", "queue": 1, "value": 2, "status": "ok", "context": "",
         "exports": [{"file": "coin_isolated.wav", "sha256": sha(au / "coin_isolated.wav")}]},
        {"name": "athletic", "category": "music", "display_name": "Athletic", "queue": 1, "value": 3, "status": "ok",
         "exports": [{"file": "athletic_loop.wav", "sha256": sha(au / "athletic_loop.wav")}]},
        {"name": "resume", "category": "effect", "status": "silent", "exports": []}]}))
    (au / "audio_loops.json").write_text(json.dumps({"schema": 1, "sample_rate": 48000, "assets": {
        "coin_isolated.wav": {"category": "effect", "label": "captured", "loop": {"enabled": False, "start_sample": 0,
                              "end_sample": None, "source": "none"}, "samples_per_channel": 4800},
        "athletic_loop.wav": {"category": "music", "label": "captured", "loop": {"enabled": True, "start_sample": 0,
                              "end_sample": 4800, "source": "apu-trace"}, "samples_per_channel": 4800}}}))
    return dict(graphics=g, sprites=sp, levels=lv, panoramas=pn, panorama_reports=rp, links=lk, audio=au)


def test_assemble_all_sections(tmp_path, rom, stages):
    out = tmp_path / "lib"
    r = assemble(rom, out, **stages)
    cat = json.loads((out / "catalog.json").read_text())
    ids = {e["id"] for e in cat["entries"]}
    assert {"stage:goomba", "sprite:object:114:GOOMBA", "level:terrain:W101L_1fb82_ts1", "level:panorama:W101L",
            "special:W8HBA:1ad79", "audio:coin_isolated.wav", "audio:athletic_loop.wav", "chr:page:000", "chr:bank:000"} <= ids
    assert "audio:old.wav" not in ids                       # audio comes from the audio catalog only
    assert any(i.startswith("link:W101L:") for i in ids)
    assert {e["section"] for e in cat["entries"]} == set(catalog.SECTIONS)
    assert all(e["label"] in catalog.LABELS for e in cat["entries"])
    assert r["missing"] == []
    assert (out / "index.html").is_file() and (out / "catalog.js").is_file() and (out / "catalog.sqlite").is_file()


def test_labels_and_provenance_kept(tmp_path, rom, stages):
    out = tmp_path / "lib"
    assemble(rom, out, **stages)
    by = {e["id"]: e for e in json.loads((out / "catalog.json").read_text())["entries"]}
    assert by["stage:goomba"]["label"] == "decoded"
    assert by["chr:page:000"]["label"] == "raw" and by["chr:page:000"]["provenance"]["chr_offset"] == 0
    assert by["sprite:object:114:GOOMBA"]["label"] == "captured"
    assert by["sprite:object:114:GOOMBA"]["meta"]["screen_pixels_checked"] == 15
    assert by["audio:coin_isolated.wav"]["label"] == "captured"
    assert by["level:panorama:W101L"]["label"] == "composed"
    assert by["level:terrain:W101L_1fb82_ts1"]["label"] == "decoded"
    assert all(e["provenance"]["rom_sha256"] for e in by.values())
    link = next(e for i, e in by.items() if i.startswith("link:"))
    assert link["meta"]["related"] == ["level:terrain:W101L_1fb82_ts1"] and link["meta"]["edges_out"] == {"alt_area": 1}


def test_loop_settings_stay_json_data(tmp_path, rom, stages):
    out = tmp_path / "lib"
    assemble(rom, out, **stages)
    loops = json.loads((out / "loops.json").read_text())
    assert loops["audio"]["assets"]["athletic_loop.wav"]["loop"]["end_sample"] == 4800
    assert loops["panoramas"]["W101L"]["entries"] == {"3": {"mode": "cycle", "start": 4}}
    assert loops["panoramas"]["W101L"]["loop_frames"] == 670
    by = {e["id"]: e for e in json.loads((out / "catalog.json").read_text())["entries"]}
    assert by["audio:athletic_loop.wav"]["loop"] == "audio:athletic_loop.wav"
    assert by["level:panorama:W101L"]["loop"] == "panoramas:W101L"
    assert by["audio:athletic_loop.wav"]["meta"]["seconds"] == 0.1


def test_missing_stages_reported_not_invented(tmp_path, rom, stages):
    out = tmp_path / "lib"
    r = assemble(rom, out, audio=stages["audio"])
    assert len(r["missing"]) == 5 and r["counts"].keys() == {"graphics", "audio"}   # graphics = CHR only
    assert (out / "index.html").is_file()


def test_search_and_verify(tmp_path, rom, stages, capsys):
    out = tmp_path / "lib"
    assemble(rom, out, **stages)
    rows = catalog.search(out, "goomba")
    assert {r["id"] for r in rows} >= {"stage:goomba", "sprite:object:114:GOOMBA"}
    assert [r["id"] for r in catalog.search(out, "athletic", section="audio", label="captured")] == ["audio:athletic_loop.wav"]
    assert catalog.search(out, "goomba", label="raw") == []
    assert main(["verify", str(out)]) == 0
    (out / "audio/coin_isolated.wav").write_bytes(b"changed")
    assert main(["verify", str(out)]) == 1
    assert "hash differs" in capsys.readouterr().out


def test_hash_mismatch_is_refused(tmp_path, rom, stages):
    (stages["audio"] / "coin_isolated.wav").write_bytes(b"tampered")
    with pytest.raises(catalog.LibraryError, match="Hash mismatch"):
        assemble(rom, tmp_path / "lib", **stages)


def test_other_rom_is_refused(tmp_path, rom, stages):
    m = json.loads((stages["audio"] / "manifest.json").read_text())
    m["rom_sha256"] = "0" * 64
    (stages["audio"] / "manifest.json").write_text(json.dumps(m))
    with pytest.raises(catalog.LibraryError, match="different ROM"):
        assemble(rom, tmp_path / "lib", **stages)


def test_refuses_non_empty_output_and_leaves_sources_alone(tmp_path, rom, stages):
    before = {p: sha(p) for p in (stages["audio"]).rglob("*") if p.is_file()}
    out = tmp_path / "lib"
    assemble(rom, out, **stages)
    assert before == {p: sha(p) for p in (stages["audio"]).rglob("*") if p.is_file()}
    with pytest.raises(FileExistsError):
        assemble(rom, out, **stages)


def test_cli_through_spritemine_library(tmp_path, rom, stages, capsys):
    from spritemine.cli import main as top
    args = ["library", "assemble", "--rom", str(rom), "--out", str(tmp_path / "l2")]
    for k, v in stages.items():
        args += ["--" + k.replace("_", "-"), str(v)]
    assert top(args) == 0
    assert top(["library", "search", str(tmp_path / "l2"), "coin"]) == 0
    assert "audio:coin_isolated.wav" in capsys.readouterr().out


def test_build_plan_commands(tmp_path):
    a = {"rom": "r.zip", "rgb_profile": "p.bin", "graphics_zip": "g.zip", "mesen": "M.exe", "gme": "g.dll", "worlds": [1, 2]}
    plans = {p.stage: p for p in pipeline.plan(a, tmp_path / "w", {"levels": tmp_path / "old/levels"})}
    assert list(plans) == list(pipeline.STAGES)
    assert str(tmp_path / "old/levels") in plans["sprites"].commands[0]            # reused levels feed later stages
    assert plans["panoramas"].commands[0][-5:-2] == ["--worlds", "1", "2"] or "--worlds" in plans["panoramas"].commands[0]
    assert [c[2] for c in plans["audio"].commands if c[1] == "-m"] == ["spritemine.audio_catalog", "spritemine.apu_trace", "spritemine.audio_loops"]
    assert plans["audio"].commands[0][-3:] == ["--stems", "overworld", "underground"]   # solo voices, as in docs/audio


def test_rom_only_build_plans_generated_inputs(tmp_path, rom, capsys):
    result = pipeline.run({"rom": rom}, tmp_path / "o", tmp_path / "w", reuse={}, skip=set(), dry_run=True)
    assert result == {"dry_run": True}
    output = capsys.readouterr().out
    assert "capture_graphics.py" in output and "graphics_snapshot.zip" in output
    assert "rgb_profile.bin" in output and "--reference-dir" in output
    assert not (tmp_path / "w").exists()


def test_build_dry_run_runs_nothing(tmp_path, rom, capsys):
    rc = main(["build", "--rom", str(rom), "--out", str(tmp_path / "o"), "--rgb-profile", "p", "--graphics-zip", "g",
               "--mesen", "m", "--gme", "g", "--dry-run"])
    assert rc == 0 and not (tmp_path / "o").exists()
    assert "[sprites]" in capsys.readouterr().out


# --- schema enforcement ------------------------------------------------------------------------------------------------
from spritemine.unified import schema  # noqa: E402


def good_entry():
    return {"id": "audio:coin.wav", "section": "audio", "kind": "effect", "name": "Coin", "label": "captured",
            "files": [{"path": "audio/coin.wav", "sha256": "a" * 64, "bytes": 5}], "tags": ["audio"],
            "provenance": {"rom_sha256": "b" * 64, "builder_commit": None, "stage": "audio", "source_file": "coin.wav"},
            "meta": {"request": "coin"}}


def test_good_entry_is_valid():
    assert schema.validate_entry(good_entry()) == []


@pytest.mark.parametrize("change,fragment", [
    (lambda e: e.update(id="coin.wav"), "id must be"),
    (lambda e: e.update(id="sprite:coin"), "belongs to section"),
    (lambda e: e.update(label="guess"), "unknown label"),
    (lambda e: e.update(label="decoded"), "may only produce labels"),
    (lambda e: e.update(section="sprites"), "produces section"),
    (lambda e: e["provenance"].pop("rom_sha256"), "rom_sha256"),
    (lambda e: e["provenance"].pop("builder_commit"), "builder_commit"),
    (lambda e: e["provenance"].update(stage="magic"), "provenance.stage"),
    (lambda e: e["provenance"].pop("source_file"), "source_file"),
    (lambda e: e["files"][0].update(sha256="xyz"), "sha256"),
    (lambda e: e["files"][0].update(path="../x.wav"), "relative"),
    (lambda e: e["files"][0].update(path="C:/x.wav"), "relative"),
    (lambda e: e["meta"].pop("request"), "meta.request"),
    (lambda e: e.update(files=[]), "needs at least one file"),
    (lambda e: e.update(tags="audio"), "tags"),
    (lambda e: e.update(surprise=1), "unknown keys"),
    (lambda e: e.update(loop="audio:nope.wav"), "not in loops.json"),
])
def test_entry_rules(change, fragment):
    e = good_entry()
    change(e)
    probs = schema.validate_entry(e, {"audio": {"assets": {}}, "panoramas": {}})
    assert any(fragment in p for p in probs), probs


def test_chr_entries_need_offsets():
    e = {"id": "chr:page:000", "section": "graphics", "kind": "chr-page", "name": "p", "label": "raw",
         "files": [{"path": "graphics/chr/a.png", "sha256": "a" * 64, "bytes": 1}], "tags": [],
         "provenance": {"rom_sha256": "b" * 64, "builder_commit": None, "stage": "chr"}, "meta": {"size_bytes": 1024}}
    assert any("chr_offset" in p for p in schema.validate_entry(e))
    e["provenance"].update(chr_offset=0, raw_bytes_sha256="c" * 64)
    assert schema.validate_entry(e) == []


def test_catalog_rules():
    c = {"schema": schema.SCHEMA, "rom_sha256": "b" * 64, "entries": [good_entry(), good_entry()]}
    assert any("duplicate id" in p for p in schema.validate_catalog(c))
    c["entries"][1]["id"] = "audio:other.wav"
    assert any("listed by" in p for p in schema.validate_catalog(c))      # same file path twice
    c["entries"][1]["files"][0]["path"] = "audio/other.wav"
    assert schema.validate_catalog(c) == []
    c["entries"][1]["provenance"]["rom_sha256"] = "d" * 64
    assert any("different ROM" in p for p in schema.validate_catalog(c))
    assert "unsupported catalog schema" in schema.validate_catalog({"schema": 1})[0]


def test_builder_refuses_invalid_entry(tmp_path, rom_sha):
    b = catalog.Builder(tmp_path / "x", rom_sha256=rom_sha)
    f = b.write(b"abc", "audio/a.wav")
    with pytest.raises(catalog.LibraryError, match="stage"):
        b.add("audio:a.wav", "audio", "effect", "a", "captured", [f], meta={"request": "a"},
              provenance={"source_file": "a.wav"})


def test_validate_command_catches_edited_catalog(tmp_path, rom, stages, capsys):
    out = tmp_path / "lib"
    assemble(rom, out, **stages)
    assert main(["validate", str(out)]) == 0
    c = json.loads((out / "catalog.json").read_text())
    c["entries"][0]["label"] = "guess"
    (out / "catalog.json").write_text(json.dumps(c))
    assert main(["validate", str(out)]) == 1
    assert main(["verify", str(out)]) == 1


def test_unlabelled_special_block_is_kept(tmp_path, rom, stages):
    f = stages["links"] / "special_blocks.json"
    d = json.loads(f.read_text())
    d["blocks"].append({"label": None, "prg_offset": 0x1bd88, "image": None, "category": "not_reached", "built_tileset": 1})
    f.write_text(json.dumps(d))
    assemble(rom, tmp_path / "lib", **stages)
    ids = {e["id"] for e in json.loads((tmp_path / "lib/catalog.json").read_text())["entries"]}
    assert "special:unlabelled:1bd88" in ids
