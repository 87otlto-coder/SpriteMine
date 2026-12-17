"""Synthetic-data tests for level reconstruction. No game data or reference source."""
import importlib.util
import random
from pathlib import Path

import pytest
from PIL import Image

from spritemine import cpu6502, frame_match, inventory, level_build, refasm

BANK = cpu6502.BANK


def machine(code: list[int], banks: int = 4) -> cpu6502.Machine:
    """PRG with ``code`` at $E000, the start of the fixed last bank."""
    prg = bytearray(banks * BANK)
    prg[(banks - 1) * BANK:(banks - 1) * BANK + len(code)] = bytes(code)
    return cpu6502.Machine(bytes(prg))


def test_cpu_loops_calls_and_indirect_stores():
    # Sum 1..5 in a subroutine, then store it through a zero-page pointer at Y=2.
    code = [0xA9, 0x00, 0x85, 0x10,        # LDA #0 / STA $10   pointer low
            0xA9, 0x60, 0x85, 0x11,        # LDA #$60 / STA $11 pointer high
            0x20, 0x12, 0xE0,              # JSR sum
            0xA0, 0x02, 0x91, 0x10,        # LDY #2 / STA ($10),Y
            0x48, 0x68,                    # PHA / PLA
            0x60,                          # RTS
            0xA2, 0x05, 0xA9, 0x00, 0x18,  # sum: LDX #5 / LDA #0 / CLC
            0x86, 0x12, 0x65, 0x12,        # loop: STX $12 / ADC $12
            0xCA, 0xD0, 0xF9, 0x60]        # DEX / BNE loop / RTS
    m = machine(code)
    m.call(0xE000)
    assert m.read(0x6002) == 15 and m.a == 15 and m.x == 0


def test_cpu_switches_mmc3_banks():
    m = machine([0x60])
    prg = bytearray(m.prg)
    prg[0], prg[BANK] = 0x11, 0x22
    m = cpu6502.Machine(bytes(prg))
    m.set_banks(0, 1)
    assert (m.read(0xA000), m.read(0xC000)) == (0x11, 0x22)
    m.write(0x8000, 0x47)                   # select register 7, keep $C000 mode
    m.write(0x8001, 1)
    assert m.read(0xA000) == 0x22


def test_brk_resumes_two_bytes_later_but_cannot_run_away():
    m = machine([0xA9, 0x07, 0x00, 0xFF, 0x85, 0x20, 0x60])   # LDA / BRK / padding / STA / RTS
    m.call(0xE000)
    assert m.read(0x20) == 7 and m.breaks == 1
    with pytest.raises(cpu6502.CpuError, match="Repeated BRK"):
        machine([0x00]).call(0xE000)


def test_cpu_rejects_unofficial_opcodes_and_endless_loops():
    with pytest.raises(cpu6502.CpuError, match="Unofficial"):
        machine([0x02]).call(0xE000)
    with pytest.raises(cpu6502.CpuError, match="limit"):
        machine([0x4C, 0x00, 0xE0]).call(0xE000, limit=100)


def fake_game():
    """A stand-in loader: copies one layout byte and the random seed into tile memory."""
    names = {"Level_Tileset": 0x50, "World_Num": 0x51, "Level_LayPtr_AddrL": 0x52,
             "Level_LayPtr_AddrH": 0x53, "RandomN": 0x54, "PAGE_A000": 0x60, "PAGE_C000": 0x61,
             "Level_Width": 0x62, "Level_7Vertical": 0x63, "PalSel_Tile_Colors": 0x64,
             "PalSel_Obj_Colors": 0x65, "Level_BG_Page1_2": 0x66, "Tile_Mem": 0x6000,
             "LevelLoad_ByTileset": 0xE000}
    code = [0xA0, 0x00, 0xB1, 0x52, 0x8D, 0x01, 0x60,    # LDY #0 / LDA (LayPtr),Y / STA cell 1
            0xA5, 0x54, 0x8D, 0x00, 0x60,                # LDA RandomN / STA cell 0
            0x8D, 0x02, 0x60, 0x60]                      # STA cell 2 / RTS
    prg = bytearray(4 * BANK)
    prg[3 * BANK:3 * BANK + len(code)] = bytes(code)
    prg[5] = 0x2A                                        # the layout byte, in bank 0
    tables = 3 * BANK + 0x100
    prg[tables + 1], prg[tables + 0x21] = 0, 1           # tileset 1 uses banks 0 and 1
    assembly = refasm.Assembly(constants=names, label_offsets={
        "PAGE_A000_ByTileset": tables, "PAGE_C000_ByTileset": tables + 0x20})
    return bytes(prg), assembly


