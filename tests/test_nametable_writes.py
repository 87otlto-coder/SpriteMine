import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from spritemine import nametable_writes as nw  # noqa: E402


def test_decode_plain_repeat_and_vertical_runs():
    buf = bytes([0x28, 0x86, 3, 1, 2, 3,          # three tiles from $2886
                 0x28, 0xA0, 0x44, 9,             # repeat tile 9, four times
                 0x29, 0x00, 0x82, 5, 6,          # vertical run of two
                 0])
    runs = nw.decode(buf)
    assert runs[0] == (0x2886, [(0x2886, 1), (0x2887, 2), (0x2888, 3)])
    assert [t for _, t in runs[1][1]] == [9, 9, 9, 9]
    assert runs[2][1] == [(0x2900, 5), (0x2920, 6)]


def test_decode_stops_at_truncated_entry():
    assert nw.decode(bytes([0x28, 0x86, 5, 1, 2])) == []


def test_apply_keeps_only_the_screen_and_maps_columns_and_rows():
    tiles = {}
    nw.apply(tiles, bytes([0x28, 0x86, 2, 7, 8, 0x2F, 0xFF, 1, 1, 0]))     # the second write is past the last row
    assert tiles == {(6, 4): 7, (7, 4): 8}


def test_draw_tiles_uses_the_two_planes_and_leaves_the_rest_transparent():
    chr_rom = bytes([0b10000000] + [0] * 7 + [0b10000000] + [0] * 7)      # tile 0x80: top-left pixel has value 3
    image = nw.draw_tiles({(1, 2): 0x80, (3, 3): 0x10}, chr_rom, 0, 0x80, [(0, 0, 0), (1, 1, 1), (2, 2, 2), (9, 8, 7)], (32, 32))
    assert image.getpixel((8, 16)) == (9, 8, 7, 255)
    assert image.getpixel((9, 16)) == (0, 0, 0, 255)
    assert image.getpixel((24, 24)) == (0, 0, 0, 0)       # tile below first_tile is not drawn
