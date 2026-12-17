"""Synthetic tests for level link decoding. No game data or reference source."""
import os
from pathlib import Path

import pytest

from spritemine import level_links as ll

TILES = {"TILE1_PIPETB1_L": 0xAD, "TILE1_PIPETB1_R": 0xAE, "TILE1_PIPETB2_L": 0xAF, "TILE1_PIPETB2_R": 0xB0,
         "TILE1_PIPETB4_L": 0xB3, "TILE1_PIPETB4_R": 0xB4, "TILE3_PIPETB5_L": 0xBD, "TILE3_PIPETB5_R": 0xBE,
         "TILE1_PIPEH1_B": 0xB5, "TILE8_SCENPIPE_ENDH1B": 0x9E, "TILE8_PIPEH3_B": 0xBF,
         "TILE8_SCENPIPE_ENDVL": 0x91, "TILE8_SCENPIPE_ENDVR": 0x92, "TILEA_DOOR1": 0x42, "TILEA_DOOR2": 0x43}


def test_header_fields_follow_the_level_constants():
    data = bytes([0x93, 0xBC, 0x06, 0xC0,          # alt layout $BC93, alt objects $C006
                  0x0A | 0x10 | 0xE0,               # 11 screens, 2P flag, y start 7
                  0x05 | 0x08 | 0x20 | 0x80,        # bg 5, obj palette 9, x start 1, unused flag
                  0x01 | 0x40 | 0x80,               # alt tileset 1, vscroll locked, pipes do not exit
                  0x01 | 0x40,                      # bg bank 1, initial action 2
                  0x01 | 0xC0])                     # underground music, unlimited clock
    h = ll.decode_header(data)
    assert (h["alt_layout"], h["alt_objects"], h["alt_tileset"]) == (0xBC93, 0xC006, 1)
    assert (h["screens"], h["y_start"], h["two_player_vs_flag"]) == (11, 7, True)
    assert (h["bg_palette"], h["object_palette"], h["x_start"], h["unused_flag"]) == (5, 9, 1, True)
    assert (h["vertical"], h["vscroll_mode"], h["pipe_not_exit"]) == (False, 2, True)
    assert (h["bg_bank_index"], h["initial_action"], h["music"], h["clock"]) == (1, 2, 1, 3)
    with pytest.raises(ValueError):
        ll.decode_header(b"\0" * 8)


def test_header_names_come_from_supplied_constants():
    constants = {"LEVEL1_YSTART_070": 0x80, "LEVEL5_BGM_UNDERGROUND": 1, "LEVEL5_TIME_300": 0}
    h = ll.decode_header(bytes([0, 0, 0, 0, 0x80, 0, 0, 0, 1]), constants)
    assert h["names"]["y_start"] == "070" and h["names"]["music"] == "UNDERGROUND"
    assert h["names"]["clock"] == "300"


def test_vertical_pipe_kinds_and_tileset_masks():
    kind = lambda t, v=False, m=0, q=False: ll.pipe_kind_vertical(t, v, m, TILES, q)
    assert kind(0xAD) == kind(0xAE) == "alt"
    assert kind(0xAF) == kind(0xB0) == "big_question"
    assert kind(0xAD, q=True) == kind(0xAE, q=True) == "big_question"
    assert kind(0xBD) is None and kind(0xBD, m=0x80) == kind(0xBE, m=0x80) == "generic_end"
    assert kind(0xB3) == kind(0xB4) == "transit"
    assert kind(0x91) is None and kind(0x91, v=True) == kind(0x92, v=True) == "transit"
    assert kind(0xB3, v=True) is None
    assert kind(0xB1) is None and kind(0x00) is None            # not-enterable pipe, background


def test_horizontal_pipe_kinds():
    kind = lambda t, v=False, m=0, q=False: ll.pipe_kind_horizontal(t, v, m, TILES, q)
    assert kind(0xB5) == "alt" and kind(0xB5, q=True) == "big_question"
    assert kind(0x9E) is None and kind(0x9E, v=True) == "transit"
    assert kind(0xBF) is None and kind(0xBF, m=0x40) == "generic_end"


