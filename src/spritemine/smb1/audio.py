"""Render individual commands with the supplied ROM's own audio routine."""
import argparse
import base64
import io
import json
from pathlib import Path
import struct
import wave

from spritemine.rom import load_rom
from spritemine.smb3_audio import GME, PERIOD_US, RATE, sha
from spritemine.smb1 import ROM_SHA


def adapter(image, queue, mask, fast=False):
    if sha(image) != ROM_SHA:
        raise ValueError("Unsupported SMB1 revision")
    # The NSF wrapper only occupies the reset code in the private playback copy.
    init = bytes([0xa9,1,0x8d,0x70,7,0xa9,mask,0x85,queue,
                  0xa9,8 if fast else 0,0x8d,0xc4,7,0x60])
    header = bytearray(128)
    header[:8] = b'NESM\x1a\x01\x01\x01'
    struct.pack_into('<HHH',header,8,0x8000,0x8000,0xf2d0)
    struct.pack_into('<H',header,110,PERIOD_US)
    struct.pack_into('<H',header,120,19997)
    return bytes(header)+init+image[16+len(init):32784]


# Queue, bit and names are annotations. Unconfirmed uses stay labelled in the player.
NAMES = {
    0xfb: ['Overworld', 'Underwater', 'Underground', 'Castle', 'Cloud bonus',
           'Pipe entrance', 'Invincibility'],
    0xfc: ['Life lost', 'Game over', 'Victory', 'Castle clear', 'Alternate ending cue',
           'Level clear', 'Time running out'],
    0xff: ['Super jump', 'Bump', 'Swim / stomp', 'Enemy hit', 'Pipe / shrink',
           'Fireball', 'Flagpole', 'Small jump'],
    0xfe: ['Coin', 'Power-up appears', 'Vine grows', 'Blast', 'Timer tally',
           'Power-up collected', 'Extra life', 'Bowser falls'],
    0xfd: ['Brick breaks', 'Bowser breath'],
    0xfa: ['Pause'],
}
GROUPS = {0xfb:'Music', 0xfc:'Events', 0xff:'Effects', 0xfe:'Effects', 0xfd:'Effects', 0xfa:'Effects'}


def requests():
    for queue, names in NAMES.items():
        for i, name in enumerate(names):
            yield queue, 1 << i, False, GROUPS[queue], name
    for i, name in enumerate(NAMES[0xfb]):
        yield 0xfb, 1 << i, True, 'Hurry', name


def boundaries(gme, nsf, ground):
    """Measure recurring engine entries separately from all audible renders."""
    probe = bytearray(nsf)
    pos = 128 + 0x76f5
    if probe[pos:pos+3] != bytes.fromhex('b9 0c f9'):
        raise ValueError('Unexpected driver revision')
    # Mark header loads on the DAC. On ground, select the first post-intro header.
    # Preserve the displaced load and return. Only the diagnostic copy uses this.
    burst = bytes.fromhex('a2 20 a9 7f 8d 11 40 a9 00 8d 11 40 ca d0 f3')
    select = bytes([0xc0, 0x12, 0xd0, len(burst)]) if ground else b''
    code = select + burst + probe[pos:pos+3] + b'\x60'
    probe[160:160+len(code)] = code
    probe[pos:pos+3] = bytes.fromhex('20 20 80')
    data = gme.render(bytes(probe), 180 if ground else 56, mute_mask=15)[::2]
    marks = []
    for i in range(0, len(data), 512):
        block = data[i:i+512]
        if max(block)>1400 and (not marks or i-marks[-1]>2500):
            marks.append(i + next(j for j, v in enumerate(block) if v>1400))
            if len(marks)==3:
                break
    if len(marks)!=3 or abs(marks[2]-2*marks[1]+marks[0])>96:
        raise ValueError(f'Inconsistent repeat points {marks}')
    # DAC onset is just after entry. Cut slightly before it, in the same phase.
    return marks[0]-96, marks[1]-96, marks


