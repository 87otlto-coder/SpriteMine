"""The unified catalog: entry model, file copying with hashes, JSON and SQLite writers."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path

from .. import classify
from .schema import LABELS, SCHEMA, SECTIONS, validate_catalog, validate_entry  # noqa: F401  (re-exported)
LOOPS_SCHEMA = 1


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class LibraryError(ValueError):
    pass


class Builder:
    """Collects entries and copies their files into one output folder. Source folders are only ever read."""

    def __init__(self, out: Path, *, rom_sha256: str, tool_commit: str | None = None, link: bool = False):
        out = Path(out)
        if out.exists() and any(out.iterdir()):
            raise FileExistsError(f"Refusing to write into a non-empty folder: {out}")
        out.mkdir(parents=True, exist_ok=True)
        self.out = out.resolve()
        self.rom_sha256 = rom_sha256
        self.tool_commit = tool_commit
        self.link = link
        self.entries: list[dict] = []
        self.ids: set[str] = set()
        self.files: dict[str, str] = {}          # relative path -> sha256
        self.loops: dict = {"schema": LOOPS_SCHEMA, "audio": {}, "panoramas": {}}
        self.detail_files: list[dict] = []        # whole source catalogues kept for reference
        self.sources: list[dict] = []             # one record per ingested stage (counts, missing parts)

    # --- files -----------------------------------------------------------------------------------------------
    def _target(self, rel: str) -> Path:
        p = (self.out / rel).resolve()
        if self.out not in p.parents:
            raise LibraryError(f"Path escapes the library: {rel}")
        return p

    def copy(self, src: Path, rel: str, expect_sha256: str | None = None) -> dict:
        src = Path(src)
        if not src.is_file():
            raise LibraryError(f"Missing source file: {src}")
        rel = rel.replace("\\", "/")
        if rel in self.files:
            raise LibraryError(f"Duplicate library path: {rel}")
        dst = self._target(rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if self.link:
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
        else:
            shutil.copy2(src, dst)
        digest = sha256_file(dst)
        if expect_sha256 and digest != expect_sha256:
            raise LibraryError(f"Hash mismatch for {src.name}: catalog says {expect_sha256[:12]}, file is {digest[:12]}")
        self.files[rel] = digest
        return {"path": rel, "sha256": digest, "bytes": dst.stat().st_size}

    def write(self, data: bytes, rel: str) -> dict:
        rel = rel.replace("\\", "/")
        if rel in self.files:
            raise LibraryError(f"Duplicate library path: {rel}")
        dst = self._target(rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        self.files[rel] = digest
        return {"path": rel, "sha256": digest, "bytes": len(data)}

    def keep_detail(self, src: Path, rel: str, what: str) -> None:
        rec = self.copy(src, rel)
        self.detail_files.append({"what": what, **rec})

    # --- entries ---------------------------------------------------------------------------------------------
    def add(self, id: str, section: str, kind: str, name: str, label: str, files: list[dict], *, tags=(),
            provenance: dict | None = None, meta: dict | None = None, loop: str | None = None) -> dict:
        if section not in SECTIONS:
            raise LibraryError(f"{id}: unknown section {section!r}")
        if label not in LABELS:
            raise LibraryError(f"{id}: unknown label {label!r}")
        if id in self.ids:
            raise LibraryError(f"Duplicate entry id: {id}")
        for f in files:
            if f["path"] not in self.files:
                raise LibraryError(f"{id}: file {f['path']} was not written by this builder")
        entry = {"id": id, "section": section, "kind": kind, "name": name, "label": label, "files": files,
                 "tags": sorted({str(t) for t in tags if t not in (None, "")}),
                 "provenance": {"rom_sha256": self.rom_sha256, "builder_commit": self.tool_commit, **(provenance or {})},
                 "meta": meta or {}}
        if loop:
            entry["loop"] = loop
        entry["classification"] = classify.classify_entry(entry)
        problems = validate_entry(entry)
        if problems:
            raise LibraryError("; ".join(problems))
        self.entries.append(entry)
        self.ids.add(id)
        return entry

    def check_rom(self, sha256: str | None, where: str) -> None:
        if sha256 and sha256 != self.rom_sha256:
            raise LibraryError(f"{where} was built from a different ROM ({sha256[:12]} vs {self.rom_sha256[:12]})")

    # --- output ----------------------------------------------------------------------------------------------
    def counts(self) -> dict:
        out: dict = {}
        for e in self.entries:
            out.setdefault(e["section"], {}).setdefault(e["label"], 0)
            out[e["section"]][e["label"]] += 1
        return out

    def finish(self, extra_report: dict | None = None) -> dict:
        from . import viewer
        self.entries.sort(key=lambda e: (SECTIONS.index(e["section"]), e["id"]))
        problems = validate_catalog({"schema": SCHEMA, "rom_sha256": self.rom_sha256, "entries": self.entries}, self.loops)
        if problems:
            raise LibraryError(f"{len(problems)} schema problem(s), first: {problems[0]}")
        catalog = {"schema": SCHEMA, "rom_sha256": self.rom_sha256, "labels": list(LABELS), "sections": list(SECTIONS),
                   "entries": self.entries, "detail_files": self.detail_files}
        report = {"schema": SCHEMA, "rom_sha256": self.rom_sha256, "builder_commit": self.tool_commit,
                  "entry_count": len(self.entries), "file_count": len(self.files), "counts": self.counts(),
                  "sources": self.sources,
                  "coverage_note": "Counts of what was assembled from the stage folders given; not a claim of complete SMB3 "
                                   "coverage. Per-stage coverage numbers stay in docs/ and in each stage's own report.",
                  **(extra_report or {})}
        loops_text = json.dumps(self.loops, indent=1, sort_keys=True) + "\n"
        (self.out / "loops.json").write_text(loops_text, "utf-8")
        (self.out / "catalog.json").write_text(json.dumps(catalog, indent=1) + "\n", "utf-8")
        (self.out / "build_report.json").write_text(json.dumps(report, indent=1) + "\n", "utf-8")
        data = {"catalog": catalog, "loops": self.loops, "report": report}
        (self.out / "catalog.js").write_text("window.SM = " + json.dumps(data, separators=(",", ":")) + ";\n", "utf-8")
        (self.out / "index.html").write_text(viewer.PAGE, "utf-8")
        write_sqlite(self.out / "catalog.sqlite", catalog)
        return report


def write_sqlite(path: Path, catalog: dict) -> bool:
    """catalog.sqlite: entries, files and (where SQLite has FTS5) a full-text index. Returns whether FTS5 was used."""
    if path.exists():
        path.unlink()
    db = sqlite3.connect(path)
    try:
        db.executescript("""
            CREATE TABLE entries(id TEXT PRIMARY KEY, section TEXT, kind TEXT, name TEXT, label TEXT, tags TEXT,
                                 loop TEXT, provenance TEXT, meta TEXT, category TEXT, subcategory TEXT);
            CREATE TABLE files(entry_id TEXT, path TEXT, sha256 TEXT, bytes INTEGER);
            CREATE INDEX files_entry ON files(entry_id);
            CREATE TABLE info(key TEXT PRIMARY KEY, value TEXT);
        """)
        for e in catalog["entries"]:
            db.execute("INSERT INTO entries VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (e["id"], e["section"], e["kind"], e["name"], e["label"], " ".join(e["tags"]), e.get("loop"),
                        json.dumps(e["provenance"], sort_keys=True), json.dumps(e["meta"], sort_keys=True),
                        e.get("classification", {}).get("category"), e.get("classification", {}).get("subcategory")))
            for f in e["files"]:
                db.execute("INSERT INTO files VALUES (?,?,?,?)", (e["id"], f["path"], f["sha256"], f["bytes"]))
        db.execute("INSERT INTO info VALUES ('schema', ?)", (str(catalog["schema"]),))
        db.execute("INSERT INTO info VALUES ('rom_sha256', ?)", (catalog["rom_sha256"],))
        fts = True
        try:
            db.execute("CREATE VIRTUAL TABLE search USING fts5(id, section, kind, name, label, tags, meta, category, subcategory)")
            db.execute("INSERT INTO search SELECT id, section, kind, name, label, tags, meta, category, subcategory FROM entries")
        except sqlite3.OperationalError:
            fts = False
        db.execute("INSERT INTO info VALUES ('fts5', ?)", ("1" if fts else "0",))
        db.commit()
        return fts
    finally:
        db.close()


def search(library: Path, text: str, *, section: str | None = None, label: str | None = None, limit: int = 50) -> list[dict]:
    db = sqlite3.connect(Path(library) / "catalog.sqlite")
    db.row_factory = sqlite3.Row
    try:
        fts = db.execute("SELECT value FROM info WHERE key='fts5'").fetchone()["value"] == "1"
        words = [w for w in "".join(c if c.isalnum() else " " for c in text).split() if w]
        where, args = [], []
        if fts and words:
            sql = "SELECT e.* FROM entries e JOIN search s ON s.id = e.id WHERE search MATCH ?"
            args.append(" ".join(f'"{w}"*' for w in words))
        else:
            sql = "SELECT e.* FROM entries e WHERE 1=1"
            for w in words:
                where.append("(e.name || ' ' || e.tags || ' ' || e.id || ' ' || e.kind || ' ' || e.meta || ' ' || ifnull(e.category,'') || ' ' || ifnull(e.subcategory,'')) LIKE ?")
                args.append(f"%{w}%")
        if section:
            where.append("e.section = ?"); args.append(section)
        if label:
            where.append("e.label = ?"); args.append(label)
        if where:
            sql += " AND " + " AND ".join(where)
        sql += " ORDER BY e.section, e.id LIMIT ?"
        args.append(limit)
        rows = [dict(r) for r in db.execute(sql, args)]
        for r in rows:
            r["files"] = [dict(f) for f in db.execute("SELECT path, sha256, bytes FROM files WHERE entry_id=?", (r["id"],))]
        return rows
    finally:
        db.close()


def verify(library: Path) -> dict:
    """Re-hash every file named in catalog.json and compare with catalog.sqlite. Returns {'checked', 'problems'}."""
    library = Path(library)
    catalog = json.loads((library / "catalog.json").read_text("utf-8"))
    loops = json.loads((library / "loops.json").read_text("utf-8")) if (library / "loops.json").is_file() else None
    problems, checked = list(validate_catalog(catalog, loops)), 0
    seen = set()
    for e in catalog["entries"]:
        for f in e["files"]:
            seen.add(f["path"])
            p = library / f["path"]
            if not p.is_file():
                problems.append(f"missing: {f['path']}")
                continue
            checked += 1
            if sha256_file(p) != f["sha256"]:
                problems.append(f"hash differs: {f['path']}")
    for d in catalog["detail_files"]:
        p = library / d["path"]
        checked += 1
        if not p.is_file() or sha256_file(p) != d["sha256"]:
            problems.append(f"detail file wrong: {d['path']}")
    db = sqlite3.connect(library / "catalog.sqlite")
    try:
        n = db.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        nf = db.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    finally:
        db.close()
    if n != len(catalog["entries"]):
        problems.append(f"sqlite has {n} entries, catalog.json has {len(catalog['entries'])}")
    if nf != len(seen) and nf != sum(len(e["files"]) for e in catalog["entries"]):
        problems.append("sqlite file rows differ from catalog.json")
    return {"checked": checked, "problems": problems}
