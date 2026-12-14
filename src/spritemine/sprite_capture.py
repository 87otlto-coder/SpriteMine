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
SCREEN_RGB = 256 * 240 * 3
PLAYFIELD = 192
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
        owners = list(struct.iter_unpack("<BBI", take(64 * 6)))
        yield Record(frame, oam, palette, banks, owners, take(SCREEN_RGB) if with_screen else None, raster)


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
    """(pixels compared, pixels equal) between rebuilt front sprites and the captured screen.

    The first sprite in memory wins a pixel and only eight sprites show on a line, as on the
    hardware. Pixels won by a sprite behind the background are not compared, nor are lines below
    the split in split-screen frames.
    """
    if record.screen is None:
        return 0, 0
    won: dict[tuple[int, int], tuple[int, int]] = {}
    on_line = [0] * 512
    lines = PARTITION_LINE if record.raster in (RASTER_PARTITION, RASTER_WATERLINE) else PLAYFIELD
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
                    won.setdefault((x + c, line), (value, attributes))
    compared = equal = 0
    for (x, y), (value, attributes) in won.items():
        if attributes & 0x20:
            continue
        colour = record.palette[16 + 4 * (attributes & 3) + value] & 0x3F
        compared += 1
        equal += record.screen[(y * 256 + x) * 3:][:3] == rgb[colour * 3:colour * 3 + 3]
    return compared, equal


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


def poses(record: Record, chr_rom: bytes, routines: Routines):
    """Yield (owner, sprites) for each owner whose sprites are wholly inside the screen.

    ``owner`` is ("object", id) or ("routine", name). Each sprite is (dx, dy, top offset,
    bottom offset, attributes, colours), relative to the pose's top left corner and in
    drawing order. Poses near an edge are skipped because the game clips objects there.
    """
    owned: dict = {}
    for i in visible(record.oam):
        y, tile, attributes, x = record.oam[4 * i:4 * i + 4]
        slot, ident, where = record.owners[i]
        offsets = tile_offsets(record.banks, tile, len(chr_rom))
        if not any(_tiles(chr_rom, offsets)):               # blank tiles are padding
            continue
        palette = 16 + 4 * (attributes & 3)
        colours = tuple(value & 0x3F for value in record.palette[palette + 1:palette + 4])
        key = (("object", ident), slot) if slot != NOT_AN_OBJECT else (("routine", routines.at(where)), None)
        owned.setdefault(key, []).append((x, y + 1, offsets[0], offsets[1], attributes & 0xE0, colours))
    for (owner, slot), sprites in owned.items():
        for group in ([sprites] if slot is not None else _clusters(sprites)):
            left, top = min(s[0] for s in group), min(s[1] for s in group)
            right, bottom = max(s[0] for s in group) + 8, max(s[1] for s in group) + 16
            if left < 16 or right > 240 or top < 8 or bottom > PLAYFIELD:
                continue
            group = sorted(group, key=lambda s: sprites.index(s))
            yield owner, tuple((x - left, y - top, *rest) for x, y, *rest in group)


def shape(sprites: tuple, chr_rom: bytes) -> tuple:
    """What makes two poses the same picture, whatever the palette or the bank they came from."""
    return tuple(sorted((dx, dy, _tiles(chr_rom, (top, bottom)), attributes)
                        for dx, dy, top, bottom, attributes, _ in sprites))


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


def sheet(images: list, columns: int = 8, gap: int = 4) -> Image.Image:
    """Lay poses out in a grid of equal cells."""
    width, height = max(i.width for i in images), max(i.height for i in images)
    columns = min(columns, len(images))
    rows = (len(images) + columns - 1) // columns
    out = Image.new("RGBA", (columns * (width + gap) + gap, rows * (height + gap) + gap), (0, 0, 0, 0))
    for n, image in enumerate(images):
        out.paste(image, (gap + (n % columns) * (width + gap), gap + (n // columns) * (height + gap)))
    return out
