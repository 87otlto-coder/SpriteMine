"""Tengen Tetris NES assets. Only the verified iNES revision is supported."""
from pathlib import Path
import os
import re
from collections import Counter

ROM_SHA = "93be1e87830a17024e89fde85d4adb28dd6976a01a825bd713b40f505401560b"
PLAYER = "Audio/Tengen-Tetris-Audio.html"
COMMANDS = (*range(4, 8), *range(9, 26))


def audio_runtime():
    supplied = os.environ.get("SPRITEMINE_TENGEN_GME")
    root = next((p for p in Path(__file__).resolve().parents if p.name.upper() == "ROMMAGE"), None)
    path = Path(supplied) if supplied else (root / "TOOLS/GameMusicEmu/gme.dll" if root else None)
    if not path or not path.is_absolute() or not path.is_file():
        raise ValueError("Set SPRITEMINE_TENGEN_GME to the absolute path of the trusted Game Music Emu DLL.")
    return path.resolve()


GALLERY = "Visuals/Tengen-Tetris-Visuals.html"
GROUPS = {"Motion": 5, "Backgrounds": 8, "Screens": 6, "Pieces": 7,
          "Solo dancers": 6, "Paired dancers": 8, "Tile banks": 4}


def visual_id(group, title):
    prefix = "sprite" if group in ("Pieces", "Solo dancers", "Paired dancers") else "stage"
    slug = re.sub("[^a-z0-9]+", "-", (group + "-" + title).lower()).strip("-")
    return f"{prefix}:tengen:{slug}"


def complete(library):
    details = {f["path"] for f in library.catalog["detail_files"]}
    if not {GALLERY, PLAYER} <= details:
        return False
    audio = {f"audio:tengen:{k:02X}" for k in COMMANDS}
    groups = Counter()
    for key, entry in library.entries.items():
        paths = [f["path"] for f in entry["files"]]
        if key in audio:
            if entry["section"] != "audio" or not any(p.endswith(".wav") for p in paths):
                return False
            audio.remove(key)
        else:
            group = entry["meta"].get("group")
            if group not in GROUPS or not any(p.endswith(".png") for p in paths):
                return False
            if entry["meta"].get("cells", 0) > 1 and not any(p.endswith(".apng") for p in paths):
                return False
            groups[group] += 1
    return not audio and groups == GROUPS
