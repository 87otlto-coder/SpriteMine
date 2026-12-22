"""The one schema every library entry must satisfy. Enforced when a library is built, by `verify` and by `validate`.

Versioning: `catalog.schema` is an integer. Adding an optional field keeps it; renaming, removing or changing the meaning of a
field, a label, an id prefix or a required key bumps it. Readers refuse a schema they do not know.
"""
from __future__ import annotations

import re

SCHEMA = 2
SECTIONS = ("graphics", "sprites", "levels", "links", "audio")
# raw: bytes from the ROM. decoded: ROM decoder checked against the ROM. captured: observed in an emulator run or produced
# by the game's own code on the project's 6502 core. rendered: decoded/captured data drawn with a stated palette.
# composed: authored on top of game data.
LABELS = ("raw", "decoded", "captured", "rendered", "composed")

# stage -> (section, allowed labels). `stage` is who produced the entry.
STAGES = {
    "chr": ("graphics", {"raw"}),
    "graphics-library": ("graphics", {"decoded", "captured", "rendered", "composed"}),
    "sprites": ("sprites", {"captured", "decoded", "rendered"}),
    "levels": ("levels", {"decoded"}),
    "panoramas": ("levels", {"composed"}),
    "links": ("links", {"decoded"}),
    "audio": ("audio", {"captured"}),
}
# id prefix -> section. ids are `<prefix>:<name>`, unique in the library; a `~N` suffix marks a de-duplicated source name.
ID_PREFIXES = {"chr": "graphics", "stage": "graphics", "map": "graphics", "sprite": "sprites", "level": "levels",
               "link": "links", "special": "links", "audio": "audio"}
REQUIRED_META = {"terrain-map": ("prg_offset", "tileset"), "panorama": ("level",), "area": ("prg_offset", "tileset"),
                 "special-block": ("prg_offset",), "chr-page": ("size_bytes",), "chr-bank": ("size_bytes",)}
REQUIRED_META_SECTION = {"sprites": ("object_id",), "audio": ("request",)}
ENTRY_KEYS = {"id", "section", "kind", "name", "label", "files", "tags", "provenance", "meta", "loop", "classification"}
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ID = re.compile(r"^([a-z]+):\S.*$")


