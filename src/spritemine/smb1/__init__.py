"""SMB1 extraction runtime discovery for the Workbench."""
import os
from pathlib import Path

ROM_SHA = 'f61548fdf1670cffefcc4f0b7bdcdd9eaba0c226e3b74f8666071496988248de'
RGB_SHA = '1b553a30c5ae7d50c6e1907fb38a84df3a80b6028eb20fc1e81f38c8d8573cfd'

def runtime():
    fixture = next((p / "FIXTURE" for p in Path(__file__).resolve().parents
                    if p.name.upper() == "ROMMAGE"), None)
    palette = os.environ.get("SPRITEMINE_SMB1_PALETTE")
    mesen = os.environ.get("SPRITEMINE_SMB1_MESEN")
    if fixture:
        palette = palette or fixture / "SMB3/Palettes/MesenCE_2.2.1_2C02_default_rgb24.bin"
        mesen = mesen or fixture / "SMB3/EmulatorRuntime/mesence-8ef403d6b9af3207-a76dbd831587ce04/Mesen.exe"
    if not all(v and Path(v).is_file() for v in (palette, mesen)):
        raise ValueError("Set SPRITEMINE_SMB1_PALETTE and SPRITEMINE_SMB1_MESEN to the local RGB profile and emulator.")
    return Path(palette).resolve(), Path(mesen).resolve()


def audio_runtime():
    """Use an explicit trusted override or the known local project installation."""
    supplied = os.environ.get('SPRITEMINE_SMB1_GME')
    if supplied:
        path = Path(supplied)
    else:
        root = next((p for p in Path(__file__).resolve().parents if p.name.upper() == 'ROMMAGE'), None)
        path = root / 'TOOLS/GameMusicEmu/gme.dll' if root else None
    if not path or not path.is_absolute() or not path.is_file():
        raise ValueError('Set SPRITEMINE_SMB1_GME to the absolute path of the trusted Game Music Emu DLL.')
    return path.resolve()
