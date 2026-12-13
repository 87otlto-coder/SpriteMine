"""Format decoders and private exports used by ``spritemine.inventory``.

All game bytes are read from the verified ROM. The assembly result is used only
to find where a labelled block starts and what object ids are called.
"""
from __future__ import annotations

import json
import wave
import zipfile
from array import array
from pathlib import Path

from PIL import Image

from .chr import GRAYSCALE, decode_tile
from .rom import Rom

BANK = 8192
MAP_PAGES = (0x14, 0x15, 0x16, 0x17)
NTSC_CPU = 1789773
DMC_PERIODS = (428, 380, 340, 320, 286, 254, 226, 214, 190, 160, 142, 128, 106, 84, 72, 54)


class Context:
    def __init__(self, rom: Rom, assembly, records: list[dict], chr_pages: list[dict], output: Path, profile):
        self.prg, self.chr = rom.prg, rom.chr
        self.assembly, self.records, self.chr_pages = assembly, records, chr_pages
        self.output, self.profile = output, profile
        self.counts: dict[str, int] = {}
        self.checks: dict[str, str] = {}
        self.gaps: list[str] = []
        self.starts = {r["prg_offset"]: r for r in records}

    def at(self, label: str) -> int:
        try:
            return self.assembly.label_offsets[label]
        except KeyError:
            raise ValueError(f"Reference has no label {label}") from None

    def find(self, label: str):
        return self.assembly.label_offsets.get(label)

    def word(self, offset: int) -> int:
        return self.prg[offset] | self.prg[offset + 1] << 8

    def of_class(self, cls: str) -> list[dict]:
        return [r for r in self.records if r["class"] == cls]

    def mark(self, offset: int, status: str = "decoded"):
        """Mark the record containing ``offset``."""
        for r in self.records:
            if r["prg_offset"] <= offset < r["prg_offset"] + r["size"]:
                r["status"] = status
                return r
        return None

    def write_json(self, relative: str, value) -> str:
        path = self.output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        return relative

    def save(self, relative: str, image: Image.Image) -> str:
        path = self.output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path)
        return relative


# -- primitives ---------------------------------------------------------------
def load_profile(path: Path | None):
    if path is None:
        return None
    data = Path(path).read_bytes()
    if len(data) != 192:
        raise ValueError("RGB profile must be exactly 64 RGB24 colors (192 bytes)")
    return [tuple(data[i:i + 3]) for i in range(0, 192, 3)]


def video_stream(data: bytes) -> list[dict]:
    """Parse PPU update records: address high, low, command, data...; 0x00 ends a stream.

    A block may hold several streams back to back; it must end on a terminator.
    """
    records, i = [], 0
    while i < len(data):
        if data[i] == 0:
            if i == len(data) - 1:
                return records
            i += 1
            continue
        if i + 3 > len(data):
            raise ValueError("Truncated record header")
        command = data[i + 2]
        repeat, count = bool(command & 0x40), command & 0x3F
        length = 1 if repeat else count
        if not count or i + 3 + length > len(data):
            raise ValueError("Truncated or empty record")
        records.append({"vram": data[i] << 8 | data[i + 1], "vertical": bool(command & 0x80),
                        "repeat": repeat, "count": count, "tiles": list(data[i + 3:i + 3 + length])})
        i += 3 + length
    raise ValueError("Missing terminator")


def object_list(data: bytes) -> dict:
    """One leading byte, then (id, x, y) triples, then 0xFF."""
    if len(data) < 2 or data[-1] != 0xFF or (len(data) - 2) % 3:
        raise ValueError("Not a lead byte, 3-byte entries and 0xFF terminator")
    return {"lead_byte": data[0],
            "objects": [{"id": data[i], "x": data[i + 1], "y": data[i + 2]} for i in range(1, len(data) - 1, 3)]}


def level_header(data: bytes) -> dict:
    if len(data) < 9:
        raise ValueError("Level header needs 9 bytes")
    size, pal, tileset, bg, music = data[4:9]
    return {"alt_layout": data[0] | data[1] << 8, "alt_objects": data[2] | data[3] << 8,
            "size": size & 0x0F, "y_start": size >> 5, "bg_palette": pal & 7,
            "object_palette": 8 + (pal >> 3 & 3), "x_start": pal >> 5 & 3,
            "alt_tileset": tileset & 0x0F, "vertical": bool(tileset & 0x10),
            "bg_bank_index": bg & 0x1F, "initial_action": bg >> 5,
            "music": music & 0x0F, "clock": music >> 6}


