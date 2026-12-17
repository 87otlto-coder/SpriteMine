"""Decode how SMB3 US PRG1 areas lead to one another, and what the unreached layout blocks are.

Everything here is derived from the user's verified ROM. The pinned Southbird disassembly is read
at run time to find labels and tile constants (never written to output), and every table it names
is read back from the ROM bytes. Pipe and door behaviour is the game's own rule, transcribed from
``Player_DoSpecialTiles`` / ``PipeEntryPrepare`` (see ``docs/LEVEL_LINKS.md`` for the code path of
each rule). Where the game's own junction code can be executed it is: ``Level_JctCtl_Do`` runs on
``spritemine.cpu6502`` after the departing level has been loaded, so destination pointers, tileset
and arrival position are the game's, not a transcription.

Evidence labels used in the output:

- ``decoded``: read from ROM bytes by a rule taken from the disassembly, or produced by running the
  game's own routine.
- ``hypothesis``: consistent with the code but not confirmed in play.

    python -m spritemine.level_links ROM OUTPUT_DIR REPORT_DIR --fetch-reference [--rgb-profile P]
"""
from __future__ import annotations

import argparse
import copy
import html
import json
import re
import sys
import tarfile
from collections import Counter, defaultdict
from pathlib import Path

from . import cpu6502, inventory, refasm
from . import inventory_decode as dec
from . import level_build
from .rom import load_rom

BANK = cpu6502.BANK
HEADER_BYTES = 9
SCHEMA = 1

# -- the level header ---------------------------------------------------------------------
EXIT_DIRECTION_NAMES = {0: "none", 1: "top of pipe", 2: "bottom of pipe", 3: "right of pipe",
                        4: "left of pipe", 5: "in-level transit"}
VSCROLL_NAMES = {0: "locked low", 1: "free", 2: "locked (arbitrary)", 3: "undefined"}


def decode_header(data: bytes, constants: dict | None = None) -> dict:
    """The 9 header bytes of a layout block (``LevelLoad`` in PRG030).

    bytes 0-1 alternate layout, 2-3 alternate objects, then four packed bytes. ``constants`` (the
    reference's ``LEVEL*_`` names) adds readable names for the coded fields.
    """
    if len(data) < HEADER_BYTES:
        raise ValueError("Level header needs 9 bytes")
    size, pal, tileset, bg, music = data[4:9]
    header = {
        "alt_layout": data[0] | data[1] << 8, "alt_objects": data[2] | data[3] << 8,
        "size": size & 0x0F, "screens": (size & 0x0F) + 1, "y_start": size >> 5,
        "two_player_vs_flag": bool(size & 0x10),
        "bg_palette": pal & 7, "object_palette": 8 + (pal >> 3 & 3), "x_start": pal >> 5 & 3,
        "unused_flag": bool(pal & 0x80),
        "alt_tileset": tileset & 0x0F, "vertical": bool(tileset & 0x10),
        "vscroll_mode": tileset >> 5 & 3, "vscroll_mode_name": VSCROLL_NAMES[tileset >> 5 & 3],
        "pipe_not_exit": bool(tileset & 0x80),
        "bg_bank_index": bg & 0x1F, "initial_action": bg >> 5,
        "music": music & 0x0F, "clock": music >> 6,
    }
    if constants:
        header["names"] = {
            "y_start": _name(constants, "LEVEL1_YSTART_", size & 0xE0),
            "x_start": _name(constants, "LEVEL2_XSTART_", pal & 0x60),
            "initial_action": _name(constants, "LEVEL4_INITACT_", bg & 0xE0),
            "music": _name(constants, "LEVEL5_BGM_", music & 0x0F),
            "clock": _name(constants, "LEVEL5_TIME_", music & 0xC0),
        }
    return header


def _name(constants: dict, prefix: str, value: int):
    for key, item in sorted(constants.items()):
        if key.startswith(prefix) and item == value:
            return key[len(prefix):]
    return None


Y_SENTINEL, X_SENTINEL = 0xEE, 0x11   # never valid: a Y byte's low nibble is 0-5