def test_loader_output_is_read_back_and_random_cells_are_marked():
    prg, assembly = fake_game()
    level = level_build.build_level(prg, assembly, 5, 1, 0)
    row = level["grid"][0]
    assert len(level["grid"]) == level_build.ROWS and len(row) == 16
    assert row[1] == 0x2A
    assert level["random_cells"] == [(0, 0), (2, 0)]
    assert row[0] == level_build.SEEDS[1][0]     # the pile cell comes from a seeded run
    assert row[2] == level_build.SEEDS[0][0]     # every other cell is the zero-seed map
    assert level["interrupts"] == 0


def test_layout_outside_the_tileset_bank_is_refused():
    prg, assembly = fake_game()
    with pytest.raises(cpu6502.CpuError, match="not in the bank"):
        level_build.build_level(prg, assembly, 2 * BANK + 5, 1, 0)   # neither the A000 nor the C000 bank


def scene(width: int = 420, height: int = 216) -> Image.Image:
    rng = random.Random(7)
    return Image.frombytes("RGB", (width, height), rng.randbytes(width * height * 3))


def frame_at(image: Image.Image, x: int, y: int) -> bytes:
    return image.crop((x, y, x + 256, y + 192)).tobytes() + bytes(256 * 48 * 3)


def test_frames_are_located_and_sprites_are_left_out(tmp_path: Path):
    image = scene()
    data = bytearray(frame_at(image, 100, 20))
    for py in range(51, 67):                        # paint one 8x16 sprite
        data[(py * 256 + 40) * 3:(py * 256 + 48) * 3] = b"\x01\x02\x03" * 8
    oam = bytearray(b"\xf4" * 256)
    oam[0], oam[3] = 50, 40
    (tmp_path / "a_screen_rgb.bin").write_bytes(data)
    (tmp_path / "a_oam.bin").write_bytes(oam)
    (tmp_path / "b_screen_rgb.bin").write_bytes(data)          # duplicate, counted once
    (tmp_path / "c_screen_rgb.bin").write_bytes(bytes(256 * 240 * 3))
    result = frame_match.compare_folders([image], [tmp_path])
    assert (result["frames_unique"], result["frames_matched"], result["frames_not_this_level"]) == (2, 1, 1)
    assert (result["frames"][0]["camera_x"], result["frames"][0]["camera_y"]) == (100, 20)
    assert result["pixels_compared"] - result["pixels_equal"] == 128
    assert result["pixels_equal_outside_sprites"] == result["pixels_compared_outside_sprites"]
    assert result["level_columns_covered_px"] == 248


def test_scroll_fringe_is_counted_apart():
    image = scene()
    data = bytearray(frame_at(image, 0, 0))
    data[(10 * 256 + 250) * 3] ^= 0xFF
    measured = frame_match.measure(image, {"data": bytes(data), "oam": None}, 0, 0)
    assert measured["pixels"] - measured["equal"] == 1
    assert measured["core_pixels"] == measured["core_equal"]


