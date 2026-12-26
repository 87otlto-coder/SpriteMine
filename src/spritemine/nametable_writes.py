"""Decode the game's Graphics_Buffer into nametable writes, and draw the tiles written.

The game queues VRAM updates in ``Graphics_Buffer`` and its NMI copies them to the PPU. Each update is
``[address high, address low, flags|count, data...]`` and the list ends with a zero byte. In the flags byte bit 7 steps the
address by 32 instead of 1 and bit 6 repeats one data byte ``count`` times (see PRG030 ``GraphicsBuf_Prep_And_WaitVSync``
users). This module only decodes and draws; the throne-room panorama uses it to show the dialogue box the cinematic writes.
"""
from __future__ import annotations


def decode(buffer: bytes) -> list[tuple[int, list[int]]]:
    """``[(first VRAM address, [(address, tile), ...])]`` for one buffer; stops at the terminating zero or a truncated entry."""
    out, i = [], 0
    while i + 2 < len(buffer) and buffer[i] != 0:
        high, low, flags = buffer[i], buffer[i + 1], buffer[i + 2]
        count = flags & 0x3F or 0x40
        repeat, step = bool(flags & 0x40), 32 if flags & 0x80 else 1
        if repeat:
            if i + 3 >= len(buffer):
                break
            data = [buffer[i + 3]] * count
            i += 4
        else:
            if i + 3 + count > len(buffer):
                break
            data = list(buffer[i + 3:i + 3 + count])
            i += 3 + count
        address = high << 8 | low
        out.append((address, [(address + k * step, tile) for k, tile in enumerate(data)]))
    return out


def apply(tiles: dict, buffer: bytes, base: int = 0x2800) -> None:
    """Write the tiles of ``buffer`` that fall in the 32x30 tile screen at ``base`` into ``tiles`` as ``(column, row) -> tile``."""
    for _, writes in decode(buffer):
        for address, tile in writes:
            offset = address - base
            if 0 <= offset < 32 * 30:
                tiles[(offset % 32, offset // 32)] = tile


def draw_tiles(tiles: dict, chr_rom: bytes, bank_offset: int, first_tile: int, colours: list, size=(256, 240)):
    """An RGBA picture of ``tiles`` (transparent where nothing was written). Tile ``n`` (>= ``first_tile``) is read from
    ``chr_rom[bank_offset + (n - first_tile) * 16:]``; ``colours`` are four (r, g, b) for pixel values 0 to 3."""
    from PIL import Image
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    pixels = image.load()
    for (column, row), tile in tiles.items():
        if tile < first_tile:
            continue
        base = bank_offset + (tile - first_tile) * 16
        for y in range(8):
            low, high = chr_rom[base + y], chr_rom[base + 8 + y]
            for x in range(8):
                value = (low >> (7 - x) & 1) | (high >> (7 - x) & 1) << 1
                px, py = column * 8 + x, row * 8 + y
                if px < size[0] and py < size[1]:
                    pixels[px, py] = (*colours[value], 255)
    return image
