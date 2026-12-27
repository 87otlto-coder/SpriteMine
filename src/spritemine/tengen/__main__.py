"""Build the Tengen sound library from a private ROM and its own driver."""
import argparse
import base64
import io
import json
from math import ceil
from pathlib import Path
import struct
import tempfile
import wave

from ..rom import load_rom
from ..smb3_audio import GME, PERIOD_US, RATE, sha
from ..unified.catalog import Builder, verify
from . import COMMANDS, PLAYER, ROM_SHA

# Observed driver ticks at recurring four-channel pointer states for this digest.
# Loginska changes speed after its opening pass. Repeat the second pass.
RETURNS = {4: (0, 6267, 11953), 5: (0, 4188, 8377),
           6: (73, 1353, 2633), 7: (196, 3740, 7285, 10830, 14374)}
NAMES = {4: "Loginska", 5: "Bradinsky", 6: "Karinka", 7: "Troika",
         9: "Title screen", 10: "Game over", 11: "Level advance",
         19: "Score cue", 20: "Menu cursor", 21: "Menu confirm"}


def annotate(k):
    if k in RETURNS:
        return "Music", NAMES[k], "Music selection table $A043"
    if k in (20, 21):
        return "Effects", NAMES[k], "Menu input handler"
    if k >= 22:
        return "Effects", f"Random variation {k-21}", "Selected from the four-entry table at $AA6C"
    event = k <= 13
    name = NAMES.get(k, f"{'Event' if event else 'Effect'} ${k:02X}")
    evidence = "Likely use · inferred from call site" if k in NAMES else "Gameplay trigger unconfirmed"
    return "Events" if event else "Effects", name, evidence


def adapter(rom, command):
    if rom.metadata.rom_sha256 != ROM_SHA or command not in COMMANDS:
        raise ValueError("Unsupported Tengen ROM or command")
    # Init the driver, then enqueue one request. The original PRG remains untouched.
    init = bytes.fromhex("20 79 cf a9") + bytes([command]) + bytes.fromhex("4c b1 cf")
    header = bytearray(128)
    header[:8] = b"NESM\x1a\x01\x01\x01"
    struct.pack_into("<HHH", header, 8, 0x8000, 0x8000, 0xcfca)
    struct.pack_into("<H", header, 110, PERIOD_US)
    struct.pack_into("<H", header, 120, 19997)
    return bytes(header) + init + rom.prg[len(init):]


def clock(rom, gme):
    """Measure samples per driver call with an isolated marker every 256 ticks."""
    buf = bytearray(adapter(rom, 4))
    struct.pack_into("<H", buf, 12, 0x8040)
    code = bytes.fromhex("ee0007 d00f a220 a97f8d1140 a9008d1140 ca d0f3 60")
    buf[192:192+len(code)] = code
    pcm = gme.render(bytes(buf), 18, mute_mask=15)[::2]
    hits = []
    for i in range(0, len(pcm), 512):
        block = pcm[i:i+512]
        if max(block) > 1400 and (not hits or i-hits[-1] > 2400):
            hits.append(i + next(j for j, v in enumerate(block) if v > 1400))
    gaps = [b-a for a, b in zip(hits, hits[1:])]
    if len(hits) != 4 or max(gaps)-min(gaps) > 96 or not 798 < min(gaps)/256 < 800:
        raise ValueError("Unstable Tengen playback clock")
    return (hits[-1]-hits[0]) / (len(gaps)*256)


