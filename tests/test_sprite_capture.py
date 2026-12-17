"""Synthetic tests for rebuilding sprites from an emulator log; no game data."""
import struct

import pytest
from PIL import Image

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


def record(entries, owners=(), screen=None, raster=0, clipped=bytes(8)) -> sprites.Record:
    padded = list(owners) + [(0xFF, 0xFF, 0)] * (64 - len(owners))
    return sprites.Record(1, oam(*entries), palette(), BANKS, padded, screen, raster, clipped)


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
    assert [owner for owner, _, _ in found] == [("object", 0x72), ("routine", "Draw_Thing"),
                                             ("routine", "Draw_Thing")]      # two separate clusters
    pose = found[0][1]
    assert [(s[0], s[1], s[4]) for s in pose] == [(0, 0, 0), (8, 0, 0x40)]
    assert pose[0][5] == (1, 2, 3) and found[0][2] == (0, 1)
    hidden = sprites.poses(record(entries, owners, clipped=bytes([0, 0, 1, 0, 0, 0, 0, 0])), chr_rom(), routines)
    assert ("object", 0x72) not in [owner for owner, _, _ in hidden]


def test_poses_within_one_sprite_of_the_top_are_left_out():
    routines = sprites.Routines({})
    for y, expected in ((10, 0), (15, 1)):
        assert len(list(sprites.poses(record([(y, 1, 0, 50)], [(2, 0x72, 0)]), chr_rom(), routines))) == expected


def test_a_pose_drawn_from_another_objects_page_is_set_apart():
    routines = sprites.Routines({})
    entries, owners = [(100, 1, 0, 50)], [(2, 0x70, 0)]
    for page, expected in ((BANKS[2], "object"), (9, "wrong_bank")):
        found = list(sprites.poses(record(entries, owners), chr_rom(), routines, {0x70: (2, page)}))
        assert [owner for owner, _, _ in found] == [(expected, 0x70)]


def test_bank_requirements_read_the_object_tables():
    prg = bytearray(5 * 36)
    prg[1], prg[36 + 2] = 11, 0x80 | 79
    labels = {f"ObjectGroup0{g}_PatTableSel": 36 * g for g in range(5)}
    assert sprites.bank_requirements(bytes(prg), labels) == {1: (4, 11), 38: (5, 79)}


def test_sheets_use_an_owners_usual_colours_when_a_pose_was_seen_in_them():
    green, blue = (1, 2, 3), (4, 5, 6)

    def pose(dx, colours):
        return ((dx, 0, 0, 16, 0, colours),)

    chosen = sprites.choose_colours([[(9, pose(0, blue)), (2, pose(0, green))],
                                     [(50, pose(1, green))], [(1, pose(2, blue))]])
    assert [p[0][5] for p in chosen] == [green, green, blue]


def test_fragments_are_rare_pieces_of_a_common_pose():
    def part(dx, dy, tile):
        return (dx, dy, tile, tile + 16, 0, (1, 2, 3))

    whole = (part(0, 0, 0), part(8, 0, 32), part(0, 16, 64), part(8, 16, 96))
    top, bottom = (part(0, 0, 0), part(8, 0, 32)), (part(0, 0, 64), part(8, 0, 96))
    other = (part(0, 0, 640),)
    assert sprites.fragments([(100, whole), (1, top), (2, bottom), (500, top), (1, other)]) == {1, 2}


def test_mirrored_poses_share_a_column_and_sheets_stand_on_a_baseline():
    data = chr_rom()
    facing = ((0, 0, 4096, 4112, 0, (1, 2, 3)), (8, 16, 4096, 4112, 0, (1, 2, 3)))
    mirrored = ((8, 0, 4096, 4112, 0x40, (1, 2, 3)), (0, 16, 4096, 4112, 0x40, (1, 2, 3)))
    other = ((0, 0, 4096, 4112, 0x80, (1, 2, 3)),)
    first, second = sprites.facings([mirrored, facing, other], data)
    assert first == [1, 2] and second == [0, None]
    tall, short = sprites.draw(facing, data, RGB), sprites.draw(other, data, RGB)
    page = sprites.sheet([tall, short], [tall, None])
    assert page.size == (2 * 20 + 4, 2 * 36 + 4)
    box = page.crop((24, 4, 40, 36)).getbbox()
    assert box[3] == 32                     # the short pose stands on the row's baseline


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
    body = oam() + palette() + BANKS + b"\x40" + bytes([1]) * 8 + bytes([6]) * 8 + struct.pack("<BBI", 1, 2, 3) * 64
    log = struct.pack("<IB", 7, 0) + body + struct.pack("<IB", 8, 1) + body + bytes(sprites.SCREEN_RGB)
    records = list(sprites.parse(log))
    assert [r.frame for r in records] == [7, 8]
    assert records[0].clipped == bytes([1]) * 8 and records[0].states == bytes([6]) * 8
    assert records[0].screen is None and len(records[1].screen) == sprites.SCREEN_RGB
    assert records[0].owners[63] == (1, 2, 3) and records[0].banks == BANKS and records[0].raster == 0x40
    assert records[0].clipped == bytes([1]) * 8
    with pytest.raises(ValueError, match="Truncated"):
        list(sprites.parse(log[:-1]))