def test_panorama_tool_compares_only_the_static_layer():
    path = Path(__file__).parents[1] / "tools" / "m4_levels" / "compare_panorama.py"
    spec = importlib.util.spec_from_file_location("compare_panorama", path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    recipe = {"layers": [{"tiles": [["tile_01", "tile_02"]]}, {"tracks": ["authored"]}]}
    assert tool.compare(recipe, {"tiles": [[1, 2]]})["differing"] == 0
    assert tool.compare(recipe, {"tiles": [[1, 3]]})["examples"][0]["level"] == "tile_03"
    with pytest.raises(ValueError):
        tool.compare(recipe, {"tiles": [[1]]})


def test_inventory_counts_only_maps_built_from_the_same_rom():
    records = [{"class": "level_layout", "prg_offset": 10, "status": "raw"},
               {"class": "level_layout", "prg_offset": 20, "status": "raw"}]
    report = {"rom_sha256": "abc", "built_prg_offsets": [20]}
    assert inventory.mark_composed_levels(records, report, "abc") == 1
    assert [r["status"] for r in records] == ["raw", "rendered"]
    with pytest.raises(ValueError, match="different ROM"):
        inventory.mark_composed_levels(records, report, "xyz")
    with pytest.raises(ValueError, match="not level blocks"):
        inventory.mark_composed_levels(records, {"rom_sha256": "abc", "built_prg_offsets": [30]}, "abc")


def test_frame_with_an_approximate_position_is_matched_to_the_right_variant():
    first = scene()
    second = first.copy()
    second.putpixel((130, 40), (1, 2, 3))           # one animated pixel
    data = frame_at(second, 100, 20)
    result, x, y, variant = frame_match.match_near([first, second], {"data": data, "oam": None}, 103, 18)
    assert (x, y, variant) == (100, 20, 1)
    assert result["inner_equal"] == result["inner_pixels"]


def test_changed_cells_and_both_scroll_edges_can_be_left_out():
    image = scene()
    data = bytearray(frame_at(image, 0, 0))
    data[(10 * 256 + 12) * 3] ^= 0xFF               # left fringe
    data[(40 * 256 + 40) * 3] ^= 0xFF               # in cell (2, 2)
    frame = {"data": bytes(data), "oam": None}
    measured = frame_match.measure(image, frame, 0, 0)
    assert measured["core_pixels"] - measured["core_equal"] == 2
    assert measured["inner_pixels"] - measured["inner_equal"] == 1
    skipped = frame_match.measure(image, frame, 0, 0, {(2, 2)})
    assert skipped["inner_pixels"] == skipped["inner_equal"]
    assert measured["pixels"] - skipped["pixels"] == 256


def load_tool(name: str):
    path = Path(__file__).parents[1] / "tools" / "m4_levels" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def test_native_check_reads_tile_memory_and_compares_cells():
    tool = load_tool("native_check")
    memory = bytearray(tool.TILE_MEM)
    memory[1 * level_build.SCREEN_BYTES + 2 * 16 + 3] = 9        # screen 1, row 2, column 3
    grid = tool.grid_from_tile_mem(bytes(memory), False, 27, 32, [])
    assert grid[2][19] == 9 and sum(map(sum, grid)) == 9
    vertical = tool.grid_from_tile_mem(bytes(memory), True, 15, 16, [0x6000 + level_build.SCREEN_BYTES])
    assert vertical[2][3] == 9
    result = tool.compare_grids([[1, 2, 3]], [[1, 5, 6]], [(2, 0)])
    assert (result["cells"], result["differing"]) == (2, 1)


def test_native_check_sweeps_the_whole_map_and_finds_an_empty_object_list():
    tool = load_tool("native_check")
    path = tool.sweep(2816, 432, False)
    assert path[-1] == (2792, 368) and {y for _, y in path} == {48, 208, 368}
    assert tool.sweep(256, 960, True) == [(128, 48), (128, 912)]
    prg = bytearray(8 * BANK)
    prg[6 * BANK + 5:6 * BANK + 7] = b"\x01\xff"
    assert tool.empty_object_list(bytes(prg)) == 0xC005
    with pytest.raises(ValueError):
        tool.empty_object_list(bytes(8 * BANK))


def test_split_screen_bottom_is_compared_with_the_lowest_camera_position():
    image = scene(420, 432)
    first, resume, camera = 161, 163, 239
    data = bytearray(frame_at(image, 100, 3))
    bottom = frame_at(image, 100, camera)
    data[resume * 256 * 3:192 * 256 * 3] = bottom[resume * 256 * 3:192 * 256 * 3]
    data[first * 256 * 3:resume * 256 * 3] = bytes((resume - first) * 256 * 3)     # switching lines
    frame = {"data": bytes(data), "oam": None}
    result, x, y, _ = frame_match.match_near([image], frame, 101, 4, pinned=(first, resume, camera))
    assert (x, y) == (100, 3) and result["inner_equal"] == result["inner_pixels"] > 0
    plain = frame_match.measure(image, frame, 100, 3)
    assert plain["inner_equal"] < plain["inner_pixels"]


def test_camera_slightly_past_the_map_is_matched_without_counting_outside_pixels():
    image = scene(420, 216)
    data = bytearray(frame_at(image, 165, 0))              # one pixel past the last full screen
    result, x, y, _ = frame_match.match_near([image], {"data": bytes(data), "oam": None}, 166, 0)
    assert (x, y) == (165, 0) and result["inner_equal"] == result["inner_pixels"] > 0
    above = frame_at(image, 40, 0)
    shifted = bytes(256 * 3) + above[:239 * 256 * 3]       # camera one line above the map
    result, x, y, _ = frame_match.match_near([image], {"data": shifted, "oam": None}, 40, 0)
    assert (x, y) == (40, -1) and result["inner_equal"] == result["inner_pixels"] > 0
