"""Export Tengen Workbench cells at native tick durations to ScummBucketBridge."""
import io
import json

from PIL import Image

from ..animbundle import BundleError, HZ_DEN, HZ_NUM, SCHEMA, SOUND_SCHEMA, _checked, _sha256, slug
from . import ROM_SHA

# Workbench group -> SpriteMine part selector, bridge part, semantic category.
GROUPS = {
    "Motion": ("maps", "screens", "scenery"),
    "Screens": ("maps", "screens", "scenery"),
    "Tile banks": ("maps", "pictures", "chr"),
    "Backgrounds": ("terrain", "stages", "scenery"),
    "Pieces": ("sprites", "sprites", "item"),
    "Solo dancers": ("sprites", "sprites", "npc"),
    "Paired dancers": ("sprites", "sprites", "npc"),
    "Music": ("audio", "audio", "music"),
    "Events": ("audio", "audio", "jingle"),
    "Effects": ("audio", "audio", "sound-effect"),
}


LONG_EVENTS = ("Title screen", "Event $0D")       # driver events of 18 and 32 seconds: tunes, not jingles


def group(row):
    name = row["name"].split(" / ", 1)[0] if row["section"] == "audio" else row["meta"].get("group")
    if name not in GROUPS:
        raise BundleError(f"Unknown Tengen group for {row['id']}")
    return name


def part(row):
    """The ``--parts`` choice this entry belongs to."""
    return GROUPS[group(row)][0]


def asset(row):
    return row["id"]


def classification(row):
    name = group(row)
    category = "music" if name == "Events" and row["name"].split(" / ", 1)[1] in LONG_EVENTS else GROUPS[name][2]
    return dict(category=category, subcategory=name, basis="kind", confidence="suggested",
                group=dict(id="tengen-" + slug(name.lower()), name=name, verification="suggested",
                           evidence=["SpriteMine Tengen Workbench group " + name]))


def export(library, cat_path, row, out, commit):
    part = GROUPS[group(row)][1]
    sound = part == "audio"
    meta = row["meta"]
    refs = [f for f in row["files"] if f["path"].endswith(".wav" if sound else ".png")]
    if len(refs) != 1:
        raise BundleError(f"Expected one source file for {row['id']}")
    ref, = refs
    data = _checked(library, ref["path"], ref["sha256"])
    folder = out / slug(row["id"])
    folder.mkdir(parents=True, exist_ok=False)
    source = dict(tool="spritemine", exporter="spritemine.tengen/1", game="Tetris (Tengen)",
                  edition="NES", rom_sha256=ROM_SHA, catalog_entry=row["id"], part=part,
                  stage=row["provenance"]["stage"], source_file=ref["path"], source_sha256=ref["sha256"],
                  tool_commit=commit or row["provenance"].get("builder_commit"),
                  library_catalog_sha256=_sha256(cat_path.read_bytes()), provenance=row["provenance"])
    doc = dict(id="tengen:" + row["id"], name=row["name"], label=row["label"], source=source,
               note=meta.get("note") or "Tengen sound driver capture", tags=row["tags"])
    if sound:
        source["request"] = meta["request"]
        loop = None
        if meta.get("loop_end_sample") is not None:
            points = dict(enabled=True, start_sample=meta["loop_start_sample"],
                          end_sample=meta["loop_end_sample"], source="tengen-driver-return")
            loop = dict(key=row["id"], sample_rate=meta["rate"], record=dict(loop=points))
        (folder / "audio.wav").write_bytes(data)
        doc.update(schema=SOUND_SCHEMA, loop=loop,
                   audio=dict(file="audio.wav", sha256=ref["sha256"], bytes=len(data),
                              seconds=meta["samples"]/meta["rate"], kind=row["kind"]))
    else:
        add_frames(doc, folder, data, meta, part == "sprites")
    path = folder / ("sound.json" if sound else "bundle.json")
    path.write_text(json.dumps(doc, indent=2), encoding="utf8")
    return [folder]


def add_frames(doc, folder, data, meta, sprite):
    sheet = Image.open(io.BytesIO(data)).convert("RGBA")
    cols, cells = meta["columns"], meta["cells"]
    if not 1 <= cols <= cells:
        raise BundleError("Invalid Tengen atlas layout")
    rows = (cells + cols - 1) // cols
    w, h = sheet.width // cols, sheet.height // rows
    if not w or not h or (cols*w, rows*h) != sheet.size:
        raise BundleError("Tengen atlas is not a whole number of cells")
    anchor = [w//2, h] if sprite else [0, 0]
    frames, seen = [], {}
    (folder / "frames").mkdir()
    for cell, ticks in meta["sequence"]:
        if not 0 <= cell < cells or ticks < 1:
            raise BundleError("Invalid Tengen cell or hold duration")
        if cell not in seen:
            x, y = cell % cols * w, cell // cols * h
            name = f"frames/{cell:04d}.png"
            sheet.crop((x, y, x+w, y+h)).save(folder / name)
            seen[cell] = dict(file=name, sha256=_sha256((folder / name).read_bytes()))
        frames.append(dict(seen[cell], ticks=ticks, anchor=anchor))
    if len(seen) != cells:
        raise BundleError("Incomplete Tengen sequence")
    loop = dict(enabled=len(frames) > 1, start_frame=0, end_frame=len(frames)-1, verified=False)
    doc.update(schema=SCHEMA, frames=frames,
               canvas=dict(width=w, height=h, transparency="alpha", palette="SpriteMine baked RGB"),
               playback=dict(loop=loop, direction="forward", phase_ticks=0, flip_x=False),
               timebase=dict(hz_num=HZ_NUM, hz_den=HZ_DEN, unit="game frame"))