def test_segments_count_game_frames_between_changes():
    frames = [(10, {"a": ("x", 2), "b": ("p", 2)}), (11, {"a": ("x", 2), "b": ("p", 2)}),
              (12, {"a": ("y", 2)}), (13, {"a": ("y", 6)}), (15, {"a": ("y", 6)})]
    found = sprites.segments(frames)
    assert [(s["key"], s["shape"], s["state"], s["start"], s["frames"]) for s in found] == [
        ("a", "x", 2, 10, 2), ("b", "p", 2, 10, 2), ("a", "y", 2, 12, 1), ("a", "y", 6, 13, 1), ("a", "y", 6, 15, 1)]
    # records three frames apart: a segment's length is padded by the spacing
    spaced = sprites.segments([(3, {"a": ("x", 2)}), (6, {"a": ("x", 2)}), (9, {"a": ("y", 2)})], spacing=3)
    assert [(s["shape"], s["frames"]) for s in spaced] == [("x", 6), ("y", 3)]


def test_animation_frames_keep_timing_and_a_common_baseline():
    small, large = Image.new("RGBA", (8, 16), (255, 0, 0, 255)), Image.new("RGBA", (16, 16), (0, 255, 0, 255))
    frames, durations = sprites.animation_frames([small, large], [(0, 3), (1, 6)])
    assert [f.size for f in frames] == [(16, 16), (16, 16)]
    assert frames[0].getpixel((4, 15)) == (255, 0, 0, 255) and frames[0].getpixel((0, 15)) == (0, 0, 0, 0)
    assert durations == [round(3 * 1000 / sprites.FRAME_RATE), round(6 * 1000 / sprites.FRAME_RATE)]
    assert sum(sprites.gif_delays([50, 83, 33])) == 170     # 166 ms is 17 whole centiseconds


def test_animations_are_written_as_gif_and_apng(tmp_path):
    a, b = Image.new("RGBA", (8, 16), (255, 0, 0, 255)), Image.new("RGBA", (8, 16), (0, 0, 255, 255))
    frames, durations = sprites.animation_frames([a, b], [(0, 4), (1, 4)])
    sprites.save_animation(frames, durations, tmp_path / "a.gif", tmp_path / "a.png")
    with Image.open(tmp_path / "a.gif") as gif, Image.open(tmp_path / "a.png") as png:
        assert gif.n_frames == png.n_frames == 2 and png.is_animated


def test_sheet_layout_reports_where_each_picture_went():
    a, b = Image.new("RGBA", (8, 16), (1, 1, 1, 255)), Image.new("RGBA", (16, 16), (2, 2, 2, 255))
    picture, rects, mirrored = sprites.sheet_layout([a, b], [None, a.copy()], columns=2, gap=4)
    assert rects[1] == (4 + 16 + 4, 4, 16, 16) and rects[0] == (4 + 4, 4, 8, 16)
    assert mirrored == [None, (28, 24, 8, 16)] and picture.getpixel((rects[1][0], rects[1][1])) == (2, 2, 2, 255)


def test_a_pose_standing_on_low_ground_is_kept_but_its_last_lines_are_not_compared():
    routines = sprites.Routines({})
    low = record([(165, 1, 0, 96)], owners=[(0xFF, 0xFF, 0)])        # lines 166 to 181
    assert list(sprites.poses(low, chr_rom(), routines))            # inside the 192 line playfield
    assert sprites.COMPARE_PLAYFIELD < sprites.PLAYFIELD


def test_hanging_objects_are_anchored_by_their_top_edge():
    short, tall = Image.new("RGBA", (8, 8), (255, 0, 0, 255)), Image.new("RGBA", (8, 24), (0, 255, 0, 255))
    frames, _ = sprites.animation_frames([short, tall], [(0, 2), (1, 2)], top=True)
    assert frames[0].getpixel((4, 0)) == (255, 0, 0, 255) and frames[0].getpixel((4, 8)) == (0, 0, 0, 0)
    assert frames[1].getpixel((4, 0)) == (0, 255, 0, 255)                  # the top row is the same row in every frame
    feet, _ = sprites.animation_frames([short, tall], [(0, 2), (1, 2)])
    assert feet[0].getpixel((4, 23)) == (255, 0, 0, 255) and feet[0].getpixel((4, 0)) == (0, 0, 0, 0)
    sheet, rects, _ = sprites.sheet_layout([short, tall], top=True)
    assert rects[0][1] == rects[1][1]


def test_hangs_needs_most_sightings_to_be_flipped_throughout():
    flipped, upright = ((0, 0, 0, 1, 0x80, ()),), ((0, 0, 0, 1, 0x00, ()),)
    assert sprites.hangs([(30, flipped), (5, upright)])
    assert not sprites.hangs([(30, upright), (5, flipped)])          # a killed enemy is flipped for a moment only
    assert not sprites.hangs([(3, flipped + upright)])               # flipped in part only
    behind = ((0, 0, 0, 1, 0xA0, ()), (0, 8, 0, 1, 0x80, ()))         # a plant: its pipe-mouth sprite is behind and not flipped
    assert sprites.hangs([(10, behind + ((0, 16, 0, 1, 0x20, ()),))])
    assert not sprites.hangs([(10, ((0, 0, 0, 1, 0x20, ()),))])      # nothing in front: not decided by it
