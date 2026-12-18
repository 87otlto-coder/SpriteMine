"""Locate installed programs and derive the validated Mesen display profile."""
from __future__ import annotations

import ctypes.util
import hashlib
import shutil
import struct
from pathlib import Path

from .. import inventory


PROFILE_SHA256 = '1b553a30c5ae7d50c6e1907fb38a84df3a80b6028eb20fc1e81f38c8d8573cfd'
PALETTE_SIGNATURE = struct.pack('<III', 0xff666666, 0xff002a88, 0xff1412a7)


def find_tool(name: str, root: Path) -> str:
    if name == 'mesen':
        candidates = [root / 'TOOLS' / 'Mesence' / 'Mesen.exe']
        names = ('Mesen.exe', 'Mesen')
    else:
        candidates = [root / 'TOOLS' / 'GameMusicEmu' / 'gme.dll']
        names = ('gme.dll',)
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate.resolve())
    for candidate in names:
        found = shutil.which(candidate)
        if found:
            return found
    if name == 'gme':
        found = ctypes.util.find_library('gme')
        if found:
            return found
    raise ValueError(f'Install {names[0]} or specify its executable/library path')


def rgb_profile_from_mesen(executable: Path) -> bytes:
    """Read the known 2C02 RGB24 transfer table from the installed Mesen 2.2.1 binary.

    Validate the complete table hash. A similar prefix can occur in another
    palette, so the signature alone is insufficient. No emulator code/data is bundled.
    """
    data = executable.read_bytes()
    start = 0
    while (at := data.find(PALETTE_SIGNATURE, start)) != -1:
        if at + 64*4 <= len(data):
            values = struct.unpack_from('<64I', data, at)
            rgb = bytes(c for v in values for c in (v >> 16 & 255, v >> 8 & 255, v & 255))
            if all(v >> 24 == 255 for v in values) and hashlib.sha256(rgb).hexdigest() == PROFILE_SHA256:
                return rgb
        start = at + 1
    raise ValueError('Installed Mesen lacks the validated 2C02 profile; use MesenCE 2.2.1 or --rgb-profile')


def acquire_reference(destination: Path) -> None:
    files = inventory.fetch_reference()
    if inventory.reference_digest(files) != inventory.REF_TEXT_SHA256:
        raise ValueError('Pinned reference digest mismatch')
    destination.mkdir(parents=True, exist_ok=False)
    for name, source in files.items():
        file = destination / name
        if not file.resolve().is_relative_to(destination.resolve()):
            raise ValueError('Unsafe reference path')
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(source.encode('latin-1'))
