"""Synthetic-data tests for the ROM inventory. No game data or reference source."""
import pytest

from spritemine import inventory, inventory_decode as dec, refasm

MAIN = """
ADD\t.macro
\tCLC
\tADC \\1
\t.endm
MODE = $03
MADR .func ((\\1 & $3FFF) >> 6)
\t.data
Temp:\t.ds 2
Table_Ptr:\t.ds 2
\t.bank 0
\t.org $C000
\t.include "PRG/a.asm"
"""
PART = """
Start:
\tLDA <Temp\t; zero page
\tSTA Table_Ptr+1
\tADD Palette_X,X
\tLDA [Table_Ptr],Y
.loop:\tBNE .loop
\tJMP Start
Palette_X:\t.byte MODE | $10, MADR(Start), "AB"
Pointers:\t.word Palette_X, Start
"""
FILES = {"smb3.asm": MAIN, "PRG/a.asm": PART}
EXPECTED = bytes([0xA5, 0x00, 0x8D, 0x03, 0x00, 0x18, 0x7D, 0x10, 0xC0, 0xB1, 0x02, 0xD0, 0xFE,
                  0x4C, 0x00, 0xC0, 0x13, 0x00, 0x41, 0x42, 0x10, 0xC0, 0x00, 0xC0])


def prg_with(data: bytes) -> bytes:
    return data + b"\xff" * (refasm.BANK_BYTES - len(data))


def test_reference_is_located_and_byte_verified():
    assembly = refasm.assemble(FILES)
    check = refasm.compare(assembly, prg_with(EXPECTED))
    assert check["mismatched_bytes"] == check["unevaluated_bytes"] == 0
    assert check["matched_bytes"] == len(EXPECTED)
    assert assembly.label_offsets["Palette_X"] == 16
    assert assembly.constants["MODE"] == 3


def test_mismatch_and_overlap_are_reported():
    changed = bytearray(prg_with(EXPECTED))
    changed[16] ^= 1
    check = refasm.compare(refasm.assemble(FILES), bytes(changed))
    assert check["mismatched_bytes"] == 1 and check["first_mismatches"][0]["prg_offset"] == 16
    twice = refasm.assemble({"smb3.asm": "\t.bank 0\n\t.org $C000\n\t.byte 1\n\t.org $C000\n\t.byte 2\n"})
    with pytest.raises(refasm.RefAsmError, match="overlaps"):
        refasm.compare(twice, prg_with(b"\x01"))


def test_reference_text_is_never_executed():
    files = {"smb3.asm": '\t.bank 0\n\t.org $C000\n\t.byte __import__("os").system("x")\n'}
    assembly = refasm.assemble(files)
    assert assembly.unresolved and assembly.emits[0].data == [None]


def test_partition_covers_every_byte_once():
    prg = prg_with(EXPECTED)
    records = inventory.partition(refasm.assemble(FILES), prg)
    assert sum(r["size"] for r in records) == len(prg)
    ends = [r["prg_offset"] + r["size"] for r in records]
    assert [r["prg_offset"] for r in records] == [0, *ends[:-1]]
    assert [r["class"] for r in records] == ["program_code", "palette_data", "unclassified_data", "unused_fill"]


def test_classification_confidence():
    assert inventory.classify("PRG/levels/Plains/x.asm", "Anything") == ("level_layout", "reference-file")
    assert inventory.classify("PRG/prg027.asm", "PalSet_Plains")[0] == "palette_set"
    assert inventory.classify("PRG/prg000.asm", "PRG000_1234") == ("unclassified_data", "unclassified")
    assert set(rule[2] for rule in inventory.RULES) <= set(inventory.GROUPS)


def test_format_decoders():
    parsed = dec.object_list(bytes([1, 5, 2, 3, 0xFF]))
    assert parsed["objects"] == [{"id": 5, "x": 2, "y": 3}]
    with pytest.raises(ValueError):
        dec.object_list(bytes([1, 5, 2, 0xFF]))
    header = dec.level_header(bytes([0x34, 0x12, 0, 0, 0xEA, 0x08, 0x1E, 0x21, 0x41]))
    assert (header["alt_layout"], header["size"], header["y_start"]) == (0x1234, 10, 7)
    assert (header["object_palette"], header["alt_tileset"], header["vertical"]) == (9, 14, True)
    streams = dec.video_stream(bytes([0x20, 0, 0x02, 7, 8, 0, 0x20, 2, 0x43, 9, 0]))
    assert [(r["vram"], r["repeat"], r["tiles"]) for r in streams] == [(0x2000, False, [7, 8]),
                                                                     (0x2002, True, [9])]
    with pytest.raises(ValueError):
        dec.video_stream(bytes([0x20, 0, 0x05, 1, 0]))
    assert list(dec.dmc_pcm(b"\x01"))[:2] == [1024, 0]


def test_tile_sheet_uses_planes_and_palette():
    chr_rom = bytes(1024) + (b"\xff" * 8 + bytes(8)) * 64
    planes = bytearray(1024)
    planes[2 * 256] = 0x40  # upper-right quadrant of metatile 0 comes from the second page
    profile = [(i, i, i) for i in range(64)]
    image = dec.tile_sheet(chr_rom, (0, 1, 0, 0), bytes(planes), [0], 1, bytes(range(16)), profile)
    assert image.size == (16, 16)
    assert image.getpixel((0, 0)) == (0, 0, 0) and image.getpixel((8, 0)) == (1, 1, 1)


def test_reference_digest_ignores_line_endings_and_dir_needs_main(tmp_path):
    assert inventory.reference_digest({"a": "x\r\ny"}) == inventory.reference_digest({"a": "x\ny"})
    with pytest.raises(ValueError):
        inventory.read_reference_dir(tmp_path)


def test_refuses_existing_output_and_wrong_rom(tmp_path):
    with pytest.raises(FileExistsError):
        inventory.build(tmp_path / "r.nes", tmp_path, tmp_path / "report", FILES)
    rom = tmp_path / "r.nes"
    rom.write_bytes(b"NES\x1a\x01\x01" + bytes(10) + bytes(16384 + 8192))
    with pytest.raises(ValueError, match="Unverified ROM"):
        inventory.build(rom, tmp_path / "out", tmp_path / "report", FILES)
    assert not (tmp_path / "out").exists()
