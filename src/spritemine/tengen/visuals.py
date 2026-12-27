"""Reconstruct selected backgrounds and sprites from verified runtime observations."""
import base64
import collections
from functools import lru_cache
import io
import json
from pathlib import Path

from PIL import Image

from . import GALLERY, ROM_SHA, visual_id
from .capture import capture


def extract(builder, rom, work):
    rgb, takes = capture(rom, work)
    chrdata = rom.chr
    items = []

    def take(name):
        return takes[name]

    def screen(name, index):
        return takes[name].screen(index)

    @lru_cache(None)
    def tile(k, p):
        data = chrdata[k * 16:k * 16 + 16]
        im = Image.new('RGBA', (8, 8))
        colors = [(*rgb[3 * (c & 63):3 * (c & 63) + 3], 255) for c in p]
        if p[0] == 255:
            colors[0] = (0, 0, 0, 0)
        im.putdata([colors[(data[y] >> x & 1) + 2 * (data[y + 8] >> x & 1)] for y in range(8) for x in range(7, -1, -1)])
        return im

    def bg(a):
        nt = a[8736:9760]
        pal = a[512:528]
        im = Image.new('RGB', (256, 240))
        base = chrdata.find(a[544:8736]) // 16
        if not base in (0, 512):
            raise ValueError('Unknown CHR mapping')
        base += 256 * bool(a[0] & 16)
        for y in range(30):
            for x in range(32):
                p = 4 * (nt[960 + y // 4 * 8 + x // 4] >> (y & 2) * 2 + (x & 2) & 3)
                im.paste(tile(base + nt[y * 32 + x], pal[:1] + pal[p + 1:p + 4]), (8 * x, 8 * y))
        return im

    def sprites(a, start=0, count=64, box=(0, 0, 256, 240), color=None):
        im = Image.new('RGBA', box[2:])
        base = 512 * bool(a[4] & 4) + 256 * bool(a[0] & 8)
        for j in reversed(range(start, start + count)):
            y, k, f, x = a[256 + 4 * j:260 + 4 * j]
            if y >= 239:
                continue
            p = 528 + 4 * (f & 3)
            t = tile(base + k, b'\xff' + (color or a[p + 1:p + 4]))
            if f & 64:
                t = t.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if f & 128:
                t = t.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
            im.paste(t, (x - box[0], y + 1 - box[1]), t)
        return im

    def add(group, title, kind, n, i, desc, frames):
        seq = []
        cells = {}
        imgs = []
        for im, d in frames:
            im = im.convert('RGBA')
            w, h = im.size
            key = im.tobytes()
            if key not in cells:
                cells[key] = len(imgs)
                imgs.append(im)
            j = cells[key]
            if seq and seq[-1][0] == j:
                seq[-1][1] += d
            else:
                seq.append([j, d])
        count = len(imgs)
        cols = min(count, 16 if w < 100 else 12)
        atlas = Image.new('RGBA', (w * cols, h * ((count + cols - 1) // cols)))
        for j, im in enumerate(imgs):
            if not im.size == (w, h):
                raise ValueError('Inconsistent sheet cell sizes')
            atlas.paste(im, (j % cols * w, j // cols * h))
        buf = io.BytesIO()
        atlas.save(buf, 'PNG')
        items.append(dict(group=group, title=title, kind=kind, take=n, start=i, desc=desc, w=w, h=h, cols=cols, count=count, seq=seq, png=base64.b64encode(buf.getvalue()).decode()))
        publish_item(builder, items[-1], imgs, buf.getvalue())

    def verify(n, i):
        a = take(n)[i]
        b = bg(a)
        if not Image.alpha_composite(b.convert('RGBA'), sprites(a)).convert('RGB').tobytes() == screen(n, i).tobytes():
            raise ValueError('Composite differs from Mesen', (n, i))
        return b
    for name, n, i, end in [('Cathedral fireworks', 'motion', 60, 1060), ('Soft drop', 'drop', 356, 1032), ('Three line clears', 'demo', 2216, 3024), ('Solo bonus', 'dance', 444, 2508), ('Cooperative bonus', 'duet', 450, 2490)]:
        step = take(n).step
        add('Motion', name, 'Staged' if n in ('duet', 'dance') else 'Captured', n, i, f'Mesen video sampled every {step} ticks. ' + ('Bonus triggered in RAM.' if n in ('duet', 'dance') else 'Controller down held.' if n == 'drop' else 'Attract sequence.'), ((screen(n, j), step) for j in range(i, end, step)))
    for name, n, i in [('Cathedral', 'demo', 120), ('One player', 'solo', 360), ('Two players', 'mode1', 560), ('Cooperative', 'mode2', 600), ('Versus computer', 'mode3', 600), ('With computer', 'mode4', 600), ('Solo bonus stage', 'dance', 1200), ('Paired bonus stage', 'duet', 900)]:
        b = verify(n, i)
        add('Backgrounds', name, 'Decoded', n, i, 'Background tiles and palette only. ' + ('Staged bonus. ' if n in ('dance', 'duet') else '') + 'Full composite checked pixel for pixel.', [(b, 1)])
    for name, n, i in [('Title screen', 'demo', 120), ('Game select', 'solo', 180), ('Level select', 'solo', 240), ('Handicap select', 'solo', 270), ('Music select', 'solo', 300), ('Level 9 demo', 'demo', 1920)]:
        take(n)
        add('Screens', name, 'Captured', n, i, 'Original 256 × 240 framebuffer.', [(screen(n, i), 1)])
    for k, letter in enumerate('ITOJLSZ', 1):
        seen = collections.Counter((a[529:532] for t in (take('demo'), take('solo')) for i in range(t.n) if (a := t[i])[100] == k and a[256] < 235))
        color = seen.most_common(1)[0][0]
        frames = []
        poses = []
        start = 432 + 48 * (k - 1)
        for i in range(start, start + 48, 12):
            verify('pieces', i)
            a = take('pieces')[i]
            s = sprites(a, 0, 4, color=color)
            s = s.crop(s.getbbox())
            poses.append((s.size, s.tobytes()))
            c = Image.new('RGBA', (32, 32))
            c.paste(s, ((32 - s.width) // 2, (32 - s.height) // 2))
            frames.append((c, 24))
        num = len(set(poses))
        if not num == [2, 4, 1, 4, 4, 2, 2][k - 1]:
            raise ValueError('Unexpected distinct piece orientations')
        add('Pieces', letter + ' piece', 'Staged', 'pieces', start, f'{num} distinct orientation' + ('s' if num > 1 else '') + f" · palette {color.hex(' ').upper()} from normal play. Centred, 24 ticks per turn.", frames)
    for n, num, start, end in [('dance', 6, 446, 2507), ('duet', 8, 443, 2491)]:
        t = take(n)

        def actors(j):
            for i in range(start, end):
                a = t[i]
                b = 320 + 16 * j
                x = a[b + 3]
                y = a[b] + 1
                if not sorted(((a[r + 3] - x, a[r] + 1 - y) for r in range(b, b + 16, 4))) == [(0, 0), (0, 8), (8, 0), (8, 8)]:
                    raise ValueError('Unexpected dancer geometry')
                yield (sprites(a, 16 + 4 * j, 4, (x, y, 16, 16)), 1)
        for j in reversed(range(num)):
            label = 'Solo · row ' + str(6 - j) if num == 6 else ('Right' if j % 2 else 'Left') + ' · row ' + str(4 - j // 2)
            add('Solo dancers' if num == 6 else 'Paired dancers', label, 'Staged', n, start, f'Sprite slots {16 + 4 * j}–{19 + 4 * j}. Anchored to a 16 × 16 cell. Original pose timing.', actors(j))
    for j, label in enumerate(['Blocks and lettering', 'Dancer poses', 'Cathedral and border', 'Details and effects']):
        sheet = Image.new('RGB', (128, 128))
        for k in range(256):
            sheet.paste(tile(j * 256 + k, bytes([15, 0, 16, 48])), (8 * (k % 16), 8 * (k // 16)))
        add('Tile banks', label, 'Raw', 'CHR', 32784 + j * 4096, f'Page {j} · 256 tiles in ROM order. Neutral preview palette.', [(sheet, 1)])
    db = dict(sha=ROM_SHA, recipes={n: t.rec for n, t in takes.items()}, items=items)
    template = Path(__file__).with_name("gallery.html").read_text("utf8")
    html = template.replace("__DB__", json.dumps(db, separators=(",", ":")))
    builder.detail_files.append(dict(what="Tengen visual gallery", **builder.write(html.encode(), GALLERY)))


def publish_item(builder, item, images, sheet):
    """Export a native-size preview with NTSC timing and a lossless atlas."""
    group, title = item["group"], item["title"]
    key = visual_id(group, title)
    sprite = key.startswith("sprite:")
    path = "visuals/" + key.replace(":", "/")
    files = []
    if len(item["seq"]) > 1:
        frames, durations = [], []
        ticks = elapsed = 0
        for index, hold in item["seq"]:
            frames.append(images[index])
            ticks += hold
            end = round(ticks * 1000 / 60.0988)
            durations.append(end - elapsed)
            elapsed = end
        stream = io.BytesIO()
        frames[0].save(stream, "PNG", save_all=True, append_images=frames[1:],
                       duration=durations, loop=0, blend=0, disposal=0)
        files.append(builder.write(stream.getvalue(), path + ".apng"))
    files.append(builder.write(sheet, path + ".png"))
    label = {"Decoded": "decoded", "Raw": "rendered"}.get(item["kind"], "captured")
    if group == "Pieces":
        label = "rendered"
    builder.add(key, "sprites" if sprite else "graphics", group.lower().replace(" ", "-"),
                group + " / " + title, label, files, tags=[group, title, item["kind"]],
                provenance=dict(stage="sprites" if sprite else "graphics-library", source_file=GALLERY,
                                take=item["take"], start=item["start"], decoder="tengen-v1"),
                meta=dict(object_id=key, group=group, note=item["desc"], cells=item["count"],
                          columns=item["cols"], sequence=item["seq"], ticks_per_second=60.0988))
