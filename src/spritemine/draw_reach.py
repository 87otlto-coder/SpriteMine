"""Static check of whether an SMB3 object's code can reach a sprite-drawing routine.

The reference disassembly is read as text. For each object id the ``ObjInit_`` and ``ObjNorm_``
routines named in the object tables are followed through every jump, branch, call and word table
they reach. A routine is a *drawer* when it stores into ``Sprite_RAM`` or its label contains
``Draw``. The walk over-approximates (it follows every table entry and every fall-through), so:

* no drawer reached  -> the object's code cannot draw anything of its own (strong evidence);
* a drawer reached   -> the object may draw; this does not say that it does.
"""
from __future__ import annotations

import re

LABEL = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*):", re.M)
CALL = re.compile(r"\b(?:JSR|JMP|BEQ|BNE|BCC|BCS|BPL|BMI|BVC|BVS|BLT|BGE|BRA)\s+([A-Za-z_][A-Za-z0-9_]*)")
WORD = re.compile(r"\.word\s+([^;\n]+)")
TABLE = re.compile(r"\.word\s+([A-Za-z_][A-Za-z0-9_]*)[^;\n]*;\s*Object \$([0-9A-Fa-f]{2})(?: - (\w+))?")
ENDS = ("RTS", "RTI", "JMP")


def routines(files: dict[str, str]) -> dict[str, dict]:
    """label -> {"calls": set, "draws": bool, "falls": label or None, "file": name}."""
    graph: dict[str, dict] = {}
    for name, text in files.items():
        if not name.startswith("PRG/") or not name.endswith(".asm"):
            continue
        marks = list(LABEL.finditer(text))
        for n, mark in enumerate(marks):
            end = marks[n + 1].start() if n + 1 < len(marks) else len(text)
            body = text[mark.end():end]
            code = [line.split(";")[0].strip() for line in body.splitlines()]
            code = [c for c in code if c and not c.startswith(".") and not c.endswith(":")]
            last = code[-1].split()[0].upper() if code else ""
            calls = set(CALL.findall(body))
            for words in WORD.findall(body):
                calls.update(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", words.split(";")[0]))
            label = mark["name"]
            graph[label] = {
                "calls": calls, "file": name,
                "draws": bool(re.search(r"\bSTA\s+Sprite_RAM\b", body)) or "Draw" in label,
                "falls": marks[n + 1]["name"] if n + 1 < len(marks) and last not in ENDS else None}
    return graph


def object_routines(files: dict[str, str]) -> dict[int, dict]:
    """id -> {"name", "init": [labels], "norm": [labels], "other": [labels]} from the object tables."""
    found: dict[int, dict] = {}
    for name, text in files.items():
        if not name.startswith("PRG/") or not name.endswith(".asm"):
            continue
        for label, ident, constant in TABLE.findall(text):
            entry = found.setdefault(int(ident, 16), {"name": constant, "init": [], "norm": [], "other": []})
            kind = "init" if label.startswith("ObjInit_") else "norm" if label.startswith("ObjNorm_") else "other"
            if label not in entry[kind]:
                entry[kind].append(label)
    return found


def reach(graph: dict[str, dict], starts: list[str], limit: int = 5) -> dict:
    """Routines reachable from ``starts`` and the drawers among them."""
    seen, todo = set(), [s for s in starts if s in graph]
    while todo:
        label = todo.pop()
        if label in seen:
            continue
        seen.add(label)
        node = graph[label]
        todo += [c for c in node["calls"] if c in graph and c not in seen]
        if node["falls"]:
            todo.append(node["falls"])
    drawers = sorted(label for label in seen if graph[label]["draws"])
    return {"routines_reached": len(seen), "drawers_reached": len(drawers), "drawers": drawers[:limit]}


def account(files: dict[str, str], ident: int) -> dict:
    """What the reference says about whether object ``ident`` can draw."""
    objects = object_routines(files)
    if ident not in objects:
        return {"in_object_tables": False}
    entry = objects[ident]
    graph = routines(files)
    starts = entry["init"] + entry["norm"]
    return {"in_object_tables": True, "name": entry["name"], "init": entry["init"], "norm": entry["norm"],
            "other_table_entries": entry["other"], **reach(graph, starts)}


def references(files: dict[str, str], constant: str, limit: int = 4) -> list[str]:
    """Where the code (not the object lists or the equate itself) mentions ``constant``."""
    pattern = re.compile(rf"\b{re.escape(constant)}\b")
    found = []
    for name in sorted(files):
        if not name.startswith("PRG/") or name.startswith("PRG/objects/") or not name.endswith(".asm"):
            continue
        for number, line in enumerate(files[name].splitlines(), 1):
            if pattern.search(line.split(";")[0]) and not line.lstrip().startswith(".byte"):
                found.append(f"{name}:{number}: {line.strip()[:90]}")
                if len(found) >= limit:
                    return found
    return found