def load_with_starts(an, offset: int, tileset: int, world_index: int, seed: bytes = level_build.SEEDS[0]):
    """Load a layout block with the game's loader and report which junction entries it sets.

    Layout commands are not all the same length, so the stream is not parsed here. Instead the two
    arrays ``Level_JctYLHStart`` / ``Level_JctXLHStart`` are filled with values the loader can never
    write, the game's own ``LevelLoad_ByTileset`` runs, and an entry that no longer holds its filler
    was set by this block (``LoadLevel_StoreJctStart``). The arrays belong to the level being left:
    the entry used is the one for the screen the player is on when entering the pipe or door.
    """
    labels = an.labels
    base = cpu6502.Machine

    class Seeded(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            # the arrays live in work RAM ($7F54-$7F73), not in the 2 KiB of CPU RAM
            for i in range(16):
                self.write(labels["Level_JctYLHStart"] + i, Y_SENTINEL)
                self.write(labels["Level_JctXLHStart"] + i, X_SENTINEL)

    machines: list = []
    cpu6502.Machine = Seeded
    try:
        level = level_build.run_loader(an.prg, an.asm, offset, tileset, world_index, seed, keep=machines)
    finally:
        cpu6502.Machine = base
    machine = machines[0]
    starts = {}
    for i in range(16):
        y = machine.read(labels["Level_JctYLHStart"] + i)
        x = machine.read(labels["Level_JctXLHStart"] + i)
        if y != Y_SENTINEL or x != X_SENTINEL:
            starts[i] = {"y_byte": y, "x_byte": x}
    return level, machine, starts


# -- pipes and doors ---------------------------------------------------------------------
TILE_NAMES = ("TILE1_PIPETB1_L", "TILE1_PIPETB1_R", "TILE1_PIPETB2_L", "TILE1_PIPETB2_R",
              "TILE1_PIPETB4_L", "TILE1_PIPETB4_R", "TILE3_PIPETB5_L", "TILE3_PIPETB5_R",
              "TILE1_PIPEH1_B", "TILE8_SCENPIPE_ENDH1B", "TILE8_PIPEH3_B", "TILE8_SCENPIPE_ENDVL",
              "TILE8_SCENPIPE_ENDVR", "TILEA_DOOR1", "TILEA_DOOR2")

# Level_PipeMove bits 2-4 (smb3.asm comment above ``Level_PipeMove``) -> what the game does
PIPE_ACTIONS = {1: "exit_level_or_alt_area", 2: "big_question_area", 3: "alt_area",
                4: "generic_end_area", 5: "in_level_transit"}

# Which tileset indexes enable the extra pipe tiles: PipeTile_EnableByTileset bit 7 enables
# TILE3_PIPETB5, bit 6 enables TILE8_PIPEH3_B. Indexed by Level_TilesetIdx = Level_Tileset - 1.


def pipe_kind_vertical(tile: int, vertical_level: bool, mask: int, tiles: dict, in_big_q: bool = False):
    """Pipe reached by pressing down on its mouth or up into it (``Player_DoSpecialTiles``).

    Returns ``None`` or one of ``alt`` (TILE1_PIPETB1), ``big_question`` (TILE1_PIPETB2),
    ``generic_end`` (TILE3_PIPETB5, only when the tileset's mask bit 7 is set) and ``transit``
    (TILE1_PIPETB4, or TILE8_SCENPIPE_ENDV* in a vertical level).
    """
    base = tiles["TILE1_PIPETB2_R"]
    index = base - tile
    if 0 <= index <= 3:                       # TILE1_PIPETB2_R .. TILE1_PIPETB1_L, in id order
        if in_big_q:
            return "big_question"             # every such pipe in the bonus area toggles back
        return "big_question" if index <= 1 else "alt"
    if mask & 0x80 and 0 <= tiles["TILE3_PIPETB5_R"] - tile <= 1:
        return "generic_end"
    end = tiles["TILE8_SCENPIPE_ENDVR"] if vertical_level else tiles["TILE1_PIPETB4_R"]
    if 0 <= end - tile <= 1:
        return "transit"
    return None


def pipe_kind_horizontal(tile: int, vertical_level: bool, mask: int, tiles: dict, in_big_q: bool = False):
    """Pipe entered sideways: the tile at the player's head is a horizontal pipe mouth."""
    if vertical_level and tile == tiles["TILE8_SCENPIPE_ENDH1B"]:
        return "transit"
    if tile == tiles["TILE1_PIPEH1_B"]:
        return "big_question" if in_big_q else "alt"
    if mask & 0x40 and tile == tiles["TILE8_PIPEH3_B"]:
        return "generic_end"
    return None


def door_kind(tile: int, tileset: int, tiles: dict):
    """DOOR2 works everywhere; DOOR1 only in the mini-fortress style (Level_TilesetIdx = 1)."""
    if tile == tiles["TILEA_DOOR2"] or (tile == tiles["TILEA_DOOR1"] and tileset == 2):
        return "alt"
    return None


def scan_entries(grid: list[list[int]], vertical: bool, tileset: int, mask: int, tiles: dict,
                 in_big_q: bool = False) -> list[dict]:
    """Every tile cell of a map that the game would treat as a pipe mouth or a door."""
    cells = []
    for y, row in enumerate(grid):
        for x, tile in enumerate(row):
            for entry, kind in (("vertical", pipe_kind_vertical(tile, vertical, mask, tiles, in_big_q)),
                                ("horizontal", pipe_kind_horizontal(tile, vertical, mask, tiles, in_big_q)),
                                ("door", door_kind(tile, tileset, tiles))):
                if kind:
                    cells.append({"x": x, "y": y, "tile": tile, "kind": kind, "entry": entry})
    return cells


def group_mouths(cells: list[dict]) -> list[dict]:
    """Join the left and right tile of a vertical pipe or a door into one entrance."""
    taken, out = set(), []
    index = {(c["x"], c["y"], c["entry"], c["kind"]): c for c in cells}
    for c in sorted(cells, key=lambda c: (c["y"], c["x"])):
        key = (c["x"], c["y"], c["entry"], c["kind"])
        if key in taken:
            continue
        if c["entry"] == "door" and (c["x"], c["y"] - 1, c["entry"], c["kind"]) in index:
            continue  # a door is two tiles tall; list it once, by its top tile
        width = 1
        if c["entry"] in ("vertical", "door"):
            while (c["x"] + width, c["y"], c["entry"], c["kind"]) in index and width < 2:
                taken.add((c["x"] + width, c["y"], c["entry"], c["kind"]))
                width += 1
        taken.add(key)
        out.append({"x": c["x"], "y": c["y"], "width": width, "entry": c["entry"], "kind": c["kind"],
                    "tiles": [index[(c["x"] + i, c["y"], c["entry"], c["kind"])]["tile"]
                              for i in range(width)]})
    return out


def departure_screen(x: int, y: int, vertical: bool) -> int:
    """Index into the junction arrays: ``Player_XHi``, or the vertical equivalent.

    For a vertical level the game uses ``LevelJct_GetVScreenH``: the player's level Y hi byte, plus
    one when ``Y + 16 * YHi`` reaches $F0.
    """
    if not vertical:
        return x // 16
    yy = y * 16
    yhi, ylo = yy >> 8, yy & 0xFF
    total = ylo + yhi * 16
    return yhi + (1 if total >= 0xF0 else 0)


# -- running the game's junction code ----------------------------------------------------------
class Junction:
    """Runs ``Level_JctCtl_Do`` on the 6502 core from a loaded level."""

    def __init__(self, labels: dict[str, int], prg: bytes, constants: dict):
        self.labels, self.prg = labels, prg
        self.page = prg[labels["__page_26"]] if "__page_26" in labels else 26

    def _call(self, machine, control: int, screen: int, vertical: bool, world: int,
              big_q_flag: int = 0, y: int = 0, y_hi: int = 0):
        L = self.labels
        m = machine

        def poke(name, value, index=0):
            m.write(L[name] + index, value & 0xFF)

        poke("Level_JctCtl", control)
        poke("World_Num", world)
        poke("LevelJctBQ_Flag", big_q_flag)
        if vertical:
            poke("Player_YHi", y_hi)
            poke("Player_Y", y)
        poke("Player_XHi", 0 if vertical else screen)
        a000 = m.regs[7]
        m.set_banks(self.page, m.regs[6])
        try:
            m.call(L["Level_JctCtl_Do"])
        finally:
            m.set_banks(a000, m.regs[6])
        read = lambda name, index=0: m.read(L[name] + index)
        return {"x_hi": read("Player_XHi"), "x": read("Player_X"), "y_hi": read("Player_YHi"),
                "y": read("Player_Y"), "vert_scroll": read("Vert_Scroll"),
                "exit_direction_code": read("Level_PipeExitDir"),
                "exit_direction": EXIT_DIRECTION_NAMES.get(read("Level_PipeExitDir"), "unknown"),
                "vertical": bool(read("Level_7Vertical")), "tileset": read("Level_Tileset"),
                "layout_address": read("Level_LayPtr_AddrL") | read("Level_LayPtr_AddrH") << 8,
                "object_address": read("Level_ObjPtr_AddrL") | read("Level_ObjPtr_AddrH") << 8}

    def run(self, machine, control: int, screen: int, vertical: bool, world: int, **kwargs) -> dict:
        return self._call(copy.deepcopy(machine), control, screen, vertical, world, **kwargs)


# -- pointer resolution ---------------------------------------------------------------------
class Pointers:
    """Turn the 16-bit pointers the game stores into layout blocks and object lists."""

    def __init__(self, prg: bytes, page_a000: int, layouts: dict[int, dict], objects: dict[int, dict],
                 page_c000: int | None = None):
        self.prg, self.page, self.layouts, self.objects = prg, page_a000, layouts, objects
        self.page_c = page_c000

    def layout(self, tileset: int, address: int):
        """Block for a layout pointer under a tileset's A000 and C000 pages (``SetPages_ByTileset``)."""
        if not 0 <= tileset < 19:
            return None
        if 0xA000 <= address < 0xC000:
            offset = self.prg[self.page + tileset] * BANK + address - 0xA000
        elif 0xC000 <= address < 0xE000 and self.page_c is not None:
            offset = self.prg[self.page_c + tileset] * BANK + address - 0xC000
        else:
            return None
        return offset if offset in self.layouts else None

    def object_list(self, address: int):
        if not 0xC000 <= address < 0xE000:
            return None
        offset = 6 * BANK + address - 0xC000
        return offset if offset in self.objects else None


# -- reference text index (labels only; no source text is kept) ------------------------------
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_LABEL = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):")


