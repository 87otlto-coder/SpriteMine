"""Rebuild SMB3 sprites from an emulator sprite log and the ROM's tile data.

The log (written by tools/m4_levels/capture_level.lua) holds, per recorded frame, the
hardware sprite memory, palette memory, the sprite bank numbers, the split-screen mode and,
for every sprite,
which object slot or game routine wrote it. Tile pixels always come from the CHR ROM.

Labels: the arrangement and palette of a pose are ``captured``; its tile bytes are
``raw`` (CHR ROM offsets). A pose is what the game drew for one owner in one frame. It
is not claimed to be a complete character.
"""
from __future__ import annotations

import bisect
import re
import struct
from dataclasses import dataclass

from PIL import Image

PAGE = 1024
NOT_AN_OBJECT = 0xFF
SPRITES_PER_LINE = 8
HEIGHT = 16             # sprites are 8x16
SCREEN_RGB = 256 * 240 * 3
PLAYFIELD = 192
# Lines of the screen compared with the emulator. The status bar starts at line 192 in normal
# frames but was seen 12 lines higher in a frame where the game changed scroll (a dying enemy fell
# into it), so the last 16 playfield lines are not compared. Poses are still accepted down to
# PLAYFIELD: a character standing on low ground is a valid pose.
COMPARE_PLAYFIELD = 176
# In the split-screen modes (water, airship intros, and the water line of World 3-2) the game
# swaps the sprite banks from about this screen line down to hide what falls into the water.
RASTER_PARTITION, RASTER_WATERLINE, PARTITION_LINE = 0x40, 0xA0, 161
_LOCAL_LABEL = re.compile(r"PRG\d+_[0-9A-F]{4}$")


@dataclass
class Record:
    frame: int
    oam: bytes
    palette: bytes
    banks: bytes
    owners: list          # (slot, object id, PRG offset of the writing instruction) per sprite
    screen: bytes | None
    raster: int = 0       # the game's split-screen mode
    clipped: bytes = bytes(8)   # per object slot, nonzero if sprites are missing: 1 the game marked part
    #                             of it off screen, 2 a later sprite was written over one of its entries
    states: bytes = bytes(8)    # per object slot: Objects_State (2 normal, 3 shelled, 5 kicked, 6 killed, ...)


def parse(data: bytes):
    """Yield the records of one sprite log."""
    at = 0

    def take(count: int) -> bytes:
        nonlocal at
        if at + count > len(data):
            raise ValueError("Truncated sprite log")
        at += count
        return data[at - count:at]

    while at < len(data):
        frame, with_screen = struct.unpack("<IB", take(5))
        oam, palette, banks, raster = take(256), take(32), take(6), take(1)[0]
        clipped, states = take(8), take(8)
        owners = list(struct.iter_unpack("<BBI", take(64 * 6)))
        yield Record(frame, oam, palette, banks, owners, take(SCREEN_RGB) if with_screen else None, raster, clipped, states)


def chr_offset(banks: bytes, address: int, size: int) -> int:
    """CHR ROM offset of a PPU pattern address, given the game's PatTable_BankSel values."""
    if address < 0x1000:                                    # two 2 KiB banks
        page = (banks[address >> 11] & 0xFE) + ((address >> 10) & 1)
    else:                                                   # four 1 KiB banks
        page = banks[2 + ((address - 0x1000) >> 10)]
    return (page * PAGE + address % PAGE) % size


def tile_offsets(banks: bytes, tile: int, size: int) -> tuple[int, int]:
    """CHR offsets of the top and bottom halves of an 8x16 sprite."""
    base = (tile & 1) * 0x1000 + (tile & 0xFE) * 16
    return chr_offset(banks, base, size), chr_offset(banks, base + 16, size)


def sprite_pixels(tiles: bytes, attributes: int) -> list[list[int]]:
    """16 rows of 8 colour indexes from the 32 bytes of an 8x16 sprite, with flips applied."""
    rows = []
    for half in (tiles[:16], tiles[16:]):
        for row in range(8):
            rows.append([((half[row] >> (7 - c)) & 1) | (((half[row + 8] >> (7 - c)) & 1) << 1)
                         for c in range(8)])
    if attributes & 0x40:
        rows = [row[::-1] for row in rows]
    return rows[::-1] if attributes & 0x80 else rows


