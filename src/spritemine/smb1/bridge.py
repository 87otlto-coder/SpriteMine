"""Export the SMB1 Workbench library to ScummBucketBridge: one object per actor, one picture per level view, one WAV per cue."""
import io
import json

from PIL import Image

from ..animbundle import BundleError, HZ_DEN, HZ_NUM, SCHEMA, SOUND_SCHEMA, _checked, _sha256, slug
from . import ROM_SHA

# Library section -> SpriteMine part selector, bridge part.
PARTS = {"sprites": ("sprites", "sprites"), "levels": ("terrain", "stages"), "audio": ("audio", "audio")}
CATEGORIES = {"sprites": {"Mario": "player", "Enemies": "enemy", "Projectiles": "projectile", "Cast": "npc"},
              "audio": {"Music": "music", "Hurry": "music", "Events": "jingle", "Effects": "sound-effect"},
              "levels": {"Level": "level", "Bonus": "level", "Link": "level"}}


def part(row):
    """The ``--parts`` choice this entry belongs to."""
    if row["section"] not in PARTS:
        raise BundleError(f"Unknown SMB1 section for {row['id']}")
    return PARTS[row["section"]][0]


def group(row):
    """The entry's archive group. The library keeps tags in alphabetical order, so the group is the tag that names one."""
    if row["section"] == "audio":
        found = [row["name"].split(" / ", 1)[0]]
    else:
        found = [tag for tag in row["tags"] if tag in CATEGORIES[row["section"]]]
    if len(found) != 1 or found[0] not in CATEGORIES[row["section"]]:
        raise BundleError(f"Unknown SMB1 group for {row['id']}")
    return found[0]


def asset(row):
    """The lasting name of the bridge asset. All actions of one actor belong to one object."""
    if row["section"] == "sprites":
        return "sprite:smb1:" + slug(f"{group(row)}-{row['meta']['actor']}".lower())
    return row["id"]


def classification(row):
    name = group(row)
    category, kind = CATEGORIES[row["section"]][name], name
    if row["section"] == "sprites" and row["meta"]["actor"] == "Bowser":
        category, kind = "boss", "Boss"
    elif row["section"] == "levels" and name == "Level" and row["meta"]["level"].endswith("-4"):
        kind = "Castle"                    # the fourth stage of every world
    return dict(category=category, subcategory=kind, basis="kind", confidence="suggested")


def _file(row, suffix):
    refs = [f for f in row["files"] if f["path"].endswith(suffix)]
    if len(refs) != 1:
        raise BundleError(f"Expected one {suffix} file for {row['id']}")
    return refs[0]


def export(library, cat_path, row, out, commit):
    part(row)
    bridge_part = PARTS[row["section"]][1]
    sound = bridge_part == "audio"
    ref = _file(row, ".wav" if sound else ".png")
    data = _checked(library, ref["path"], ref["sha256"])
    folder = out / slug(row["id"])
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "frames").mkdir() if not sound else None
    source = dict(tool="spritemine", exporter="spritemine.smb1/1", game="Super Mario Bros.", edition="NES",
                  rom_sha256=ROM_SHA, catalog_entry=asset(row), library_entry=row["id"], part=bridge_part,
                  stage=row["provenance"]["stage"], source_file=ref["path"], source_sha256=ref["sha256"],
                  tool_commit=commit or row["provenance"].get("builder_commit"),
                  library_catalog_sha256=_sha256(cat_path.read_bytes()), provenance=row["provenance"])
    doc = dict(id="smb1:" + row["id"], name=row["name"], label=row["label"], source=source, tags=row["tags"])
    if sound:
        _sound(doc, folder, data, ref, row)
    elif bridge_part == "stages":
        _level(doc, folder, data)
    else:
        recipe = _file(row, ".json")
        _action(doc, folder, data, json.loads(_checked(library, recipe["path"], recipe["sha256"])))
    path = folder / ("sound.json" if sound else "bundle.json")
    path.write_text(json.dumps(doc, indent=2), encoding="utf8")
    return [folder]


def _sound(doc, folder, data, ref, row):
    meta, loop = row["meta"], None
    if meta.get("loop_end_sample") is not None:
        points = dict(enabled=True, start_sample=meta["loop_start_sample"], end_sample=meta["loop_end_sample"],
                      source="engine-loop-marker")
        loop = dict(key=row["id"], sample_rate=meta["rate"], record=dict(loop=points))
    (folder / "audio.wav").write_bytes(data)
    doc["source"]["request"] = meta["request"]
    doc.update(schema=SOUND_SCHEMA, loop=loop, note=meta.get("note") or "SMB1 sound driver capture",
               audio=dict(file="audio.wav", sha256=ref["sha256"], bytes=len(data), seconds=meta["samples"]/meta["rate"],
                          kind=row["kind"]))


def _frame(folder, image, index):
    if set(image.getchannel("A").tobytes()) - {0, 255}:
        raise BundleError("Partial transparency is not allowed in animbundle/1")
    name = f"frames/{index:04d}.png"
    image.save(folder / name)
    return dict(file=name, sha256=_sha256((folder / name).read_bytes()))


def _pictures(doc, frames, size, loop, note):
    doc.update(schema=SCHEMA, note=note, frames=frames,
               canvas=dict(width=size[0], height=size[1], transparency="alpha", palette="SpriteMine baked RGB"),
               playback=dict(loop=dict(enabled=loop, start_frame=0, end_frame=len(frames)-1, verified=loop),
                             direction="forward", phase_ticks=0, flip_x=False),
               timebase=dict(hz_num=HZ_NUM, hz_den=HZ_DEN, unit="game frame"))


def _level(doc, folder, data):
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    frame = dict(_frame(folder, image, 0), ticks=1, anchor=[0, 0])
    _pictures(doc, [frame], image.size, False, "Static terrain without sprites, moving platforms or palette effects.")


def _action(doc, folder, data, clip):
    strip = Image.open(io.BytesIO(data)).convert("RGBA")
    w, h, sequence = clip["w"], clip["h"], clip["seq"]
    cells = 1 + max(cell for cell, _ in sequence)
    if strip.size != (cells*w, h) or any(cell < 0 or ticks < 1 for cell, ticks in sequence):
        raise BundleError("The SMB1 strip and its timing differ")
    files = [_frame(folder, strip.crop((cell*w, 0, (cell+1)*w, h)), cell) for cell in range(cells)]
    # The archive accepts a Loop only when the next period in the emulator showed the same pictures.
    loop = clip["kind"] == "Loop"
    note = clip.get("note") or ("Staged in the emulator." if clip["staged"] else "Captured from controller play.")
    _pictures(doc, [dict(files[cell], ticks=ticks, anchor=[w//2, h]) for cell, ticks in sequence], (w, h), loop, note)
    doc["name"] = f"{clip['actor']} - {clip['action']}"
    doc["extra"] = dict(split=dict(title=clip["action"], kind=clip["kind"].lower()))