def validate_entry(e: dict, loops: dict | None = None) -> list[str]:
    """Problems with one entry (empty list = valid)."""
    p: list[str] = []
    eid = e.get("id", "<no id>")
    miss = {"id", "section", "kind", "name", "label", "files", "tags", "provenance", "meta"} - set(e)
    if miss:
        return [f"{eid}: missing keys {sorted(miss)}"]
    extra = set(e) - ENTRY_KEYS
    if extra:
        p.append(f"{eid}: unknown keys {sorted(extra)}")
    m = _ID.match(eid)
    if not m or m.group(1) not in ID_PREFIXES:
        p.append(f"{eid}: id must be '<prefix>:<name>' with prefix in {sorted(ID_PREFIXES)}")
    elif ID_PREFIXES[m.group(1)] != e["section"]:
        p.append(f"{eid}: prefix {m.group(1)!r} belongs to section {ID_PREFIXES[m.group(1)]!r}, not {e['section']!r}")
    if e["section"] not in SECTIONS:
        p.append(f"{eid}: unknown section {e['section']!r}")
    if e["label"] not in LABELS:
        p.append(f"{eid}: unknown label {e['label']!r}")
    if not (isinstance(e["kind"], str) and e["kind"]) or not (isinstance(e["name"], str) and e["name"]):
        p.append(f"{eid}: kind and name must be non-empty strings")
    if not isinstance(e["tags"], list) or not all(isinstance(t, str) and t for t in e["tags"]):
        p.append(f"{eid}: tags must be a list of non-empty strings")
    if not isinstance(e["meta"], dict):
        p.append(f"{eid}: meta must be an object")
    else:
        need = REQUIRED_META.get(e["kind"], ()) + REQUIRED_META_SECTION.get(e["section"], ())
        for k in need:
            if k not in e["meta"]:
                p.append(f"{eid}: meta.{k} is required for {e['kind']} entries")
    if not isinstance(e["files"], list):
        p.append(f"{eid}: files must be a list")
    else:
        for f in e["files"]:
            path = f.get("path", "")
            if not path or path.startswith(("/", "\\")) or ".." in path.split("/") or "\\" in path or ":" in path:
                p.append(f"{eid}: file path must be relative with forward slashes: {path!r}")
            if not _HEX64.match(str(f.get("sha256", ""))):
                p.append(f"{eid}: file {path} needs a 64-hex sha256")
            if not isinstance(f.get("bytes"), int) or f["bytes"] < 0:
                p.append(f"{eid}: file {path} needs a byte count")
    prov = e["provenance"]
    if not isinstance(prov, dict):
        return p + [f"{eid}: provenance must be an object"]
    if not _HEX64.match(str(prov.get("rom_sha256", ""))):
        p.append(f"{eid}: provenance.rom_sha256 must be 64 hex characters")
    if "builder_commit" not in prov:
        p.append(f"{eid}: provenance.builder_commit is required (null when unknown)")
    stage = prov.get("stage")
    if stage not in STAGES:
        p.append(f"{eid}: provenance.stage must be one of {sorted(STAGES)}")
    else:
        sec, labels = STAGES[stage]
        if sec != e["section"]:
            p.append(f"{eid}: stage {stage!r} produces section {sec!r}, entry says {e['section']!r}")
        if e["label"] not in labels:
            p.append(f"{eid}: stage {stage!r} may only produce labels {sorted(labels)}, entry says {e['label']!r}")
    if stage == "chr":
        if not isinstance(prov.get("chr_offset"), int) or not _HEX64.match(str(prov.get("raw_bytes_sha256", ""))):
            p.append(f"{eid}: raw CHR entries need provenance.chr_offset and raw_bytes_sha256")
    elif not (isinstance(prov.get("source_file"), str) and prov["source_file"]):
        p.append(f"{eid}: provenance.source_file (name inside the stage folder) is required")
    if e["label"] in ("captured", "composed") and not e["files"] and e["kind"] != "area":
        p.append(f"{eid}: a {e['label']} entry needs at least one file")
    if "classification" in e:
        c = e["classification"]
        if not (isinstance(c, dict) and isinstance(c.get("category"), str) and c["category"]
                and c.get("basis") in ("kind", "reference-name", "none")):
            p.append(f"{eid}: classification needs a category and a basis of kind, reference-name or none")
        elif c["category"] == "unclassified" and not c.get("note"):
            p.append(f"{eid}: an unclassified entry must say why in classification.note")
    if "loop" in e:
        if loops is not None and not _loop_exists(e["loop"], loops):
            p.append(f"{eid}: loop {e['loop']!r} is not in loops.json")
    return p


def _loop_exists(key: str, loops: dict) -> bool:
    kind, _, name = key.partition(":")
    if kind == "audio":
        return name in loops.get("audio", {}).get("assets", {})
    if kind == "panoramas":
        return name in loops.get("panoramas", {})
    return False


def validate_catalog(catalog: dict, loops: dict | None = None) -> list[str]:
    """Problems with a whole catalog: header, every entry, id and path uniqueness."""
    p: list[str] = []
    if catalog.get("schema") != SCHEMA:
        return [f"unsupported catalog schema {catalog.get('schema')!r} (this build reads {SCHEMA})"]
    if not _HEX64.match(str(catalog.get("rom_sha256", ""))):
        p.append("catalog.rom_sha256 must be 64 hex characters")
    ids, paths = set(), {}
    for e in catalog.get("entries", []):
        p += validate_entry(e, loops)
        if e.get("id") in ids:
            p.append(f"{e.get('id')}: duplicate id")
        ids.add(e.get("id"))
        if e.get("provenance", {}).get("rom_sha256") not in (None, catalog.get("rom_sha256")):
            p.append(f"{e.get('id')}: entry was built from a different ROM than the catalog")
        for f in e.get("files", []):
            if f.get("path") in paths and paths[f["path"]] != e.get("id"):
                p.append(f"{f['path']}: file listed by {paths[f['path']]} and {e.get('id')}")
            paths[f.get("path")] = e.get("id")
    return p