def visible(oam: bytes) -> list[int]:
    return [i for i in range(64) if oam[4 * i] < 0xEF]


def _tiles(chr_rom: bytes, offsets) -> bytes:
    return chr_rom[offsets[0]:offsets[0] + 16] + chr_rom[offsets[1]:offsets[1] + 16]


def verify(record: Record, chr_rom: bytes, rgb: bytes) -> tuple[int, int]:
    """(pixels compared, pixels equal) between rebuilt front sprites and the captured screen."""
    counts = check(record, chr_rom, rgb).values()
    return sum(c for c, _ in counts), sum(e for _, e in counts)


def check(record: Record, chr_rom: bytes, rgb: bytes) -> dict[int, list[int]]:
    """[pixels compared, pixels equal] for each sprite memory entry that owns a screen pixel.

    The first sprite in memory wins a pixel and only eight sprites show on a line, as on the
    hardware. Pixels won by a sprite behind the background are not compared, nor are lines below
    the split in split-screen frames.
    """
    if record.screen is None:
        return {}
    won: dict[tuple[int, int], tuple[int, int, int]] = {}
    on_line = [0] * 512
    lines = PARTITION_LINE if record.raster in (RASTER_PARTITION, RASTER_WATERLINE) else COMPARE_PLAYFIELD
    for i in visible(record.oam):
        y, tile, attributes, x = record.oam[4 * i:4 * i + 4]
        rows = sprite_pixels(_tiles(chr_rom, tile_offsets(record.banks, tile, len(chr_rom))), attributes)
        for r, row in enumerate(rows):
            line = y + 1 + r
            on_line[line] += 1
            if on_line[line] > SPRITES_PER_LINE or line >= lines:
                continue
            for c, value in enumerate(row):
                if value and 8 <= x + c < 256:
                    won.setdefault((x + c, line), (value, attributes, i))
    counts: dict[int, list[int]] = {}
    for (x, y), (value, attributes, i) in won.items():
        if attributes & 0x20:
            continue
        colour = record.palette[16 + 4 * (attributes & 3) + value] & 0x3F
        entry = counts.setdefault(i, [0, 0])
        entry[0] += 1
        entry[1] += record.screen[(y * 256 + x) * 3:(y * 256 + x) * 3 + 3] == rgb[colour * 3:colour * 3 + 3]
    return counts


class Routines:
    """Names the game routine holding a PRG offset, skipping the reference's local labels."""

    def __init__(self, label_offsets: dict[str, int]):
        pairs = sorted((offset, name) for name, offset in label_offsets.items() if not _LOCAL_LABEL.match(name))
        self.offsets = [offset for offset, _ in pairs]
        self.names = [name for _, name in pairs]

    def at(self, offset: int) -> str:
        index = bisect.bisect_right(self.offsets, offset) - 1
        return self.names[index] if offset and index >= 0 else "unknown"


def _clusters(sprites: list) -> list[list]:
    """Split sprites into groups whose 8x16 rectangles touch."""
    groups: list[list] = []
    for sprite in sprites:
        x, y = sprite[0], sprite[1]
        near = [g for g in groups if any(abs(x - a) <= 8 and abs(y - b) <= 16 for a, b, *_ in g)]
        merged = [sprite]
        for group in near:
            merged += group
            groups.remove(group)
        groups.append(merged)
    return groups


def bank_requirements(prg: bytes, label_offsets: dict[str, int]) -> dict[int, tuple[int, int]]:
    """Object id -> (bank number index, CHR page) from the game's ObjectGroup PatTableSel tables.

    Objects whose entry is zero ask for no particular page and are left out.
    """
    found = {}
    for ident in range(5 * 36):
        group, index = divmod(ident, 36)
        value = prg[label_offsets[f"ObjectGroup0{group}_PatTableSel"] + index]
        if value:
            found[ident] = (5 if value & 0x80 else 4, value & 0x7F)
    return found