def test_doors_follow_the_tileset_rule():
    assert ll.door_kind(0x43, 1, TILES) == "alt"
    assert ll.door_kind(0x42, 1, TILES) is None
    assert ll.door_kind(0x42, 2, TILES) == "alt"


def test_scan_and_group_pipe_mouths():
    grid = [[0] * 8 for _ in range(4)]
    grid[2][1], grid[2][2] = 0xAD, 0xAE
    grid[3][6] = 0xB5
    mouths = ll.group_mouths(ll.scan_entries(grid, False, 1, 0, TILES))
    assert [(m["x"], m["y"], m["width"], m["kind"], m["entry"]) for m in mouths] == [
        (1, 2, 2, "alt", "vertical"), (6, 3, 1, "alt", "horizontal")]
    assert mouths[0]["tiles"] == [0xAD, 0xAE]


def test_departure_screen_horizontal_and_vertical():
    assert ll.departure_screen(0, 5, False) == 0
    assert ll.departure_screen(131, 5, False) == 8
    assert ll.departure_screen(3, 14, True) == 0        # y = 224, still the first screen
    assert ll.departure_screen(3, 15, True) == 1        # y = 240 reaches $F0
    assert ll.departure_screen(3, 31, True) == 2        # y = 496: yhi 1, 240 + 16 >= $F0


def test_pointers_use_a000_or_c000_page():
    prg = bytearray(0x4000 * 8)
    prg[0x10 + 1] = 3        # PAGE_A000_ByTileset[1] = 3
    prg[0x30 + 1] = 5        # PAGE_C000_ByTileset[1] = 5
    p = ll.Pointers(bytes(prg), 0x10, {3 * 8192 + 0x123: {}, 5 * 8192 + 0x10: {}}, {6 * 8192 + 8: {}}, 0x30)
    assert p.layout(1, 0xA123) == 3 * 8192 + 0x123
    assert p.layout(1, 0xC010) == 5 * 8192 + 0x10
    assert p.layout(1, 0xA124) is None and p.layout(1, 0x8000) is None and p.layout(19, 0xA123) is None
    assert p.object_list(0xC008) == 6 * 8192 + 8 and p.object_list(0xC009) is None


def test_reference_index_keeps_tokens_not_text():
    index = ll.reference_index({"a.asm": "Table:\n\t.word Block ; note\nBlock:\t.byte 1\n"})
    assert ("a.asm", 2, "Table", False) in index["Block"]
    assert ("a.asm", 3, "Block", True) in index["Block"]


@pytest.mark.skipif(not (os.getenv("SPRITEMINE_TEST_ROM") and os.getenv("SPRITEMINE_TEST_REFERENCE")),
                    reason="Local SMB3 ROM and pinned reference folder not configured")
def test_rom_world_1_1_pipe_goes_to_the_bonus_room(tmp_path):
    from spritemine import inventory, refasm
    from spritemine.rom import load_rom
    rom = load_rom(os.environ["SPRITEMINE_TEST_ROM"])
    files = inventory.read_reference_dir(Path(os.environ["SPRITEMINE_TEST_REFERENCE"]))
    assembly = refasm.assemble(files)
    an = ll.Analysis(rom, assembly, inventory.partition(assembly, rom.prg), tmp_path, files)
    offset = assembly.label_offsets["W101L"]
    node = ll.analyse_node(an, offset, 1, [1])
    assert node["header"]["pipe_not_exit"] and set(node["junction_starts"]) == {"8"}
    mouth = [m for m in node["entrances"] if m["kind"] == "alt"][0]
    assert mouth["screen"] == 8
    alt = ll.resolve_alt(an, node)
    assert alt["label"] == "W101_BonusL"
    arrival = ll.arrival_for(an, node, 3, mouth, 0)
    assert (arrival["x_hi"], arrival["x"], arrival["y"], arrival["tileset"]) == (0, 0x88, 0xF0, 1)


def test_links_page_handles_entries_with_no_departing_level():
    table = {"type": "table_entry", "table": "Airship_Layouts", "index": 0, "to": None, "evidence": "decoded"}
    code = {"type": "code_entry", "table": None, "to": None, "evidence": "decoded"}
    page = ll.links_page([], [table, code], [], {})
    assert "Airship_Layouts[0]" in page and "<td>code</td>" in page