def render(rom, gme, k, period):
    group, name, note = annotate(k)
    ticks = RETURNS.get(k, ())
    start = end = 0
    if ticks:
        i = 1 if k == 4 else 0
        start, end = [round((t+1)*period)-64 for t in ticks[i:i+2]]
    seconds = ceil(end/RATE)+1 if end else 40 if k in (9, 13) else 6
    nsf = adapter(rom, k)
    data = gme.render(nsf, seconds)
    pcm = data[::2]
    if pcm != data[1::2]:
        raise ValueError(f"Unexpected stereo data for {name}")
    del data
    if not ticks:
        tail = next((i for i, v in enumerate(reversed(pcm)) if abs(v) > 24), None)
        if tail is None or tail <= RATE//10:
            raise ValueError(f"Missing or truncated cue {name}")
        end = len(pcm)-tail+RATE//20
    pcm = pcm[:end]
    if len(pcm) != end or min(pcm) <= -32768 or not 200 < max(pcm) < 32767:
        raise ValueError(f"Invalid audio level or duration for {name}")
    if pcm != gme.render(nsf, seconds)[:end*2:2]:
        raise ValueError(f"Non-repeatable cue {name}")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        stream.writeframes(pcm.tobytes())
    wav = buf.getvalue()
    peaks = [max(map(abs, pcm[i*end//216:(i+1)*end//216])) for i in range(216)]
    return dict(group=group, name=name, note=note, command=f"{k:02X}", samples=end,
                loop=start, returns=ticks, peaks=peaks, digest=sha(wav), wav=base64.b64encode(wav).decode())


def publish(builder, rows, period, dll_sha):
    if ([r["command"] for r in rows] != [f"{k:02X}" for k in COMMANDS]
            or len({r["digest"] for r in rows}) != len(COMMANDS)):
        raise ValueError("Incomplete or duplicate Tengen cues")
    for r in rows:
        key = r["command"]
        wav = base64.b64decode(r["wav"], validate=True)
        if sha(wav) != r["digest"]:
            raise ValueError(f"Invalid WAV digest for {key}")
        media = builder.write(wav, f"audio/{key}.wav")
        kind = {"Music": "music", "Events": "jingle", "Effects": "effect"}[r["group"]]
        builder.add("audio:tengen:"+key, "audio", kind, r["group"]+" / "+r["name"], "captured",
                    [media], tags=[r["group"], r["name"], "loop" if r["loop"] else "one-shot"],
                    provenance=dict(stage="audio", source_file=PLAYER, driver="CFCA", gme_sha256=dll_sha,
                                    return_ticks=r["returns"], samples_per_tick=period),
                    meta=dict(request=key, note=r["note"], rate=RATE, samples=r["samples"],
                              loop_start_sample=r["loop"] or None,
                              loop_end_sample=r["samples"] if r["loop"] else None))
    db = dict(rows=rows, rom=ROM_SHA, gme=dll_sha, rate=RATE, driver="CFCA", samplesPerTick=period)
    template = Path(__file__).with_name("player.html").read_text(encoding="utf-8-sig")
    page = template.replace("__AUDIO__", json.dumps(db, separators=(",", ":")))
    builder.detail_files.append(dict(what="Tengen sound archive", **builder.write(page.encode(), PLAYER)))
    builder.finish(dict(game="tengen", coverage_note="Selected Tengen visuals and isolated audio. Some gameplay labels are tentative."))
    index = builder.out / "index.html"
    index.write_text(index.read_text("utf8").replace("SMB3 library", "Tetris (Tengen) library").replace(
        "Super Mario Bros. 3 (US PRG1)", "Tetris (Tengen)"), encoding="utf8")
    problems = verify(builder.out)["problems"]
    if problems:
        raise ValueError(problems[0])


def build(source, output, dll):
    rom = load_rom(source)
    if rom.metadata.rom_sha256 != ROM_SHA:
        raise ValueError("Unsupported Tengen Tetris revision")
    if output.exists():
        raise FileExistsError(output)
    gme = GME(str(dll.resolve(strict=True)))
    period = clock(rom, gme)
    rows = []
    for k in COMMANDS:
        print(f"Capturing {len(rows)+1}/{len(COMMANDS)} · {annotate(k)[1]}", flush=True)
        rows.append(render(rom, gme, k, period))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        builder = Builder(Path(temp)/"library", rom_sha256=ROM_SHA)
        from .visuals import extract
        extract(builder, rom, Path(temp))
        publish(builder, rows, period, sha(dll.read_bytes()))
        builder.out.rename(output.resolve())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--gme", type=Path, required=True)
    args = parser.parse_args()
    build(args.rom, args.out, args.gme)