def reference_index(files: dict[str, str]) -> dict[str, list[tuple]]:
    """label -> [(file, line, enclosing label, is_definition)] over the reference, tokens only."""
    index: dict[str, list[tuple]] = defaultdict(list)
    for name, text in files.items():
        current = None
        for number, line in enumerate(text.split("\n"), 1):
            code = line.split(";")[0]
            match = _LABEL.match(code)
            if match:
                current = match.group(1)
            for token in set(_TOKEN.findall(code)):
                index[token].append((name, number, current, bool(match and match.group(1) == token)))
    return index


# Tables that carry layout pointers and are read by a known routine: (label, entries, how)
POINTER_TABLES = (
    ("Vs_Battlefields", 12, "2P Vs mode (PRG030 sets Level_Tileset = 18)", 18, None),
    ("Bonus_LayoutData", 5, "N-Spade bonus game (PRG012 MO_NSpade sets Level_Tileset = 15, index fixed at 0)", 15, None),
    ("LevelJctGE_Layout", 8, "generic end-of-level pipe area, by world (LevelJctGE_Tileset)", None, "LevelJctGE_Tileset"),
    ("LevelJctBQ_Layout", 8, "Big [?] block bonus area, by world (LevelJctBQ_Tileset)", None, "LevelJctBQ_Tileset"),
    ("KingsRoomLayout_ByWorld", 8, "King's room, by world (PRG012 sets Level_Tileset = 2)", 2, None),
    ("Airship_Layouts", 8, "airship map object, by world (tileset 10)", 10, None),
    ("CoinShip_Layouts", 8, "coin ship map object, by world (tileset 10)", 10, None),
    ("ToadShop_Layouts", 8, "white Toad House, by world (tileset 7)", 7, None),
)

# Routines that end a level by setting Level_ExitToMap (or the king's-room fall), checked for
# existence in the pinned reference at run time. (label, what it is)
EXIT_ROUTINES = (
    ("EndLevelCard_Exit", "end-of-level card: timer expires, Map_ReturnStatus = 0, Level_ExitToMap"),
    ("ObjNorm_BoomBoomQBall", "Boom Boom's end-level ball: Level_ExitToMap after the fortress effect"),
    ("LevelEvent_TreasureBox", "treasure box delay: Level_ExitToMap when the counter runs out"),
    ("Koopaling_FallOff", "Koopaling defeated: Player_FallToKing set, Level_ExitToMap falls to the king's room"),
    ("ObjNorm_PDoor", "P-switch door: sets Level_JctCtl 1 (exit) or 3 (alt area) by Level_PipeNotExit"),
    ("PipeEntryPrepare", "pipe entry: Level_PipeMove action 1 to 5"),
    ("Level_PipeEnter", "action 1 sets Level_JctCtl = 1, Level_ExitToMap = 1; 2 to 4 set Level_JctCtl"),
    ("HandleLevelJunction", "fade out and swap to the area chosen by Level_JctCtl_Do"),
    ("Level_JctCtl_Do", "dynamic jump on Level_JctCtl: 1 init, 2 big [?], 3 general, 4 generic exit, 5 special Toad House"),
)
EXIT_OBJECTS = (("OBJ_ENDLEVELCARD", "end_card", "decoded"), ("OBJ_BOOMBOOMQBALL", "boss_ball", "decoded"),
                ("OBJ_PSWITCHDOOR", "p_switch_door", "decoded"),
                ("OBJ_TREASUREBOXAPPEAR", "treasure_box", "hypothesis"), ("OBJ_TREASUREBOX", "treasure_box", "hypothesis"))


