"""Private, deterministic Mesen runs for the supported Tengen revision."""
import hashlib
import os
from pathlib import Path
import subprocess

from PIL import Image

from . import ROM_SHA
from ..smb1 import runtime


def plans():
    solo = "170:;5:start;" + "35:;5:start;" * 4
    modes = ["170:;5:start;" + "6:;2:down;" * i + "15:;5:start;" + "35:;5:start;" * 3 + "270:"
             for i in range(1, 5)]
    # Enter the bonus state, set the timer and select the performer counts.
    bonus = [(442, 442, 0x29, 3), (442, 442, 0x6A, 13), (442, 442, 0x32, 32)]
    rotations = []
    for i in range(28):
        start = 420 + 12*i
        for addr, value in [(0x64, i//4+1), (0x68, i%4), (0x60, 12), (0x62, 7)]:
            rotations.append((start, start+11, addr, value))
    yield "motion", "1060:", 5, []
    yield "demo", "3600:", 8, []
    yield "drop", solo+"700:down", 4, []
    yield "solo", solo+"700:down", 30, []
    for i, pad in enumerate(modes, 1):
        yield f"mode{i}", pad, 40, []
    yield "pieces", solo+"460:", 12, rotations
    yield "dance", solo+"2400:", 12, bonus+[(442, 442, 112, 6)]
    yield "duet", modes[1]+";2300:", 30, bonus+[(442, 442, 112, 4), (442, 442, 113, 4)]


class Take:
    """Each tick has zero page, sprite RAM and palette. Sample ticks also have CHR and nametables."""

    def __init__(self, directory, recipe):
        self.folder = directory
        self.rec = recipe
        self.step = recipe["interval"]
        self.n = recipe["n"]
        self.data = (directory / "frames.bin").read_bytes()
        if len(self.data) != 544*self.n + 10240*len(range(0, self.n, self.step)):
            raise ValueError(f"Truncated capture in {directory.name}")

    def __getitem__(self, i):
        if not 0 <= i < self.n:
            raise IndexError(i)
        start = i*544 + ((i+self.step-1)//self.step)*10240
        return self.data[start:start+(544 if i % self.step else 10784)]

    def screen(self, i):
        return Image.frombytes("RGB", (256, 240), (self.folder / f"{i}.rgb").read_bytes())


def capture(rom, work):
    digest = lambda data: hashlib.sha256(data).hexdigest()
    if digest(rom.image) != ROM_SHA:
        raise ValueError("Unsupported Tengen revision")
    palette, exe = runtime()
    rgb = palette.read_bytes()
    if len(rgb) != 192:
        raise ValueError("Expected 64 RGB palette entries")
    script = Path(__file__).with_name("visual.lua")
    source = work / "source.nes"
    source.write_bytes(rom.image)
    provenance = dict(rom=ROM_SHA, exe=digest(exe.read_bytes()), lua=digest(script.read_bytes()),
                      palette=digest(rgb))
    takes = {}
    for name, pad, interval, rules in plans():
        print(f"Capturing Tengen visuals: {name}", flush=True)
        directory = work / name
        directory.mkdir()
        env = dict(os.environ, TV_DIR=str(directory), TV_PAD=pad, TV_INTERVAL=str(interval),
                   TV_RAM=";".join(",".join(map(str, row)) for row in rules))
        subprocess.run([str(exe), "--testRunner", "--timeout=90", "--doNotSaveSettings",
                        str(script), str(source)], env=env, cwd=exe.parent, check=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=110)
        n = sum(int(step.split(":")[0]) for step in pad.split(";"))
        takes[name] = Take(directory, dict(provenance, pad=pad, interval=interval, rules=rules, n=n))
    return rgb, takes