def _wrong_bank(banks: bytes, tile: int, needed: tuple[int, int] | None) -> bool:
    if needed is None or not tile & 1:
        return False
    slot, page = needed
    return 2 + (tile & 0xFE) * 16 // PAGE == slot and banks[slot] != page


def poses(record: Record, chr_rom: bytes, routines: Routines, needed: dict | None = None):
    """Yield (owner, sprites, entries) for each owner whose sprites all appear to be present.

    ``owner`` is ("object", id) or ("routine", name). Each sprite is (dx, dy, top offset,
    bottom offset, attributes, colours), relative to the pose's top left corner and in
    drawing order; ``entries`` are their places in sprite memory. An object is skipped when the
    game marked part of it off screen or another sprite was written over one of its entries.
    Any pose near an edge is skipped too, including within one sprite height of the top, since
    some draw routines drop rows above the screen without marking them.

    ``needed`` comes from ``bank_requirements``. When another object has loaded a different
    page into the slot an object draws from, the game shows that other page's tiles. Such a
    pose is yielded with owner ("wrong_bank", id), because it is not a picture of the object.
    """
    owned: dict = {}
    broken: set = set()
    for i in visible(record.oam):
        y, tile, attributes, x = record.oam[4 * i:4 * i + 4]
        slot, ident, where = record.owners[i]
        if slot < 8 and record.clipped[slot]:
            continue
        offsets = tile_offsets(record.banks, tile, len(chr_rom))
        if not any(_tiles(chr_rom, offsets)):               # blank tiles are padding
            continue
        palette = 16 + 4 * (attributes & 3)
        colours = tuple(value & 0x3F for value in record.palette[palette + 1:palette + 4])
        key = (("object", ident), slot) if slot != NOT_AN_OBJECT else (("routine", routines.at(where)), None)
        if slot != NOT_AN_OBJECT and _wrong_bank(record.banks, tile, (needed or {}).get(ident)):
            broken.add(key)
        owned.setdefault(key, []).append((x, y + 1, offsets[0], offsets[1], attributes & 0xE0, colours, i))
    for (owner, slot), sprites in owned.items():
        if (owner, slot) in broken:
            owner = ("wrong_bank", owner[1])
        for group in ([sprites] if slot is not None else _clusters(sprites)):
            left, top = min(s[0] for s in group), min(s[1] for s in group)
            right, bottom = max(s[0] for s in group) + 8, max(s[1] for s in group) + 16
            if left < 16 or right > 240 or top < HEIGHT or bottom > PLAYFIELD:
                continue
            group = sorted(group, key=lambda s: s[-1])
            yield (owner, tuple((x - left, y - top, *rest) for x, y, *rest, _ in group),
                   tuple(s[-1] for s in group))


def shape(sprites: tuple, chr_rom: bytes) -> tuple:
    """What makes two poses the same picture, whatever the palette or the bank they came from."""
    return tuple(sorted((dx, dy, _tiles(chr_rom, (top, bottom)), attributes)
                        for dx, dy, top, bottom, attributes, _ in sprites))


def colour_set(sprites: tuple) -> frozenset:
    return frozenset(s[5] for s in sprites)


def choose_colours(owner_poses: list) -> list[tuple]:
    """For each pose of one owner, the captured version to draw.

    ``owner_poses`` holds, per pose, its captured colour versions as (times seen, sprites).
    A pose is drawn in the owner's most common colours if it was ever seen in them, so that a
    sheet is not a mix of level palettes; otherwise in its own most common ones.
    """
    totals: dict = {}
    for versions in owner_poses:
        for seen, sprites in versions:
            totals[colour_set(sprites)] = totals.get(colour_set(sprites), 0) + seen
    usual = max(totals, key=totals.get)
    return [max(versions, key=lambda v: (colour_set(v[1]) <= usual, v[0]))[1] for versions in owner_poses]