class Analysis:
    """All state needed to analyse levels: ROM, reference, blocks, pointer helpers."""

    def __init__(self, rom, assembly, records: list[dict], output: Path, files: dict[str, str]):
        self.rom, self.prg, self.asm = rom, rom.prg, assembly
        self.labels = {**assembly.constants, **assembly.labels}
        self.constants = assembly.constants
        self.context = dec.Context(rom, assembly, records, inventory.chr_records(rom), output, None)
        dec.levels(self.context)
        self.map_entries = json.loads((output / "levels/map_entries.json").read_text(encoding="utf-8"))
        self.blocks = {r["prg_offset"]: r for r in self.context.of_class("level_layout")}
        self.object_records = {r["prg_offset"]: r for r in self.context.of_class("level_object_list")}
        self.page = assembly.label_offsets["PAGE_A000_ByTileset"]
        self.page_c = assembly.label_offsets["PAGE_C000_ByTileset"]
        self.pointers = Pointers(self.prg, self.page, self.blocks, self.object_records, self.page_c)
        self.tiles = {name: self.constants[name] for name in TILE_NAMES}
        self.mask_table = assembly.label_offsets["PipeTile_EnableByTileset"]
        self.junction = Junction(self.labels, self.prg, self.constants)
        self.object_names = {v: k for k, v in sorted(self.constants.items(), reverse=True)
                             if k.startswith("OBJ_") and 0 <= v <= 0xD6}
        self.files = files
        self.references = None
        self._label_at = defaultdict(list)
        for label, offset in assembly.label_offsets.items():
            self._label_at[offset].append(label)

    def labels_at(self, offset: int) -> list[str]:
        return self._label_at.get(offset, [])

    def mask(self, tileset: int) -> int:
        index = tileset - 1
        return self.prg[self.mask_table + index] if 0 <= index < 14 else 0

    def block_name(self, offset: int) -> str:
        record = self.blocks[offset]
        owned = self.labels_at(offset)
        return owned[0] if owned else f"{record['name']}?"

    def table_words(self, label: str, count: int) -> list[int]:
        start = self.asm.label_offsets[label]
        return [self.prg[start + 2 * i] | self.prg[start + 2 * i + 1] << 8 for i in range(count)]

    def table_bytes(self, label: str, count: int) -> list[int]:
        start = self.asm.label_offsets[label]
        return list(self.prg[start:start + count])

    def object_entries(self, block_offset: int) -> list[dict]:
        record = self.blocks[block_offset]
        found = []
        for listed in record.get("object_lists", []):
            size = self.object_records[listed]["size"]
            try:
                data = dec.object_list(self.prg[listed:listed + size])
            except ValueError:
                continue
            for item in data["objects"]:
                found.append({**item, "list_prg_offset": listed, "name": self.object_names.get(item["id"])})
        return found


def analyse_node(an: Analysis, offset: int, tileset: int, worlds: list[int], *,
                 in_big_q: bool = False) -> dict:
    """One layout block loaded with one tileset: header, entrances, arrival positions, exits."""
    record = an.blocks[offset]
    data = an.prg[offset:offset + record["size"]]
    header = decode_header(data, an.constants)
    world_index = (worlds[0] - 1) if worlds else 0
    level, machine, starts = load_with_starts(an, offset, tileset, world_index)
    cells = scan_entries(level["grid"], level["vertical"], tileset, an.mask(tileset), an.tiles, in_big_q)
    mouths = group_mouths(cells)
    for mouth in mouths:
        mouth["screen"] = departure_screen(mouth["x"], mouth["y"], level["vertical"])
        mouth["has_start_entry"] = mouth["screen"] in starts
    node = {
        "prg_offset": offset, "label": an.block_name(offset), "reference_file": record["reference_file"],
        "tileset": tileset, "worlds": worlds, "screens": level["screens"], "vertical": level["vertical"],
        "header": header, "junction_starts": {str(k): v for k, v in sorted(starts.items())},
        "object_lists": list(record.get("object_lists", [])),       # PRG offsets of the lists paired with it
        "entrances": mouths,
        "in_big_question_area": in_big_q,
    }
    node["junction_starts_by_int"] = set(starts)
    node["_machine"] = machine
    node["_level"] = level
    return node


def resolve_alt(an: Analysis, node: dict) -> dict | None:
    header = node["header"]
    target = an.pointers.layout(header["alt_tileset"], header["alt_layout"])
    if target is None:
        return None
    return {"prg_offset": target, "tileset": header["alt_tileset"], "label": an.block_name(target),
            "object_list": an.pointers.object_list(header["alt_objects"])}


POSITION_KEYS = ("x", "x_hi", "y", "y_hi", "exit_direction", "exit_direction_code", "vert_scroll", "vert_scroll_hi")


def arrival_for(an: Analysis, node: dict, control: int, mouth: dict, world: int, *, big_q_flag: int = 0):
    y = mouth["y"] * 16
    try:
        result = an.junction.run(node["_machine"], control, mouth["screen"], node["vertical"], world,
                                 big_q_flag=big_q_flag, y=y & 0xFF, y_hi=y >> 8)
    except cpu6502.CpuError as exc:
        return {"error": str(exc)}
    if control == 1:
        # Level_JctInit swaps layout, objects and tileset only; it never sets the player position (observed in
        # MesenCE: Mario arrives where he stood at the door). Whatever the simulation shows there is stale RAM.
        result = {**result, **{k: None for k in POSITION_KEYS if k in result}, "keeps_player_position": True}
    return result


