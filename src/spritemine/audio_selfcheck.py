"""Headless check that a GME library works with the verified ROM (the open native Windows DLL check).

Loads the library, renders the isolated coin effect and the Overworld theme twice, and prints a JSON report
(library path, architecture, whether renders are deterministic and audible, and their WAV-data hashes).
The hashes depend on the GME version, so they are reported for comparison, not asserted. Writes nothing to disk
unless --report is given. Exit code 0 only if every check passes.
"""
from __future__ import annotations
import argparse, json, platform, sys
from pathlib import Path
from . import smb3_audio as audio


def run(rom: Path, library: str | None) -> dict:
    raw = audio.read_rom(rom)
    gme = audio.GME(library)
    checks, renders = {}, {}
    for name in ('coin', 'overworld'):
        nsf = audio.build_nsf(raw, name)
        a, b = gme.render(nsf, 3), gme.render(nsf, 3)
        peak = max(map(abs, a))
        renders[name] = {'sha256': audio.sha(a.tobytes()), 'peak_pcm': peak}
        checks[f'{name}_deterministic'] = a == b
        checks[f'{name}_audible'] = peak > 1000
    return {'library': gme.path, 'python': sys.version.split()[0], 'bits': platform.architecture()[0],
            'os': platform.platform(), 'rom_sha256': audio.sha(raw), 'renders': renders, 'checks': checks,
            'passed': all(checks.values())}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('rom', type=Path); p.add_argument('--gme'); p.add_argument('--report', type=Path)
    args = p.parse_args()
    try:
        report = run(args.rom, args.gme)
    except Exception as exc:  # report plainly, including a wrong-architecture DLL
        report = {'passed': False, 'error': f'{type(exc).__name__}: {exc}'}
    text = json.dumps(report, indent=2)
    print(text)
    if args.report: args.report.write_text(text + '\n', encoding='utf-8')
    sys.exit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