def fragments(owner_poses: list) -> set[int]:
    """Indices of poses that look like a larger pose of the same owner with sprites missing.

    ``owner_poses`` holds (times seen, sprites) per pose. A pose is a fragment when all its
    sprites sit in the same arrangement inside a larger pose that was seen at least ten times
    as often. This catches what the game's flags do not: draw routines that run past the end of
    sprite memory or skip rows above the screen. A small pose the game shows often is kept,
    even when a larger one contains it.
    """
    def parts(sprites: tuple, dx: int = 0, dy: int = 0) -> set:
        return {(x + dx, y + dy, top, bottom, attributes & 0xC0) for x, y, top, bottom, attributes, _ in sprites}

    found = set()
    for n, (seen, small) in enumerate(owner_poses):
        for count, large in owner_poses:
            if len(large) <= len(small) or count < 10 * seen:
                continue
            whole = parts(large)
            x, y, top, bottom, attributes, _ = small[0]
            shifts = {(a - x, b - y) for a, b, t, u, f in whole if (t, u, f) == (top, bottom, attributes & 0xC0)}
            if any(parts(small, dx, dy) <= whole for dx, dy in shifts):
                found.add(n)
                break
    return found


def mirror(picture: tuple) -> tuple:
    """The shape a pose would have if flipped left to right."""
    width = max(s[0] for s in picture) + 8
    return tuple(sorted((width - 8 - dx, dy, tiles, attributes ^ 0x40) for dx, dy, tiles, attributes in picture))


def facings(poses: list, chr_rom: bytes) -> tuple[list, list]:
    """Split poses into one facing and its mirror images, both in the same order.

    ``poses`` are sprite tuples. Returns (indexes, mirrored), where mirrored[n] is the index
    of the mirror image of indexes[n], or None. Of a pair, the one with fewer flipped sprites
    goes first, so that a row keeps one facing.
    """
    shapes = [shape(p, chr_rom) for p in poses]
    where = {s: n for n, s in enumerate(shapes)}
    first, second, done = [], [], set()
    for n, picture in enumerate(shapes):
        if n in done:
            continue
        other = where.get(mirror(picture))
        if other is not None and other != n and other not in done:
            flipped = [sum(bool(s[4] & 0x40) for s in poses[i]) for i in (n, other)]
            one, two = (other, n) if flipped[1] < flipped[0] else (n, other)
        else:
            one, two = n, None
        done.update((n, one) if two is None else (one, two))
        first.append(one)
        second.append(two)
    return first, second


def draw(sprites: tuple, chr_rom: bytes, rgb: bytes) -> Image.Image:
    """The pose as an RGBA image with a transparent background."""
    width = max(s[0] for s in sprites) + 8
    height = max(s[1] for s in sprites) + 16
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    pixels = image.load()
    for dx, dy, top, bottom, attributes, colours in reversed(sprites):      # first sprite on top
        for r, row in enumerate(sprite_pixels(_tiles(chr_rom, (top, bottom)), attributes)):
            for c, value in enumerate(row):
                if value:
                    colour = colours[value - 1]
                    pixels[dx + c, dy + r] = (*rgb[colour * 3:colour * 3 + 3], 255)
    return image


def hangs(poses: list) -> bool:
    """True when an owner mostly hangs: most of its poses (weighted by times seen) are drawn vertically flipped throughout (sprites behind the background aside).

    ``poses`` holds (times seen, sprites). The ceiling piranha plants and other upside-down objects are anchored by their top
    edge (the pipe or block they hang from stays still while the rest moves). A right-way-up object that is drawn flipped for a
    moment (a killed enemy) is not a hanging one, because most of its poses are not flipped.
    """
    def upside_down(sprites: tuple) -> bool:
        # Sprites drawn behind the background (the part of a plant at the pipe's mouth) are not flipped with the rest.
        shown = [s for s in sprites if not s[4] & 0x20]
        return bool(shown) and all(s[4] & 0x80 for s in shown)

    flipped = sum(seen for seen, sprites in poses if upside_down(sprites))
    return flipped * 2 > sum(seen for seen, _ in poses)


def sheet(images: list, mirrored: list | None = None, columns: int = 8, gap: int = 4, top: bool = False) -> Image.Image:
    """Lay poses out in equal cells, standing on a common baseline and centred.

    With ``mirrored`` (same length, None where there is no mirror image) each row of poses is
    followed by the row of their mirror images.
    """
    return sheet_layout(images, mirrored, columns, gap, top)[0]