def links_for_node(an: Analysis, node: dict, big_q_blocks: set) -> list[dict]:
    """Outgoing links from the entrances found in one built node."""
    edges, header = [], node["header"]
    worlds = node["worlds"] or [None]
    alt = resolve_alt(an, node)
    for mouth in node["entrances"]:
        kind = mouth["kind"]
        base = {"from": [node["prg_offset"], node["tileset"]],
                "trigger": {k: mouth[k] for k in ("x", "y", "width", "entry", "tiles", "screen")},
                "evidence": "decoded"}
        if kind == "transit":
            edges.append({**base, "type": "in_level_transit", "to": [node["prg_offset"], node["tileset"]],
                          "note": "moves through the pipe inside this area; the far end is not resolved here",
                          "evidence": "hypothesis"})
        elif kind == "alt":
            if node["in_big_question_area"]:
                kind = "big_question"
            elif not header["pipe_not_exit"] and mouth["entry"] != "door":
                edges.append({**base, "type": "exit_to_map", "to": None})
                continue
            else:
                edge = {**base, "type": "alt_area", "to": ([alt["prg_offset"], alt["tileset"]] if alt else None),
                        "to_object_list": alt["object_list"] if alt else None}
                if alt is None:
                    edge["unresolved"] = {"alt_layout": header["alt_layout"], "alt_tileset": header["alt_tileset"]}
                # A door sets Level_JctCtl = 1 when pipes exit to the map, and the junction code treats 1 as
                # Level_JctInit (alternate area); only a pipe reaches Level_PipeEnter, which flags exit to map.
                control = 1 if (mouth["entry"] == "door" and not header["pipe_not_exit"]) else 3
                edge["arrival"] = arrival_for(an, node, control, mouth, (worlds[0] or 1) - 1)
                edge["arrival_from_entry"] = mouth["has_start_entry"]
                edges.append(edge)
                continue
        if kind == "big_question":
            for world in worlds:
                w = (world or 1) - 1
                if node["in_big_question_area"]:
                    edge = {**base, "type": "big_question_return", "to": "origin (restored from backup)",
                            "arrival": arrival_for(an, node, 2, mouth, w, big_q_flag=1)}
                else:
                    target = an.pointers.layout(an.table_bytes("LevelJctBQ_Tileset", 8)[w],
                                                an.table_words("LevelJctBQ_Layout", 8)[w])
                    edge = {**base, "type": "big_question_area", "world": world,
                            "to": [target, an.table_bytes("LevelJctBQ_Tileset", 8)[w]] if target else None,
                            "arrival": arrival_for(an, node, 2, mouth, w)}
                edge["arrival_from_entry"] = mouth["has_start_entry"]
                edges.append(edge)
        elif kind == "generic_end":
            for world in worlds:
                w = (world or 1) - 1
                tileset = an.table_bytes("LevelJctGE_Tileset", 8)[w]
                target = an.pointers.layout(tileset, an.table_words("LevelJctGE_Layout", 8)[w])
                edges.append({**base, "type": "generic_end_area", "world": world, "arrival_uses_start_table": False,
                              "to": [target, tileset] if target else None,
                              "arrival": arrival_for(an, node, 4, mouth, w)})
        elif kind == "door":
            pass
    # doors: the same two outcomes as an alt pipe
    return edges


def table_entries(an: Analysis) -> list[dict]:
    """Layouts that the game picks from a table instead of from a map slot or a header.

    Airship, coin ship, King's room, white Toad House, 2P Vs, the bonus game, and the per-world
    Big [?] and generic end areas. Each row names the table, the index and the block, read from the ROM.
    The special warp-whistle Toad House is set by code (``TOAD_SpecL``) and is listed with its own note.
    """
    rows = []
    for table, count, how, fixed, tileset_label in POINTER_TABLES:
        if table not in an.asm.label_offsets:
            continue
        tilesets = an.table_bytes(tileset_label, count) if tileset_label else [fixed] * count
        for index, address in enumerate(an.table_words(table, count)):
            target = an.pointers.layout(tilesets[index], address)
            rows.append({"type": "table_entry", "table": table, "index": index,
                         "world": index + 1 if count == 8 else None, "how": how,
                         "to": [target, tilesets[index]] if target is not None else None,
                         "layout_address": address, "evidence": "decoded"})
    if "TOAD_SpecL" in an.asm.label_offsets:
        target = an.asm.label_offsets["TOAD_SpecL"]
        rows.append({"type": "code_entry", "table": None, "how": "special Toad House for the 1-3 warp whistle "
                     "(ObjNorm in PRG001 sets Level_LayPtr to TOAD_SpecL and Level_JctCtl = 5; tileset 7)",
                     "to": [target, 7], "evidence": "decoded"})
    return rows


def exit_objects(an: Analysis, offset: int) -> list[dict]:
    wanted = {an.constants[name]: (label, status) for name, label, status in EXIT_OBJECTS if name in an.constants}
    return [{"object": item["name"], "kind": wanted[item["id"]][0], "evidence": wanted[item["id"]][1],
             "x": item["x"], "y": item["y"]} for item in an.object_entries(offset) if item["id"] in wanted]


def pointer_hits(an: Analysis, offset: int, limit: int = 8) -> dict:
    """Places in PRG-ROM that hold the block's CPU address as a little-endian word.

    A coarse cross-check on the reference text: any 16-bit constant that happens to equal the
    address counts, so a hit is a lead and not proof of a reference. Hits inside the block itself
    are left out.
    """
    base = offset % BANK
    words = {0xA000 + base, 0xC000 + base}
    hits = []
    prg = an.prg
    for i in range(len(prg) - 1):
        if (prg[i] | prg[i + 1] << 8) in words and not offset <= i < offset + an.blocks[offset]["size"]:
            hits.append(i)
    owners = {}
    for i in hits:
        owner = next((r for r in an.context.records if r["prg_offset"] <= i < r["prg_offset"] + r["size"]), None)
        owners[i] = owner["class"] if owner else None
    noise = {"program_code", "dmc_sample", "sprite_graphics_table", "sprite_pattern_table", "music_sequence_data"}
    data_hits = [i for i in hits if owners[i] not in noise]
    return {"count": len(hits), "count_outside_code_and_sample_data": len(data_hits),
            "first_outside_code_and_sample_data": [{"prg_offset": i, "in": owners[i]} for i in data_hits[:limit]]}


