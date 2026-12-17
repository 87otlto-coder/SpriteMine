"""Run SMB3's own sound engine on the project's 6502 core and log every APU register write per frame.

This is a *captured* record of what the original engine does, frame by frame, with no emulator audio in between:
(frame, register, value) for $4000-$4017. It supports an exact loop test in game frames (the register-write stream
repeats), which replaces the 2 ms loop-marker inference used with Game Music Emu. It does not render audio.

The adapter mirrors the NSF used by `smb3_audio`: PRG banks 28/29 at $A000/$C000, bank 31 fixed at $E000, one
request written to its queue, then `Sound_Engine_Begin` ($A000) called once per frame.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import cpu6502, smb3_audio as audio

ENTRY = 0xA000
FRAME_LIMIT = 20000


class TracingMachine(cpu6502.Machine):
    """The core with the APU register file observed (writes logged, reads return the last value written)."""

    def __init__(self, prg: bytes):
        super().__init__(prg)
        self.log: list[tuple[int, int]] = []
        self.regfile = bytearray(0x18)

    def write(self, address: int, value: int):
        address &= 0xFFFF
        if 0x4000 <= address <= 0x4017:
            self.log.append((address, value & 0xFF))
            self.regfile[address - 0x4000] = value & 0xFF
            return
        super().write(address, value)

    def read(self, address: int) -> int:
        if 0x4000 <= (address & 0xFFFF) <= 0x4017:
            return 0
        return super().read(address)


def trace(prg: bytes, queue: int, value: int, frames: int) -> list[tuple[tuple[int, int], ...]]:
    """Per-frame tuples of (register, value) writes. Frame 0 is the init plus the first engine call."""
    if len(prg) != 262144 or queue not in range(0x04F1, 0x04F8) or not 1 <= value <= 255:
        raise ValueError('Invalid PRG size or audio request')
    if not 1 <= frames <= FRAME_LIMIT:
        raise ValueError(f'frames must be 1..{FRAME_LIMIT}')
    m = TracingMachine(prg)
    m.set_banks(audio.BANKS[0], audio.BANKS[1])
    m.write(0x4015, 0); m.write(0x4015, 0x0F)       # same as the NSF init routine
    m.write(queue, value)
    out = []
    for _ in range(frames):
        start = len(m.log)
        m.call(ENTRY)
        out.append(tuple(m.log[start:]))
    return out


def find_loop(stream: list, *, min_cycles: int = 2, min_coverage: float = 0.5) -> dict | None:
    """Smallest period P such that the write stream is exactly periodic from some frame `start` to the end,
    with at least `min_cycles` whole cycles after `start`, the repeating part covering at least `min_coverage` of
    the stream (so two equal last frames are not mistaken for a loop), and writes inside the cycle.
    None if there is none. The caller must trace long enough to hold several cycles."""
    n = len(stream)
    for period in range(2, n // min_cycles + 1):  # period 1 is the idle state of a finished sound, see find_settle
        last_bad = -1
        for i in range(n - period - 1, -1, -1):
            if stream[i] != stream[i + period]:
                last_bad = i
                break
        start = last_bad + 1
        if n - start < min_cycles * period or n - start < min_coverage * n:
            continue
        cycle = stream[start:start + period]
        if not any(cycle) or len(set(cycle)) == 1:   # silent or constant: an idle state, not a loop
            continue
        return {'start_frame': start, 'period_frames': period, 'cycles_observed': (n - start) // period,
                'seconds': period * audio.PERIOD_US / 1e6}
    return None


def find_settle(stream: list, *, min_frames: int = 120) -> int | None:
    """First frame from which every later frame has identical writes (a one-shot sound has finished and the
    engine only repeats its idle writes), provided that state lasts at least `min_frames` frames. None otherwise,
    which is what a looping song gives."""
    n = len(stream)
    if n < 2:
        return None
    i = n - 1
    while i > 0 and stream[i - 1] == stream[n - 1]:
        i -= 1
    return i if n - i >= min_frames else None


SCHEMA = 1
ESCALATION = (4000, 9000, FRAME_LIMIT)   # trace lengths tried in turn; the ending needs more than 8,000 frames


def confirm_loops(prg: bytes, requests, escalation=ESCALATION) -> dict:
    """Exact loop length in game frames for each music request, from the register-write stream.

    Returns {name: {start_frame, period_frames, cycles_observed, seconds, frames_traced}} or, when no exact loop
    shows up within the longest trace, {name: {period_frames: None, frames_traced}}. Frame counts only (no register
    data), so the result is small. It is a *captured* fact about the engine, not decoded music."""
    out = {}
    for req in requests:
        if req.category != 'music':
            continue
        for frames in escalation:
            loop = find_loop(trace(prg, req.queue, req.value, frames))
            if loop:
                out[req.name] = {**loop, 'frames_traced': frames}
                break
        else:
            out[req.name] = {'period_frames': None, 'frames_traced': escalation[-1]}
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('rom', type=Path)
    p.add_argument('--name', help='request name from spritemine.audio_catalog')
    p.add_argument('--all-music', type=Path, metavar='SUMMARY_JSON',
                   help='confirm the exact loop of every music request and write a small frame-count summary')
    p.add_argument('--frames', type=int, default=7200)
    p.add_argument('--out', type=Path, help='write the register log as JSON (private; never commit)')
    args = p.parse_args()
    from . import audio_catalog
    if args.all_music:
        raw = audio.read_rom(args.rom)
        loops = confirm_loops(raw[16:16 + 262144], audio_catalog.REQUESTS)
        summary = {'schema': SCHEMA, 'rom_sha256': audio.sha(raw), 'play_period_us': audio.PERIOD_US,
                   'label': 'captured', 'method': 'ROM sound engine on spritemine.cpu6502, exact register-stream period',
                   'loops': loops}
        args.all_music.write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        print(f"{sum(v['period_frames'] is not None for v in loops.values())} of {len(loops)} music loops confirmed")
        return
    if not args.name:
        p.error('give --name or --all-music')
    req = next(r for r in audio_catalog.REQUESTS if r.name == args.name)
    raw = audio.read_rom(args.rom)
    stream = trace(raw[16:16 + 262144], req.queue, req.value, args.frames)
    loop = find_loop(stream)
    report = {'name': req.name, 'queue': req.queue, 'value': req.value, 'frames': len(stream),
              'writes': sum(map(len, stream)), 'loop': loop, 'settles_from_frame': find_settle(stream), 'rom_sha256': audio.sha(raw),
              'label': 'captured', 'method': 'ROM sound engine on spritemine.cpu6502, APU writes logged'}
    print(json.dumps(report, indent=2))
    if args.out:
        args.out.write_text(json.dumps({**report, 'stream': [[list(w) for w in f] for f in stream]}) + '\n')


if __name__ == '__main__':
    main()
