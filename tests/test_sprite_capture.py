"""Synthetic tests for rebuilding sprites from an emulator log; no game data."""
import struct

import pytest

from spritemine import sprite_capture as sprites

RGB = bytes(value for colour in range(64) for value in (colour, colour * 2, colour * 3))
BANKS = bytes([0, 2, 4, 5, 6, 7])


def chr_rom() -> bytes:
    data = bytearray(8 * 1024)
    # Tile $01 is in the second pattern table: page BANKS[2] = 4. Top half draws colour 1
    # in its left column, bottom half colour 2 in its right column.
    top = 4 * 1024
    data[top:top + 8] = b"\x80" * 8
    data[top + 16 + 8:top + 16 + 16] = b"\x01" * 8
    return bytes(data)


def oam(*entries) -> bytes:
    memory = bytearray([0xF8, 0, 0, 0] * 64)
    for i, entry in enumerate(entries):
        memory[4 * i:4 * i + 4] = bytes(entry)
    return bytes(memory)


def palette() -> bytes:
    values = bytearray(32)
    values[17:20] = bytes([1, 2, 3])
    return bytes(values)


def record(entries, owners=(), screen=None, raster=0) -> sprites.Record:
    padded = list(owners) + [(0xFF, 0xFF, 0)] * (64 - len(owners))
    return sprites.Record(1, oam(*entries), palette(), BANKS, padded, screen, raster)


def screen_with(pixels: dict) -> bytes:
    data = bytearray(sprites.SCREEN_RGB)
    for (x, y), colour in pixels.items():
        data[(y * 256 + x) * 3:(y * 256 + x) * 3 + 3] = RGB[colour * 3:colour * 3 + 3]
    return bytes(data)


def test_banks_map_both_pattern_tables():
    assert sprites.tile_offsets(BANKS, 0x01, 8192) == (4096, 4112)      # 1 KiB bank at $1000
    assert sprites.tile_offsets(BANKS, 0x40, 8192) == (1024, 1040)      # second half of a 2 KiB bank
    assert sprites.tile_offsets(BANKS, 0x80, 8192) == (2048, 2064)      # second 2 KiB bank


def test_flips_and_screen_check():
    plain = {(50, 101 + r): 1 for r in range(8)} | {(57, 109 + r): 2 for r in range(8)}
    frame = record([(100, 1, 0, 50)], screen=screen_with(plain))
    assert sprites.verify(frame, chr_rom(), RGB) == (16, 16)
    mirrored = record([(100, 1, 0x40, 50)], screen=screen_with(plain))
    assert sprites.verify(mirrored, chr_rom(), RGB) == (16, 0)
    behind = record([(100, 1, 0x20, 50)], screen=screen_with({}))
    assert sprites.verify(behind, chr_rom(), RGB) == (0, 0)


def test_split_screen_lines_below_the_water_are_not_compared():
    frame = record([(152, 1, 0, 50)], screen=screen_with({}), raster=sprites.RASTER_PARTITION)
    compared, _ = sprites.verify(frame, chr_rom(), RGB)
    assert compared == 8          # lines 153 to 160 of the top half only


def test_only_eight_sprites_show_on_a_line():
    entries = [(100, 1, 0, 20 + 10 * i) for i in range(9)]
    compared, _ = sprites.verify(record(entries, screen=screen_with({})), chr_rom(), RGB)
    assert compared == 8 * 16


def test_poses_are_grouped_by_owner_and_clipped_ones_are_left_out():
    routines = sprites.Routines({"Draw_Thing": 100, "PRG000_C000": 150, "Other_Draw": 200})
    entries = [(100, 1, 0, 50), (100, 1, 0x40, 58), (60, 1, 0, 100), (60, 1, 0, 180), (80, 1, 0, 8)]
    owners = [(2, 0x72, 0), (2, 0x72, 0), (0xFF, 0xFF, 160), (0xFF, 0xFF, 160), (3, 0x6C, 0)]
    found = list(sprites.poses(record(entries, owners), chr_rom(), routines))
    assert [owner for owner, _ in found] == [("object", 0x72), ("routine", "Draw_Thing"),
                                             ("routine", "Draw_Thing")]      # two separate clusters
    pose = found[0][1]
    assert [(s[0], s[1], s[4]) for s in pose] == [(0, 0, 0), (8, 0, 0x40)]
    assert pose[0][5] == (1, 2, 3)


def test_same_picture_from_another_bank_has_the_same_shape_and_draws_transparent():
    data = bytearray(chr_rom())
    data[6 * 1024:6 * 1024 + 32] = data[4 * 1024:4 * 1024 + 32]
    one = ((0, 0, 4096, 4112, 0, (1, 2, 3)),)
    two = ((0, 0, 6144, 6160, 0, (4, 5, 6)),)
    assert sprites.shape(one, bytes(data)) == sprites.shape(two, bytes(data))
    image = sprites.draw(one, bytes(data), RGB)
    assert image.size == (8, 16)
    assert image.getpixel((0, 0)) == (1, 2, 3, 255) and image.getpixel((1, 0))[3] == 0
    assert sprites.sheet([image] * 9).size == (8 * 12 + 4, 2 * 20 + 4)


def test_log_records_are_parsed_and_truncation_is_refused():
    body = oam() + palette() + BANKS + b"\x40" + struct.pack("<BBI", 1, 2, 3) * 64
    log = struct.pack("<IB", 7, 0) + body + struct.pack("<IB", 8, 1) + body + bytes(sprites.SCREEN_RGB)
    records = list(sprites.parse(log))
    assert [r.frame for r in records] == [7, 8]
    assert records[0].screen is None and len(records[1].screen) == sprites.SCREEN_RGB
    assert records[0].owners[63] == (1, 2, 3) and records[0].banks == BANKS and records[0].raster == 0x40
    with pytest.raises(ValueError, match="Truncated"):
        list(sprites.parse(log[:-1]))