def classify_unreached(an: Analysis, built_offsets: set[int]) -> list[dict]:
    """The layout blocks that no map slot or header link reaches, with how each is referenced."""
    an.references = an.references or reference_index(an.files)
    built_data = {an.prg[o:o + an.blocks[o]["size"]]: o for o in built_offsets}
    table_hits = defaultdict(list)       # block offset -> [(table, index, tileset hint, note)]
    for table, count, note, fixed, tileset_label in POINTER_TABLES:
        if table not in an.asm.label_offsets:
            continue
        tilesets = an.table_bytes(tileset_label, count) if tileset_label else [fixed] * count
        for index, address in enumerate(an.table_words(table, count)):
            target = an.pointers.layout(tilesets[index], address)
            if target is not None:
                table_hits[target].append({"table": table, "index": index, "tileset": tilesets[index], "how": note})
    out = []
    for offset, record in sorted(an.blocks.items()):
        if record.get("tilesets_used"):
            continue
        data = an.prg[offset:offset + record["size"]]
        labels = an.labels_at(offset)
        refs = [{"file": f, "line": n, "in": table} for label in labels
                for f, n, table, definition in an.references.get(label, []) if not definition]
        twins = [{"prg_offset": o, "label": an.labels_at(o)[0] if an.labels_at(o) else None}
                 for o, r in an.blocks.items() if o != offset and r["size"] == record["size"]
                 and an.prg[o:o + r["size"]] == data]
        entry = {"twins_with_identical_bytes": twins, "prg_offset": offset, "label": labels[0] if labels else None, "reference_file": record["reference_file"],
                 "size": record["size"], "bank": offset // BANK,
                 "references_in_reference_text": refs[:8], "table_references": table_hits.get(offset, [])}
        entry["byte_pointer_hits"] = pointer_hits(an, offset)
        if record["size"] == HEADER_BYTES + 1:
            entry["category"] = "empty_placeholder"
        elif data in built_data:
            entry["category"] = "copy_of_built_block"
            entry["copy_of"] = {"prg_offset": built_data[data], "label": an.block_name(built_data[data])}
        elif entry["table_references"]:
            entry["category"] = "reached_by_table"
        else:
            entry["category"] = "not_reached"
        out.append(entry)
    return out


def special_candidates(an: Analysis, entry: dict) -> list[int]:
    """Tilesets that could load the block (its own bytes do not name one).

    A table that reaches the block names the tileset. Otherwise: tilesets whose A000 page holds it;
    page 14 is the shared C000 page of every ordinary tileset, so a block there can only be told
    apart by its file group (the 2P Vs battlefields use tileset 18); other C000 pages pick tilesets 15-17.
    """
    if entry["table_references"]:
        return [entry["table_references"][0]["tileset"]]
    bank = entry["bank"]
    by_a = [t for t in range(1, 19) if an.prg[an.page + t] == bank]
    if by_a:
        return by_a
    if bank == an.prg[an.page_c + 18] and "/2PVs/" in entry["reference_file"]:
        return [18]
    return [t for t in range(15, 18) if an.prg[an.page_c + t] == bank]


def analyse_special(an: Analysis, entry: dict) -> dict:
    """Header, commands and (when a tileset can be chosen) the map of one special block."""
    offset = entry["prg_offset"]
    data = an.prg[offset:offset + entry["size"]]
    result = {**entry, "header": decode_header(data, an.constants)}
    candidates = special_candidates(an, entry)
    result["tileset_candidates"] = candidates
    result["tileset_basis"] = ("named by the table that reaches it" if entry["table_references"]
                               else "every tileset whose A000 page is this block's bank; the block's own bytes do not name one")
    header = result["header"]
    alt = an.pointers.layout(header["alt_tileset"], header["alt_layout"])
    result["alt_target"] = ({"prg_offset": alt, "label": an.block_name(alt), "tileset": header["alt_tileset"]}
                            if alt is not None else None)
    for tileset in candidates:
        try:
            level, _, starts = load_with_starts(an, offset, tileset, 0)
            result["junction_starts"] = {str(k): v for k, v in sorted(starts.items())}
        except (cpu6502.CpuError, KeyError, IndexError) as exc:
            result.setdefault("build_errors", []).append({"tileset": tileset, "error": str(exc)})
            continue
        result["built_tileset"] = tileset
        result["screens"] = level["screens"]
        result["vertical"] = level["vertical"]
        result["_level"] = level
        break
    return result


# -- output ------------------------------------------------------------------------------------
def page(title: str, body: str) -> str:
    return ("<!doctype html><meta charset=utf-8><title>" + html.escape(title) + "</title><style>"
            "body{font:14px system-ui;margin:20px;background:#222;color:#ddd}table{border-collapse:collapse}"
            "td,th{border:1px solid #555;padding:3px 7px;vertical-align:top}a{color:#8cf}"
            "img{image-rendering:pixelated;max-width:100%}code{color:#fc8}</style><h1>" + html.escape(title)
            + "</h1>" + body)