def sheet_layout(images: list, mirrored: list | None = None, columns: int = 8, gap: int = 4, top: bool = False):
    """``sheet`` plus where each picture went: (sheet, rects of images, rects of mirrored).

    ``top`` hangs the pictures from the top of their cell instead of standing them on its bottom (for hanging objects).

    A rect is (x, y, width, height) of the picture itself inside the sheet, or None.
    """
    every = images + [i for i in mirrored or [] if i]
    width, height = max(i.width for i in every), max(i.height for i in every)
    columns = min(columns, len(images))
    lines = []
    for at in range(0, len(images), columns):
        lines.append(images[at:at + columns])
        if mirrored and any(mirrored[at:at + columns]):
            lines.append(mirrored[at:at + columns])
    rows = len(lines)
    out = Image.new("RGBA", (columns * (width + gap) + gap, rows * (height + gap) + gap), (0, 0, 0, 0))
    rects = {}
    for row, line in enumerate(lines):
        for column, image in enumerate(line):
            if image:
                at = (gap + column * (width + gap) + (width - image.width) // 2,
                      gap + row * (height + gap) + (0 if top else height - image.height))
                out.paste(image, at)
                rects[id(image)] = (*at, image.width, image.height)
    return (out, [rects.get(id(i)) for i in images],
            [rects.get(id(i)) if i else None for i in mirrored] if mirrored else [])


FRAME_RATE = 60.0988    # NES frames per second (NTSC)


def segments(frames: list, spacing: int = 1) -> list[dict]:
    """Run-length encode what each owner drew over time.

    ``frames`` is a list of (frame number, {key: (shape, state)}) in order, one entry per
    recorded frame; a key is one drawn thing (an object slot, or a routine's n-th pose). A segment
    is a stretch of recorded frames in which a key kept the same shape and state; ``frames`` in it
    counts game frames, so a segment seen on records ``spacing`` apart still gets its full length.
    """
    live: dict = {}
    done: list = []

    def close(seg: dict) -> None:
        done.append({"key": seg["key"], "shape": seg["shape"], "state": seg["state"], "start": seg["start"],
                     "frames": seg["last"] - seg["start"] + spacing})

    for frame, present in frames:
        for key in list(live):
            seg = live[key]
            if key not in present or present[key] != (seg["shape"], seg["state"]) or frame - seg["last"] > spacing:
                close(live.pop(key))
        for key, (shape, state) in present.items():
            if key in live:
                live[key]["last"] = frame
            else:
                live[key] = {"key": key, "shape": shape, "state": state, "start": frame, "last": frame}
    for seg in live.values():
        close(seg)
    return sorted(done, key=lambda s: (s["start"], str(s["key"])))


def animation_frames(images: list, steps: list[tuple[int, int]], top: bool = False):
    """Equal-size RGBA frames and their durations in milliseconds.

    ``steps`` are (index into images, game frames held). Pictures stand on a common baseline,
    centred, so a moving anchor is not reproduced: only the sequence and its timing are.
    With ``top`` they hang from a common top edge instead (an object that hangs from a ceiling pipe).
    """
    used = [images[n] for n, _ in steps]
    width, height = max(i.width for i in used), max(i.height for i in used)
    frames, durations = [], []
    for n, held in steps:
        canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        canvas.paste(images[n], ((width - images[n].width) // 2, 0 if top else height - images[n].height))
        frames.append(canvas)
        durations.append(round(held * 1000 / FRAME_RATE))
    return frames, durations


def gif_delays(durations: list[int]) -> list[int]:
    """Milliseconds in whole centiseconds, rounded on the running total so timing does not drift."""
    out, total = [], 0
    for ms in durations:
        total += ms
        centis = round(total / 10) - sum(out) // 10
        out.append(max(centis, 1) * 10)
    return out


def save_animation(frames: list, durations: list[int], gif_path, apng_path) -> None:
    """Write the same sequence as a GIF (centisecond delays) and an APNG (millisecond delays)."""
    frames[0].save(apng_path, format="PNG", save_all=True, append_images=frames[1:], duration=durations,
                   loop=0, disposal=1, blend=0)
    frames[0].save(gif_path, format="GIF", save_all=True, append_images=frames[1:],
                   duration=gif_delays(durations), loop=0, disposal=2)
