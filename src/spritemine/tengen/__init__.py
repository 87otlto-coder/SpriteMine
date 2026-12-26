"""Tengen Tetris NES audio. Only the verified iNES revision is supported."""
from pathlib import Path
import os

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


def complete(library):
    if set(library.entries) != {f"audio:tengen:{k:02X}" for k in COMMANDS}:
        return False
    return (any(f["path"] == PLAYER for f in library.catalog["detail_files"])
            and all(e["section"] == "audio" and any(f["path"].endswith(".wav") for f in e["files"])
                    for e in library.entries.values()))