def links_page(nodes: list[dict], edges: list[dict], map_entries: list[dict], names: dict) -> str:
    def label(key):
        if key is None:
            return "world map"
        if isinstance(key, str):
            return html.escape(key)
        return html.escape(names.get(tuple(key), str(key)))
    rows = []
    for edge in edges:
        trig = edge.get("trigger") or {}
        if "screen" in trig:
            where = f"col {trig['x']}, row {trig['y']}, screen {trig['screen']}"
        elif "map_row" in trig:
            where = f"map screen {trig['map_screen']}, column {trig['map_column']}, row {trig['map_row']}"
        else:
            where = ", ".join(f"{k} {v}" for k, v in trig.items() if k in ("object", "x", "y"))
        arrival = edge.get("arrival") or {}
        arr = (f"screen {arrival['x_hi']} x {arrival['x']} y {arrival['y']}, exits {arrival['exit_direction']}"
               if arrival and arrival.get("x") is not None else
               ("keeps the position at the door" if arrival.get("keeps_player_position") else ""))
        if "from" in edge:
            source = label(edge["from"])
        else:                           # table and code entries have no departing level
            table, index = edge.get("table"), edge.get("index")
            source = html.escape(f"{table}[{index}]" if table else "code")
        rows.append(f"<tr><td>{source}</td><td>{html.escape(edge['type'])}</td><td>{label(edge.get('to'))}</td>"
                    f"<td>{where}</td><td>{arr}</td><td>{html.escape(edge.get('evidence', ''))}</td></tr>")
    return page("SMB3 level links", "<p>Private output derived from the user's ROM.</p><table>"
                "<tr><th>from</th><th>link</th><th>to</th><th>trigger</th><th>arrival</th><th>evidence</th></tr>"
                + "".join(rows) + "</table>")


def special_page(items: list[dict]) -> str:
    rows = []
    for item in items:
        image = f"<img src='{html.escape(item['image'])}' width=480>" if item.get("image") else ""
        refs = ", ".join(f"{r['table']}[{r['index']}]" for r in item["table_references"]) or "none in any table"
        text = ", ".join(f"{r['file']}:{r['line']}" for r in item["references_in_reference_text"]) or "none"
        rows.append(f"<tr><td><b>{html.escape(str(item['label']))}</b><br>0x{item['prg_offset']:05x}<br>"
                    f"{html.escape(item['reference_file'])}<br>{item['size']} bytes</td>"
                    f"<td>{html.escape(item['category'])}<br>table: {html.escape(refs)}<br>"
                    f"reference text: {html.escape(text)}<br>tilesets tried: {item.get('tileset_candidates')}<br>"
                    f"drawn with: {item.get('built_tileset')}<br>{html.escape(item['tileset_basis'])}</td><td>{image}</td></tr>")
    return page("SMB3 layout blocks no pointer chain reaches",
                "<p>Private output derived from the user's ROM. A map drawn with a tileset that is only a "
                "candidate is a guess about colours and tiles, not a verified view of the block.</p><table>"
                + "".join(rows) + "</table>")