def dmc_pcm(data: bytes) -> array:
    level, out = 64, array("h")
    for byte in data:
        for bit in range(8):
            if byte >> bit & 1:
                if level <= 125:
                    level += 2
            elif level >= 2:
                level -= 2
            out.append((level - 64) * 512)
    return out


def tile_sheet(chr_rom: bytes, pages: tuple, metatiles: bytes, ids, columns: int,
               palettes, profile) -> Image.Image:
    """Draw 16x16 metatiles. ``metatiles`` is four 256-byte planes UL, LL, UR, LR."""
    ids = list(ids)
    rows = (len(ids) + columns - 1) // columns
    image = Image.new("RGB", (columns * 16, rows * 16))
    pixels = image.load()
    cache: dict[int, bytes] = {}
    for n, ident in enumerate(ids):
        for plane, (dx, dy) in enumerate(((0, 0), (0, 8), (8, 0), (8, 8))):
            tile = metatiles[plane * 256 + ident]
            offset = pages[tile >> 6] * 1024 + (tile & 63) * 16
            if offset not in cache:
                cache[offset] = decode_tile(chr_rom[offset:offset + 16])
            for i, value in enumerate(cache[offset]):
                if palettes is None or profile is None:
                    color = (GRAYSCALE[value],) * 3
                else:
                    color = profile[palettes[(ident >> 6) * 4 + value if value else 0] & 0x3F]
                pixels[(n % columns) * 16 + dx + i % 8, (n // columns) * 16 + dy + i // 8] = color
    return image


# -- stages ---------------------------------------------------------------
def export_raw(c: Context):
    for r in c.records:
        if r["class"] in ("program_code", "unused_fill"):
            continue
        relative = f"raw/{r['group']}/{r['class']}/{r['prg_offset']:05x}.bin"
        path = c.output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(c.prg[r["prg_offset"]:r["prg_offset"] + r["size"]])
        r["exports"].append(relative)


def export_chr_pages(c: Context):
    for page in c.chr_pages:
        image = Image.new("L", (128, 32))
        base = page["chr_offset"]
        for t in range(64):
            pixels = decode_tile(c.chr[base + t * 16:base + t * 16 + 16])
            image.paste(Image.frombytes("L", (8, 8), bytes(GRAYSCALE[p] for p in pixels)),
                        ((t % 16) * 8, (t // 16) * 8))
        page["exports"].append(c.save(f"chr/page_{page['chr_page']:02x}.png", image))
        page["status"] = "rendered"
        page["palette"] = "synthetic grayscale"


def bg_pages(c: Context, index: int) -> tuple:
    first, second = c.prg[c.at("Level_BG_Pages1") + index], c.prg[c.at("Level_BG_Pages2") + index]
    return (first & 0x7E, (first & 0x7E) + 1, second & 0x7E, (second & 0x7E) + 1)


def chr_usage(c: Context):
    def use(page: int, who: str):
        if 0 <= page < len(c.chr_pages) and who not in c.chr_pages[page]["used_by"]:
            c.chr_pages[page]["used_by"].append(who)

    count = c.at("Level_BG_Pages2") - c.at("Level_BG_Pages1")
    for index in range(1, count):
        for page in bg_pages(c, index):
            use(page, f"background bank index {index}")
    for page in list(MAP_PAGES) + [p for i in range(4) for p in
                                   (c.prg[c.at("Map_AnimCHRROM") + i], c.prg[c.at("Map_AnimCHRROM") + i] + 1)]:
        use(page, "world map background")
    # Other one-byte page tables: (label, entries, pages covered by one value)
    for label, entries, span in (("PT2_Anim", 4, 2), ("PlantInfest_PatTablePerACnt", 27, 2)):
        start = c.find(label)
        if start is None:
            continue
        for i in range(entries):
            value = c.prg[start + i]
            for k in range(span):
                use((value & 0x7E) + k, f"table {label}")
    for r in c.records:
        if re_match_mtchr(r["name"]) and r["size"] == 1:
            value = c.prg[r["prg_offset"]]
            two = r["name"].endswith(("_0000", "_0800"))
            for k in range(2 if two else 1):
                use(value + k, f"table {r['name']}")
            r["status"] = "decoded"


def re_match_mtchr(label: str) -> bool:
    return label.startswith(("StatusBarMTCHR_", "SpriteMTCHR_", "StatusBarCHR_", "SpriteHideCHR_"))


def palettes(c: Context) -> dict[int, bytes]:
    """PalSet by tileset: 12 rows of 16 entries (8 background rows, 4 sprite rows)."""
    table = c.at("Palette_By_Tileset")
    sets, by_offset = {}, {}
    for tileset in range(19):
        offset = 27 * BANK + c.word(table + 2 * tileset) - 0xA000
        record = c.starts.get(offset)
        if record is None or record["class"] != "palette_set" or record["size"] < 192:
            raise ValueError(f"Palette pointer of tileset {tileset} does not start a palette set")
        data = c.prg[offset:offset + 192]
        sets[tileset] = data
        by_offset.setdefault(offset, []).append(tileset)
    c.mark(table)
    for offset, tilesets in by_offset.items():
        record = c.starts[offset]
        data = c.prg[offset:offset + 192]
        record["status"] = "decoded"
        record["tilesets"] = tilesets
        rows = [[data[row * 16 + i] for i in range(16)] for row in range(12)]
        record["exports"].append(c.write_json(f"palettes/{record['name']}.json",
                                              {"rows": rows, "tilesets": tilesets}))
        if c.profile:
            image = Image.new("RGB", (16 * 16, 12 * 16))
            for y, row in enumerate(rows):
                for x, value in enumerate(row):
                    image.paste(c.profile[value & 0x3F], (x * 16, y * 16, x * 16 + 16, y * 16 + 16))
            record["exports"].append(c.save(f"palettes/{record['name']}.png", image))
            record["status"] = "rendered"
    c.counts["palette_sets_decoded"] = len(by_offset)
    # Sprite subpalette entry 0 is a PPU mirror of the background entry, so its stored value is unused.
    out_of_range = sum(c.prg[offset + i] > 0x3F for offset in by_offset for i in range(192)
                       if not (i >= 128 and i % 4 == 0))
    c.checks["used_palette_values_above_0x3F"] = str(out_of_range)
    return sets


def metatiles(c: Context, sets: dict[int, bytes]):
    done = 0
    for r in c.of_class("metatile_layout"):
        if r["size"] != 1024:
            c.checks[f"metatile_{r['name']}"] = f"unexpected size {r['size']}"
            continue
        tileset = int(r["name"].split("_TS")[1].split("_")[0])
        data = c.prg[r["prg_offset"]:r["prg_offset"] + 1024]
        pages = MAP_PAGES if tileset == 0 else bg_pages(c, tileset)
        image = tile_sheet(c.chr, pages, data, range(256), 16, sets[tileset][:16], c.profile)
        r["exports"].append(c.save(f"metatiles/{r['name']}.png", image))
        r["status"] = "rendered"
        r["render_assumptions"] = {"chr_pages": list(pages), "palette_row": 0,
                                   "note": "Default bank and row for the tileset; levels may select others."}
        done += 1
    c.counts["metatile_layouts_rendered"] = done


def world_maps(c: Context, sets: dict[int, bytes]):
    colorsets = c.at("Map_Tile_ColorSets")
    layout0 = c.at("Tile_Layout_TS0")
    tiles = c.prg[layout0:layout0 + 1024]
    screens_total = 0
    for world in range(1, 10):
        start = c.at(f"W{world}_Map_Layout")
        end = c.prg.index(0xFF, start)
        data = c.prg[start:end]
        if not data or len(data) % 144:
            raise ValueError(f"World {world} map is not a whole number of 16x9 screens")
        screens = len(data) // 144
        screens_total += screens
        grid = [sum((list(data[s * 144 + row * 16:s * 144 + row * 16 + 16]) for s in range(screens)), [])
                for row in range(9)]
        row_index = c.prg[colorsets + world - 1]
        ids = [t for row in grid for t in row]
        image = tile_sheet(c.chr, MAP_PAGES, tiles, ids, 16 * screens,
                           sets[0][row_index * 16:row_index * 16 + 16], c.profile)
        record = c.mark(start, "rendered")
        record["world"] = world
        record["exports"].append(c.write_json(f"maps/world{world}.json",
                                              {"world": world, "screens": screens, "metatile_ids": grid,
                                               "palette_row": row_index}))
        record["exports"].append(c.save(f"maps/world{world}.png", image))
    c.counts["world_maps_decoded"] = 9
    c.counts["world_map_screens"] = screens_total


def levels(c: Context):
    page_a000 = c.at("PAGE_A000_ByTileset")
    level_records = {r["prg_offset"]: r for r in c.of_class("level_layout")}
    object_records = {r["prg_offset"]: r for r in c.of_class("level_object_list")}
    headers = {}
    for offset, r in level_records.items():
        data = c.prg[offset:offset + r["size"]]
        if r["size"] >= 10 and data[-1] == 0xFF:
            headers[offset] = level_header(data)
            r["header_decoded"] = True
            r["header"] = headers[offset]
    c.counts["level_layout_blocks"] = len(level_records)
    c.counts["level_headers_decoded"] = len(headers)

    def layout_at(tileset: int, address: int):
        if not 0 <= tileset < 19 or not 0xA000 <= address < 0xC000:
            return None
        return c.prg[page_a000 + tileset] * BANK + address - 0xA000

    def objects_at(address: int):
        return 6 * BANK + address - 0xC000 if 0xC000 <= address < 0xE000 else None

    entries, roots = [], []
    total = resolved = objects_total = objects_resolved = 0
    for world in range(1, 9):
        rows, cols = c.at(f"W{world}_ByRowType"), c.at(f"W{world}_ByScrCol")
        objsets, layouts = c.at(f"W{world}_ObjSets"), c.at(f"W{world}_LevelLayout")
        for label_offset in (rows, objsets, layouts):
            c.mark(label_offset)
        for i in range(cols - rows):
            row_type, screen_col = c.prg[rows + i], c.prg[cols + i]
            tileset = row_type & 0x0F
            obj, lay = c.word(objsets + 2 * i), c.word(layouts + 2 * i)
            offset = layout_at(tileset, lay)
            entry = {"world": world, "map_row": row_type >> 4, "map_screen": screen_col >> 4,
                     "map_column": screen_col & 15, "tileset": tileset, "layout_address": lay,
                     "object_address": obj, "layout_prg_offset": offset if offset in level_records else None}
            if 0xA000 <= lay < 0xC000:
                total += 1
                if offset in level_records:
                    resolved += 1
                    roots.append((offset, tileset, world, objects_at(obj)))
            obj_offset = objects_at(obj)
            if obj_offset is not None:
                objects_total += 1
                objects_resolved += obj_offset in object_records
            entries.append(entry)
    for table, tileset in (("Airship_Layouts", 10), ("CoinShip_Layouts", 10), ("ToadShop_Layouts", 7),
                           ("KingsRoomLayout_ByWorld", 2), ("LevelJctBQ_Layout", 14)):
        start = c.find(table)
        if start is None:
            continue
        r = c.mark(start)
        for i in range((r["prg_offset"] + r["size"] - start) // 2):
            offset = layout_at(tileset, c.word(start + 2 * i))
            if offset in level_records:
                roots.append((offset, tileset, None if table == "LevelJctBQ_Layout" else i + 1, None))
    c.write_json("levels/map_entries.json", entries)
    c.counts["map_level_entries"] = len(entries)
    c.checks["map_layout_pointers_resolving_to_level_block"] = f"{resolved}/{total}"
    c.checks["map_object_pointers_resolving_to_object_list"] = f"{objects_resolved}/{objects_total}"

    queue = list(roots)
    seen = set()
    while queue:
        offset, tileset, world, listed = queue.pop()
        if (offset, world, listed) in seen:
            continue
        seen.add((offset, world, listed))
        r = level_records[offset]
        r.setdefault("tilesets_used", [])
        r.setdefault("worlds", [])
        if tileset not in r["tilesets_used"]:
            r["tilesets_used"].append(tileset)
        if world is not None and world not in r["worlds"]:
            r["worlds"].append(world)
        r.setdefault("object_lists", [])
        if listed in object_records and listed not in r["object_lists"]:
            r["object_lists"].append(listed)
        h = headers.get(offset)
        if h:
            alt = layout_at(h["alt_tileset"], h["alt_layout"])
            if alt in level_records:
                queue.append((alt, h["alt_tileset"], world, objects_at(h["alt_objects"])))
    reached = {offset for offset, _, _ in seen}
    c.counts["level_layouts_reachable_from_tables"] = len(reached)
    c.counts["level_layouts_not_reached"] = len(level_records) - len(reached)
    exported = []
    for offset, h in sorted(headers.items()):
        r = level_records[offset]
        exported.append({"prg_offset": offset, "name": r["name"], "file": r["reference_file"],
                         "header": h, "tilesets_used": r.get("tilesets_used", []),
                         "worlds": r.get("worlds", []), "command_bytes": r["size"] - 10})
    c.write_json("levels/levels.json", exported)


def objects(c: Context):
    placements: dict[int, int] = {}
    parsed = failed = 0
    for r in c.of_class("level_object_list"):
        try:
            data = object_list(c.prg[r["prg_offset"]:r["prg_offset"] + r["size"]])
        except ValueError:
            failed += 1
            continue
        parsed += 1
        r["status"] = "decoded"
        r["exports"].append(c.write_json(f"levels/objects/{r['prg_offset']:05x}.json", data))
        for item in data["objects"]:
            placements[item["id"]] = placements.get(item["id"], 0) + 1
    c.counts["object_lists_parsed"] = parsed
    c.counts["object_lists_unparsed"] = failed
    c.counts["object_placements"] = sum(placements.values())

    names = {value: name for name, value in sorted(c.assembly.constants.items(), reverse=True)
             if name.startswith("OBJ_") and 0 <= value <= 0xD6}
    catalog = []
    with_page = 0
    for ident in sorted(set(names) | set(placements)):
        entry = {"id": ident, "name": names.get(ident), "name_source": "reference constant" if ident in names else None,
                 "placements_in_object_lists": placements.get(ident, 0), "sprite_chr_page": None,
                 "metasprite": "unresolved: drawn by per-object code"}
        group, index = divmod(ident, 36)
        if group < 5:
            table = c.at(f"ObjectGroup0{group}_PatTableSel")
            c.mark(table)
            value = c.prg[table + index]
            if value:
                page = value & 0x7F
                entry["sprite_chr_page"] = page
                entry["sprite_slot"] = 6 if value & 0x80 else 5
                with_page += 1
                if page < len(c.chr_pages):
                    c.chr_pages[page]["used_by"].append(f"object ${ident:02X} {names.get(ident, '')}".strip())
            for suffix in ("Attributes", "Attributes2", "Attributes3"):
                entry[suffix.lower()] = c.prg[c.at(f"ObjectGroup0{group}_{suffix}") + index]
        catalog.append(entry)
    c.write_json("sprites/objects.json", catalog)
    c.counts["object_ids_listed"] = len(catalog)
    c.counts["object_ids_with_sprite_chr_page"] = with_page
    c.counts["object_metasprites_reconstructed"] = 0


def dmc(c: Context):
    control, address, length = c.at("DMC_MODCTL_LUT"), c.at("DMC_MODADDR_LUT"), c.at("DMC_MODLEN_LUT")
    record = c.mark(control)
    count = record["prg_offset"] + record["size"] - control
    samples = {}
    for label, value in c.assembly.labels.items():
        if label.startswith("DMC") and "_" not in label and "." not in label and label in c.assembly.label_offsets:
            samples.setdefault((value & 0x3FFF) >> 6, (label, c.assembly.label_offsets[label]))
    index = []
    for i in range(count):
        key = c.prg[address + i]
        if key not in samples:
            continue
        label, offset = samples[key]
        size = c.prg[length + i] * 16 + 1
        rate = round(NTSC_CPU / DMC_PERIODS[c.prg[control + i] & 0x0F])
        relative = f"audio/dmc/{i:02d}_{label}.wav"
        path = c.output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        pcm = dmc_pcm(c.prg[offset:offset + size])
        with wave.open(str(path), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(rate)
            f.writeframes(pcm.tobytes())
        owner = c.mark(offset)
        owner["exports"].append(relative)
        index.append({"table_index": i, "sample": label, "prg_offset": offset, "bytes": size,
                      "rate_hz": rate, "file": relative})
    c.mark(address)
    c.mark(length)
    c.write_json("audio/dmc/index.json", index)
    c.counts["dmc_table_entries_rendered"] = len(index)


def music(c: Context):
    sequence = c.of_class("music_sequence_data")
    headers, hits = [], 0
    for r in c.of_class("music_segment_header"):
        if r["size"] % 7:
            continue
        r["status"] = "decoded"
        for o in range(r["prg_offset"], r["prg_offset"] + r["size"], 7):
            target = c.word(o + 1)
            offset = (28 * BANK + target - 0xA000 if 0xA000 <= target < 0xC000
                      else 29 * BANK + target - 0xC000)
            inside = any(s["prg_offset"] <= offset < s["prg_offset"] + s["size"] for s in sequence)
            hits += inside
            headers.append({"prg_offset": o, "name": r["name"], "rest_base": c.prg[o], "data_address": target,
                            "triangle": c.prg[o + 3], "square1": c.prg[o + 4], "noise": c.prg[o + 5],
                            "dmc": c.prg[o + 6]})
    c.write_json("audio/music_segment_headers.json", headers)
    c.counts["music_segment_headers_decoded"] = len(headers)
    c.checks["music_header_pointers_into_sequence_data"] = f"{hits}/{len(headers)}"


def screens(c: Context):
    parsed = candidates = 0
    for r in c.of_class("video_update_stream"):
        candidates += 1
        try:
            data = video_stream(c.prg[r["prg_offset"]:r["prg_offset"] + r["size"]])
        except ValueError:
            continue
        parsed += 1
        r["status"] = "decoded"
        r["exports"].append(c.write_json(f"screens/streams/{r['prg_offset']:05x}.json",
                                         {"name": r["name"], "records": data}))
    c.counts["video_update_blocks"] = candidates
    c.counts["video_update_blocks_parsed"] = parsed


def compare_palette(c: Context, sets: dict[int, bytes], capture: Path):
    if capture.suffix.lower() == ".zip":
        with zipfile.ZipFile(capture) as z:
            names = [n for n in z.namelist() if n.endswith("palette.bin")]
            if len(names) != 1:
                raise ValueError("Capture ZIP must hold exactly one palette.bin")
            data = z.read(names[0])
    else:
        data = capture.read_bytes()
    if len(data) != 32:
        raise ValueError("Palette RAM capture must be 32 bytes")
    # World 1-1 (tileset 1); its header selects the background and sprite rows.
    start = c.at("W101L")
    header = level_header(c.prg[start:start + 9])
    expected = (sets[1][header["bg_palette"] * 16:header["bg_palette"] * 16 + 16]
                + sets[1][header["object_palette"] * 16:header["object_palette"] * 16 + 16])
    # $3F10/$14/$18/$1C mirror $3F00/$04/$08/$0C, so the ROM's bytes there never reach palette RAM.
    compared = [i for i in range(32) if i not in (16, 20, 24, 28)]
    different = [i for i in compared if expected[i] != data[i]]
    c.checks["world_1_1_decoded_palette_vs_capture"] = (
        f"{len(compared) - len(different)}/{len(compared)} entries equal (4 mirrored sprite entries excluded)")
    c.write_json("palettes/world11_capture_comparison.json",
                 {"decoded": list(expected), "captured": list(data), "different_indexes": different})


def decode_all(rom: Rom, assembly, records, chr_pages, output: Path, *, profile=None,
               palette_capture: Path | None = None) -> dict:
    c = Context(rom, assembly, records, chr_pages, output, profile)
    export_raw(c)
    export_chr_pages(c)
    chr_usage(c)
    sets = palettes(c)
    metatiles(c, sets)
    world_maps(c, sets)
    levels(c)
    objects(c)
    dmc(c)
    music(c)
    screens(c)
    if palette_capture:
        compare_palette(c, sets, palette_capture)
    c.gaps += [
        "No render in this run has been compared with emulator frames; 'rendered' is not 'verified on screen'.",
        "Level construction command streams are not executed; levels are not composed into maps.",
        "Metasprites and animations are not reconstructed; sprite tiles are only linked to object ids by CHR page.",
        "Player, projectile and effect sprites have no per-asset catalog beyond their raw tables.",
        "Title, ending, bonus and status screens are parsed streams or raw tables, not composed images.",
        "Text character mapping is not established.",
        "Music and effect sequence formats are not decoded; run spritemine.audio_catalog for emulated audio.",
        "Immediate operands inside program code (some graphics and palette values) are not catalogued.",
    ]
    if profile is None:
        c.gaps.append("No RGB profile supplied: renders are grayscale.")
    return {"counts": c.counts, "checks": c.checks, "gaps": c.gaps}