def render(gme, image, queue, mask, fast, group, name):
    nsf = adapter(image, queue, mask, fast)
    repeat = (queue==0xfb and mask!=32) or (queue==0xfc and mask==4)
    start, end, marks = boundaries(gme, nsf, queue==0xfb and mask==1) if repeat else (0, 0, [])
    seconds = end//RATE+1 if repeat else 10 if queue in (0xfb, 0xfc) else 3
    pcm = gme.render(nsf, seconds)[::2]
    if not repeat:
        # Leave a release margin after the final audible sample.
        tail = next((i for i, v in enumerate(reversed(pcm)) if abs(v)>24), None)
        if tail is None or tail < RATE//10:
            raise ValueError(f'Unchecked silence or truncated cue {name}')
        end = len(pcm)-tail+RATE//20
    pcm = pcm[:end]
    if min(pcm)<=-32768 or max(pcm)>=32767 or max(pcm)<100:
        raise ValueError(f'Invalid level for {name}')
    if gme.render(nsf, seconds)[::2][:end] != pcm:
        raise ValueError(f'Non-repeatable cue {name}')
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as stream:
        stream.setparams((1, 2, RATE, 0, 'NONE', 'NONE'))
        stream.writeframes(pcm.tobytes())
    wav = buf.getvalue()
    peaks = [max(map(abs, pcm[i*end//216:(i+1)*end//216])) for i in range(216)]
    return dict(name=name, group=group, queue=f'{queue:02X}', mask=f'{mask:02X}',
                fast=fast, samples=end, loop=start, marks=marks, peaks=peaks,
                digest=sha(wav), wav=base64.b64encode(wav).decode())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rom', type=Path)
    parser.add_argument('--gme', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    image = load_rom(args.rom).image
    if sha(image)!=ROM_SHA:
        parser.error('Unsupported SMB1 ROM')
    if args.out.exists():
        parser.error('Select a new output HTML file')
    db = capture(image, args.gme)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x', encoding='utf8') as f:
        f.write(player(db))


def capture(image, library):
    gme = GME(str(library.resolve(strict=True)))
    rows = []
    for spec in requests():
        row = render(gme, image, *spec)
        print(row['group'], row['name'], round(row['samples']/RATE, 3), flush=True)
        rows.append(row)
    db = dict(rows=rows, rom=ROM_SHA, rate=RATE, driver='F2D0', gme=sha(library.read_bytes()))
    return db


def player(db):
    html = Path(__file__).with_name('audio.html').read_text(encoding='utf-8-sig')
    return html.replace('__AUDIO__', json.dumps(db, separators=(',', ':')))


def add_audio(builder, db):
    """Keep the standalone player and expose each WAV to Explore and Export."""
    builder.check_rom(db['rom'], 'Audio')
    path = 'Audio/SMB1-Audio-Archive.html'
    builder.detail_files.append(dict(what='SMB1 audio player',
                                     **builder.write(player(db).encode('utf8'), path)))
    kinds = {'Music': 'music', 'Hurry': 'music', 'Events': 'jingle', 'Effects': 'effect'}
    for row in db['rows']:
        request = row['queue'] + '-' + row['mask']
        key = request + ('-fast' if row['fast'] else '')
        raw = base64.b64decode(row['wav'], validate=True)
        if sha(raw) != row['digest']:
            raise ValueError('WAV checksum mismatch for ' + key)
        wav = builder.write(raw, 'audio/' + key + '.wav')
        group = row['group']
        meta = dict(request=request, low_time=row['fast'], rate=db['rate'],
                    samples=row['samples'], loop_start_sample=row['loop'] or None,
                    loop_end_sample=row['samples'] if row['loop'] else None)
        if request == 'FC-10':
            meta['note'] = 'Gameplay trigger unconfirmed'
        builder.add('audio:smb1:' + key, 'audio', kinds[group], group + ' / ' + row['name'],
                    'captured', [wav], tags=[group, row['name'], 'loop' if row['loop'] else 'one-shot'],
                    provenance=dict(stage='audio', source_file=path, driver=db['driver'],
                                    gme_sha256=db['gme'], markers=row['marks']), meta=meta)


if __name__ == '__main__':
    main()