def build(rom_path: Path, output: Path, report_dir: Path, files: dict, *, rgb_profile: Path | None = None,
          require_pinned: str | None = None) -> dict:
    for target in (output, report_dir):
        if target.exists():
            raise FileExistsError(f"Refusing to overwrite: {target}")
    rom = load_rom(rom_path)
    if rom.metadata.rom_sha256 != inventory.ROM_SHA256:
        raise ValueError("Unverified ROM: expected SMB3 US PRG1 / Revision A")
    digest = inventory.reference_digest(files)
    if require_pinned and digest != require_pinned:
        raise ValueError("Reference text does not match the pinned disassembly")
    assembly = refasm.assemble(files)
    check = refasm.compare(assembly, rom.prg)
    if check["mismatched_bytes"] or check["unevaluated_bytes"]:
        raise ValueError(f"Reference does not match this ROM: {check}")
    records = inventory.partition(assembly, rom.prg)
    output.mkdir(parents=True)
    an = Analysis(rom, assembly, records, output / "_inventory", files)

    # 1. nodes: every (block, tileset) the pointer tables reach, with the alternate areas
    nodes: dict[tuple, dict] = {}
    failures = []
    big_q_blocks = set()
    for world_index, (layout, tileset) in enumerate(zip(an.table_words("LevelJctBQ_Layout", 8),
                                                        an.table_bytes("LevelJctBQ_Tileset", 8))):
        target = an.pointers.layout(tileset, layout)
        if target is not None:
            big_q_blocks.add((target, tileset))
    for offset, record in sorted(an.blocks.items()):
        for tileset in record.get("tilesets_used", []):
            try:
                nodes[(offset, tileset)] = analyse_node(an, offset, tileset, sorted(record.get("worlds", [])),
                                                        in_big_q=(offset, tileset) in big_q_blocks)
            except (cpu6502.CpuError, KeyError, IndexError, ValueError) as exc:
                failures.append({"prg_offset": offset, "tileset": tileset, "error": str(exc)})

    # 2. edges
    edges: list[dict] = []
    for entry in an.map_entries:
        offset = entry["layout_prg_offset"]
        edges.append({"type": "map_slot", "from": "world map", "world": entry["world"],
                      "trigger": {"map_row": entry["map_row"], "map_screen": entry["map_screen"],
                                  "map_column": entry["map_column"]},
                      "to": [offset, entry["tileset"]] if offset is not None else None,
                      "layout_address": entry["layout_address"], "object_address": entry["object_address"],
                      "evidence": "decoded"})
        if offset is None:
            edges[-1]["unresolved_reason"] = (
                "pointer $0000: no level in this slot" if not entry["layout_address"] else
                f"pointer ${entry['layout_address']:04X} does not start a layout block under the slot's tileset {entry['tileset']}")
    for key, node in sorted(nodes.items()):
        edges += links_for_node(an, node, big_q_blocks)
        for item in exit_objects(an, key[0]):
            if item["kind"] == "p_switch_door":
                # ObjNorm_PDoor: Level_JctCtl = 3 when the level's pipes do not exit, else 1 (Level_JctInit):
                # either way the alternate area is loaded, not the map
                alt = resolve_alt(an, node)
                mouth = {"x": item["x"], "y": item["y"], "screen": departure_screen(item["x"], item["y"], node["vertical"])}
                world = (node["worlds"] or [1])[0] - 1
                edges.append({"type": "alt_area", "from": list(key), "evidence": "decoded",
                              "to": [alt["prg_offset"], alt["tileset"]] if alt else None,
                              "trigger": {**item, "screen": mouth["screen"], "entry": "p_switch_door",
                                          "width": 1, "tiles": []},
                              "arrival": arrival_for(an, node, 3 if node["header"]["pipe_not_exit"] else 1, mouth, world),
                              "arrival_from_entry": mouth["screen"] in node["junction_starts_by_int"]})
            else:
                edges.append({"type": "exit_to_map", "from": list(key), "to": None, "trigger": item,
                              "evidence": item["evidence"]})

    edges += table_entries(an)

    # 3. blocks that no map slot or header reaches
    built_offsets = {k[0] for k in nodes}
    unreached = classify_unreached(an, built_offsets)
    special = [e for e in unreached if e["category"] in ("reached_by_table", "not_reached")]
    analysed = [analyse_special(an, e) for e in special]

    # 4. output files
    names = {k: f"{n['label']} (ts {k[1]})" for k, n in nodes.items()}
    image_note = "not drawn (no --rgb-profile)"
    if rgb_profile:
        profile = dec.load_profile(rgb_profile)
        an.context.profile = profile
        an.context.output = output
        renderer = level_build.Renderer(an.context, dec.palettes(an.context))
        for item in analysed:
            level = item.pop("_level", None)
            if level is None:
                continue
            try:
                image = renderer.image(level, item["built_tileset"])
            except (KeyError, IndexError) as exc:
                item["image_error"] = str(exc)
                continue
            item["image"] = an.context.save(f"special/{item['prg_offset']:05x}_ts{item['built_tileset']}.png", image)
        image_note = "drawn with the zero seed and the tileset named in each entry"
    for item in analysed:
        item.pop("_level", None)
    json_nodes = []
    for key, node in sorted(nodes.items()):
        public = {k: v for k, v in node.items() if not k.startswith("_") and k != "junction_starts_by_int"}
        public["exit_objects"] = exit_objects(an, key[0])
        public["alt_area"] = resolve_alt(an, node)
        json_nodes.append(public)
    (output / "level_links.json").write_text(json.dumps(
        {"schema": SCHEMA, "nodes": json_nodes, "edges": edges}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (output / "special_blocks.json").write_text(json.dumps(
        {"schema": SCHEMA, "blocks": analysed, "all_unreached": unreached}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    (output / "links.html").write_text(links_page(json_nodes, edges, an.map_entries, names), encoding="utf-8")
    (output / "special_blocks.html").write_text(special_page(analysed), encoding="utf-8")

    types = Counter(e["type"] for e in edges)
    alt_nodes = [e for e in edges if e["type"] == "alt_area"]
    returns = 0
    for e in alt_nodes:
        target = nodes.get(tuple(e["to"])) if e.get("to") else None
        back = resolve_alt(an, target) if target else None
        returns += bool(back and [back["prg_offset"], back["tileset"]] == e["from"])
    terminal = 0
    for e in alt_nodes:
        target = nodes.get(tuple(e["to"])) if e.get("to") else None
        terminal += bool(target and target["header"]["alt_layout"] == 0)
    pipe_edges = [e for e in edges if e["type"] in ("alt_area", "big_question_area", "generic_end_area",
                                                    "big_question_return")]
    routines = {label: {"present": label in assembly.label_offsets,
                        "prg_offset": assembly.label_offsets.get(label), "what": what}
                for label, what in EXIT_ROUTINES}
    report = {
        "schema": SCHEMA, "rom_sha256": rom.metadata.rom_sha256, "reference_text_sha256": digest,
        "tool_git_commit": inventory.tool_commit(),
        "nodes": len(nodes), "node_failures": failures, "edges_by_type": dict(sorted(types.items())),
        "map_slots_unresolved": sum(1 for e in edges if e["type"] == "map_slot" and e["to"] is None),
        "headers_decoded": len(nodes),
        "alt_area_links": len(alt_nodes), "alt_area_links_that_return_to_their_origin": returns,
        "junction_links_with_arrival_by_game_code": sum(1 for e in pipe_edges if e.get("arrival") and "x" in e["arrival"]),
        "junction_links_with_arrival_error": sum(1 for e in pipe_edges if e.get("arrival") and "error" in e["arrival"]),
        "junction_links_using_start_table": sum(1 for e in pipe_edges if "arrival_from_entry" in e),
        "junction_links_whose_screen_has_a_start_entry": sum(1 for e in pipe_edges if e.get("arrival_from_entry")),
        "junction_links_without_start_entry": [
            {"from": e["from"], "type": e["type"], "screen": e["trigger"]["screen"]}
            for e in pipe_edges if "arrival_from_entry" in e and not e["arrival_from_entry"]],
        "alt_links_into_area_with_no_alt_pointer": terminal,
        "junction_links_total": len(pipe_edges),
        "unreached_blocks": Counter(e["category"] for e in unreached),
        "special_blocks": len(analysed),
        "special_blocks_reached_by_table": sum(e["category"] == "reached_by_table" for e in special),
        "special_blocks_not_reached": sum(e["category"] == "not_reached" for e in special),
        "special_blocks_drawn": sum(1 for a in analysed if a.get("image")),
        "special_images": image_note,
        "exit_routines_in_reference": routines,
        "complete_coverage": False,
    }
    report["unreached_blocks"] = dict(sorted(report["unreached_blocks"].items()))
    report_dir.mkdir(parents=True)
    (report_dir / "level_links_report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n",
                                                        encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("output", type=Path, help="New private directory for level_links.json and pages")
    p.add_argument("report", type=Path, help="New private directory for the report")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    p.add_argument("--rgb-profile", type=Path, help="Draw the special blocks (needs a palette profile)")
    a = p.parse_args(argv)
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        report = build(a.rom, a.output, a.report, files, rgb_profile=a.rgb_profile,
                       require_pinned=inventory.REF_TEXT_SHA256)
    except (OSError, ValueError, RuntimeError, KeyError, tarfile.TarError) as exc:
        print(f"level_links: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
