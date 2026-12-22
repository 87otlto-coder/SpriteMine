"""Adapters: read one producer's output folder and add its assets to a Builder.

Every adapter only reads its source folder, checks file hashes where the producer wrote them, keeps the producer's own
evidence label where it has one, and returns a summary that goes into build_report.json (counts and what was missing).
"""
from __future__ import annotations

import io
import json
from pathlib import Path

from PIL import Image

from .. import audio_loops, gif_frames
from ..chr import GRAYSCALE, TILE_BYTES, decode_tile
from ..rom import load_rom
from .catalog import LABELS, Builder, LibraryError


def _json(path: Path):
    return json.loads(Path(path).read_text("utf-8"))


def _need(path: Path, what: str) -> Path:
    if not Path(path).exists():
        raise LibraryError(f"{what} not found: {path}")
    return Path(path)


def _unique(b: Builder, id: str) -> str:
    if id not in b.ids:
        return id
    n = 2
    while f"{id}~{n}" in b.ids:
        n += 1
    return f"{id}~{n}"


# --- graphics -------------------------------------------------------------------------------------------------------
def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _gray_sheet(chr_bytes: bytes, columns: int, scale: int) -> Image.Image:
    n = len(chr_bytes) // TILE_BYTES
    rows = (n + columns - 1) // columns
    img = Image.new("L", (columns * 8, rows * 8), 0)
    px = img.load()
    for t in range(n):
        pixels = decode_tile(chr_bytes[t * TILE_BYTES:(t + 1) * TILE_BYTES])
        ox, oy = (t % columns) * 8, (t // columns) * 8
        for i, v in enumerate(pixels):
            px[ox + i % 8, oy + i // 8] = GRAYSCALE[v]
    return img.resize((img.width * scale, img.height * scale), Image.NEAREST)


def ingest_chr(b: Builder, rom_path: Path) -> dict:
    """Raw CHR-ROM: one grayscale sheet per 1 KiB page and per 8 KiB bank. Grayscale is a visualisation, not game colours."""
    import hashlib
    rom = load_rom(rom_path)
    b.check_rom(rom.metadata.rom_sha256, "ROM")
    data = rom.chr
    off0 = rom.metadata.chr_rom_offset
    for kind, size, columns, scale, name in (("chr-page", 1024, 8, 4, "CHR page"), ("chr-bank", 8192, 16, 3, "CHR bank")):
        for i in range(len(data) // size):
            chunk = data[i * size:(i + 1) * size]
            f = b.write(_png(_gray_sheet(chunk, columns, scale)), f"graphics/chr/{kind}_{i:03d}.png")
            b.add(f"chr:{kind[4:]}:{i:03d}", "graphics", kind, f"{name} {i}", "raw", [f],
                  tags=["chr", "raw", kind[4:]],
                  provenance={"stage": "chr", "chr_offset": i * size, "rom_file_offset": off0 + i * size,
                              "raw_bytes_sha256": hashlib.sha256(chunk).hexdigest()},
                  meta={"size_bytes": size, "tiles": size // TILE_BYTES, "colours": "synthetic grayscale, not game palettes"})
    return {"stage": "chr", "pages": len(data) // 1024, "banks": len(data) // 8192}


def ingest_graphics_library(b: Builder, src: Path) -> dict:
    """The M3 library from tools/m1_world11/build_library.py: World 1-1 stage graphics and the map package."""
    src = _need(src, "graphics library")
    cat = _json(src / "catalog.json")
    b.check_rom(cat.get("rom_sha256"), "graphics library")
    n = skipped = 0
    for a in cat["assets"]:
        if a["id"].startswith("audio:"):
            skipped += 1                      # audio comes from the audio catalog, with loop settings
            continue
        f = b.copy(src / a["file"], "graphics/" + a["file"], a["sha256"])
        prov = a.get("provenance", {})
        label = prov.get("source_class") if prov.get("source_class") in LABELS else "rendered"
        extra = {k: a[k] for k in ("dimensions", "frames") if k in a}
        b.add(_unique(b, a["id"]), "graphics", a["kind"], a["name"], label, [f], tags=a.get("tags", []),
              provenance={"stage": "graphics-library", "source_file": a["file"], "stage_provenance": prov}, meta=extra)
        n += 1
    return {"stage": "graphics-library", "entries": n, "skipped_audio_entries": skipped,
            "unavailable_in_source": cat.get("unavailable", [])}


# --- sprites --------------------------------------------------------------------------------------------------------
def ingest_sprites(b: Builder, src: Path) -> dict:
    src = _need(src, "sprite library")
    cat = _json(src / "catalogue.json")
    b.keep_detail(src / "catalogue.json", "sprites/catalogue.json", "full sprite catalogue (poses, animation steps, pixel checks)")
    n = 0
    for s in cat:
        files = [b.copy(src / s["sheet"], "sprites/" + s["sheet"])]
        for kind, rel in sorted((s.get("animation_files") or {}).items()):
            files.append(b.copy(src / rel, "sprites/" + rel))
        checked = sum(p.get("screen_pixels_checked", 0) for p in s.get("poses", []))
        wrong = sum(p.get("screen_pixels_wrong", 0) for p in s.get("poses", []))
        label = "captured" if s.get("arrangement") == "captured" else "decoded" if s.get("arrangement") == "decoded" else "rendered"
        b.add(_unique(b, f"sprite:{s['owner']}:{s['id']}:{s['name']}"), "sprites", s["owner"], s["name"], label, files,
              tags=["sprite", s["owner"], s["name"]],
              provenance={"stage": "sprites", "source_file": s["sheet"],
                          "arrangement": s.get("arrangement"), "palette": s.get("palette"), "tiles": s.get("tiles")},
              meta={"object_id": s["id"], "poses": len(s.get("poses", [])), "animations": len(s.get("animations", [])),
                    "fragments_left_out": s.get("fragments_left_out"), "screen_pixels_checked": checked,
                    "screen_pixels_wrong": wrong, "detail": "sprites/catalogue.json"})
        n += 1
    return {"stage": "sprites", "entries": n}


# --- levels ---------------------------------------------------------------------------------------------------------
def ingest_terrain(b: Builder, levels: Path) -> dict:
    """Terrain maps from spritemine.level_build (its `levels` folder: world*/<name>.json + .png + _objects.png)."""
    levels = _need(levels, "levels folder")
    for name in ("levels.json", "map_entries.json"):
        if (levels / name).is_file():
            b.keep_detail(levels / name, f"levels/{name}", f"level_build {name}")
    n = 0
    for js in sorted(levels.glob("world*/*.json")):
        m = _json(js)
        files = [b.copy(js.with_suffix(".png"), f"levels/terrain/{js.parent.name}/{js.stem}.png")]
        obj = js.with_name(js.stem + "_objects.png")
        if obj.is_file():
            files.append(b.copy(obj, f"levels/terrain/{js.parent.name}/{obj.name}"))
        meta = {k: m.get(k) for k in ("name", "world", "worlds", "tileset", "vertical", "screens", "prg_offset",
                                      "random_cells", "objects_outside_map", "method")}
        b.add(_unique(b, f"level:terrain:{js.stem}"), "levels", "terrain-map", m.get("name", js.stem), "decoded", files,
              tags=["level", "terrain", m.get("name"), f"world {m.get('world')}" if m.get("world") is not None else None],
              provenance={"stage": "levels", "source_file": f"{js.parent.name}/{js.name}",
                          "method": m.get("method")}, meta=meta)
        n += 1
    return {"stage": "levels", "terrain_maps": n}


def ingest_panoramas(b: Builder, out_dir: Path, report_dir: Path | None) -> dict:
    """Enemy panoramas from tools/m5_objects: <out>/<level>/*.gif + stills, <report>/<level>/asset_enemies.json."""
    out_dir = _need(out_dir, "panorama output folder")
    n = missing_reports = 0
    for d in sorted(p for p in out_dir.iterdir() if p.is_dir()):
        gifs = sorted(d.glob("*_enemies_panorama.gif")) + sorted(d.glob("*_enemies_panorama_stacked.gif"))
        if not gifs:
            continue
        level = d.name
        files = [b.copy(g, f"levels/panoramas/{level}/{g.name}") for g in gifs]
        files += [b.copy(p, f"levels/panoramas/{level}/{p.name}") for p in sorted(d.glob("still_*.png"))]
        meta: dict = {"level": level}
        parts = None
        loop_key = None
        rep = Path(report_dir) / level if report_dir else None
        if rep and (rep / "asset_enemies.json").is_file():
            r = _json(rep / "asset_enemies.json")
            parts = r.get("labels")
            meta.update(tileset=r.get("tileset"), entries=r.get("decoded_entries"),
                        entries_with_an_instance=r.get("entries_with_an_instance"),
                        loop_frames=r.get("loop_frames"),
                        camera_speed=r.get("camera_speed"), authored=r.get("authored"))
            # Older reports wrote the number of rendered frames as frames_in_gif; the GIF itself holds fewer when identical
            # neighbouring frames were merged. Count the copied file, and keep the rendered count as source_frames.
            source = r.get("source_frames", r.get("frames_in_gif"))
            written = gif_frames.written_frame_count(gifs[0]) if gifs else None
            if written is None and "source_frames" in r:
                written = r.get("frames_in_gif")
            meta.update(gif_frames.frame_count_fields(source, written))
            if r.get('playback_mode') == 'creative':
                meta.update(playback_mode='creative', closure=r.get('closure'))
            loops = {"level": level, "loop_frames": r.get("loop_frames"), "entries": r.get("loop_settings", {}),
                     "source": "asset_enemies.json"}
            if (rep / f"{level}_loops.json").is_file():
                loops = {**_json(rep / f"{level}_loops.json"), "source": f"{level}_loops.json"}
            b.loops["panoramas"][level] = loops
            loop_key = f"panoramas:{level}"
            meta["stage_commit"] = r.get("tool_git_commit")
        else:
            missing_reports += 1
        b.add(_unique(b, f"level:panorama:{level}"), "levels", "panorama", f"{level} enemy panorama", "composed", files,
              tags=["level", "panorama", "enemies", level],
              provenance={"stage": "panoramas", "source_file": f"{level}/{gifs[0].name}",
                          "parts": parts or "no report found"}, meta=meta, loop=loop_key)
        n += 1
    return {"stage": "panoramas", "panoramas": n, "without_report": missing_reports}


# --- links and special blocks ---------------------------------------------------------------------------------------
def ingest_links(b: Builder, src: Path) -> dict:
    src = _need(src, "links folder")
    links = _json(src / "level_links.json")
    for rel, what in (("level_links.json", "areas and edges"), ("special_blocks.json", "special blocks"),
                      ("links.html", "stage report page"), ("special_blocks.html", "stage report page")):
        if (src / rel).is_file():
            b.keep_detail(src / rel, f"links/{rel}", what)
    terrain = {}
    for e in b.entries:
        if e["kind"] == "terrain-map" and e["meta"].get("prg_offset") is not None:
            terrain.setdefault(e["meta"]["prg_offset"], []).append(e["id"])
    out_edges: dict = {}      # edges leave an area as [prg_offset, tileset]; map slots and table entries have no area
    for edge in links["edges"]:
        src_ = edge.get("from")
        if isinstance(src_, list) and src_:
            kinds = out_edges.setdefault(src_[0], {})
            kinds[edge.get("type")] = kinds.get(edge.get("type"), 0) + 1
    n = 0
    for node in links["nodes"]:
        h = node.get("header", {})
        meta = {"tileset": node.get("tileset"), "screens": node.get("screens"), "prg_offset": node.get("prg_offset"),
                "reference_file": node.get("reference_file"), "entrances": len(node.get("entrances", [])),
                "exit_objects": len(node.get("exit_objects", [])),
                "edges_out": out_edges.get(node["prg_offset"], {}),
                "vertical": h.get("vertical"), "music": h.get("music"), "alt_area": node.get("alt_area"),
                "related": terrain.get(node.get("prg_offset"), []), "detail": "links/level_links.json"}
        b.add(_unique(b, f"link:{node['label']}:{node['prg_offset']:x}"), "links", "area", node["label"], "decoded", [],
              tags=["links", "area", node["label"]], provenance={"stage": "links", "source_file": "level_links.json"}, meta=meta)
        n += 1
    blocks = 0
    sb = src / "special_blocks.json"
    if sb.is_file():
        for blk in _json(sb)["blocks"]:
            files = []
            if blk.get("image") and (src / blk["image"]).is_file():
                files = [b.copy(src / blk["image"], "links/" + blk["image"])]
            meta = {k: blk.get(k) for k in ("category", "built_tileset", "screens", "size", "vertical", "reference_file",
                                             "prg_offset", "bank")}
            lbl = blk.get("label") or "unlabelled"          # some unreached blocks have no label in the disassembly
            b.add(_unique(b, f"special:{lbl}:{blk['prg_offset']:x}"), "links", "special-block",
                  blk.get("label") or f"unlabelled block at PRG offset {blk['prg_offset']:#x}",
                  "decoded", files, tags=["links", "special block", blk.get("label"), blk.get("category")],
                  provenance={"stage": "links", "source_file": "special_blocks.json"}, meta=meta)
            blocks += 1
    return {"stage": "links", "areas": n, "edges": len(links["edges"]), "special_blocks": blocks}


# --- audio ----------------------------------------------------------------------------------------------------------
def ingest_audio(b: Builder, src: Path) -> dict:
    src = _need(src, "audio catalog")
    man = _json(src / "manifest.json")
    b.check_rom(man.get("rom_sha256"), "audio catalog")
    b.keep_detail(src / "manifest.json", "audio/manifest.json", "audio catalog manifest")
    loops = _json(src / "audio_loops.json") if (src / "audio_loops.json").is_file() else audio_loops.derive(man)
    assets = loops.get("assets", {})
    rate = man.get("sample_rate", 48000)
    b.loops["audio"] = {"schema": loops.get("schema"), "sample_rate": rate, "review": loops.get("review"), "assets": assets}
    n, unavailable = 0, []
    for req in man["requests"]:
        items = list(req.get("exports", [])) + list(req.get("stems", []))
        if not items:
            unavailable.append({"request": req["name"], "status": req.get("status")})
        for info in items:
            file = info["file"]
            f = b.copy(src / file, "audio/" + file, info.get("sha256"))
            asset = assets.get(file)
            seconds = round(asset["samples_per_channel"] / rate, 3) if asset and asset.get("samples_per_channel") else None
            kind = "channel" if "voice" in info else req["category"]
            suffix = file.removeprefix(req["name"] + "_").removesuffix(".wav").replace("_", " ")
            b.add(_unique(b, "audio:" + file), "audio", kind, f"{req.get('display_name', req['name'])} - {suffix}", "captured",
                  [f], tags=["audio", kind, req["name"], req.get("display_name"), req.get("source_symbol")],
                  provenance={"stage": "audio", "source_file": file, "queue": req.get("queue"), "value": req.get("value"),
                              "source_symbol": req.get("source_symbol"), "nsf_sha256": req.get("nsf_sha256"),
                              "gme_library": man.get("gme_library"), "disassembly": man.get("source")},
                  meta={"request": req["name"], "status": req.get("status"), "context": req.get("context", ""),
                        "seconds": seconds, "voice": info.get("voice"), "detail": "audio/manifest.json"},
                  loop=("audio:" + file) if asset else None)
            n += 1
    return {"stage": "audio", "files": n, "requests": len(man["requests"]), "requests_without_audio": unavailable}
