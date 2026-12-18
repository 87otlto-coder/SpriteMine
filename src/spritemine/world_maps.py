"""SMB3 PRG1 overworld background decoder; only the verified ROM supplies game data."""
from __future__ import annotations

import colorsys
import hashlib
import io
import json
from pathlib import Path

from PIL import Image

from . import inventory, inventory_decode as dec


# Labels from the pinned, byte-compared Southbird reference. PRG offsets exclude iNES header.
LAYOUTS = (0x185AA, 0x1863B, 0x1875C, 0x1890D, 0x18A2E, 0x18B4F, 0x18D00, 0x18E21, 0x19062)
METATILES = 0x18000
PALETTE_ROWS = 0x1841D
PALETTE_SETS = 0x377D2
ANIMATION_SPEEDS = 0x17C01
ANIMATION_BANKS = 0x17C25
NTSC_HZ = 60.0988


def approximate_profile() -> list[tuple[int, int, int]]:
    """A deterministic RGB approximation of the NES color wheel for ROM-only previews.

    The NES stores color indices, so a measured device RGB profile is optional.
    """
    result = []
    for level in range(4):
        for hue in range(16):
            if hue >= 14 or (hue == 13 and level < 2):
                rgb = (0, 0, 0)
            elif hue in (0, 13):
                gray = (84, 150, 236, 255)[level] if hue == 0 else (0, 0, 32, 104)[level]
                rgb = (gray, gray, gray)
            else:
                # Phase and intensity are display approximations, not ROM values.
                angle = (240 + (hue - 1) * 30) % 360 / 360
                rgb = tuple(round(x * 255) for x in colorsys.hsv_to_rgb(
                    angle, (0.94, 0.96, 0.65, 0.32)[level], (0.55, 0.79, 1.0, 1.0)[level]))
            result.append(rgb)
    return result


def decode_map(prg: bytes, world: int) -> dict:
    if not 1 <= world <= 8:
        raise ValueError("Expected a world from 1 through 8")
    start, end = LAYOUTS[world - 1:world + 1]
    data = prg[start:end]
    if not data or data[-1] != 0xFF or 0xFF in data[:-1] or (len(data) - 1) % 144:
        raise ValueError(f"Invalid world {world} map layout")
    screens = (len(data) - 1) // 144
    grid = [[data[screen * 144 + y * 16 + x] for screen in range(screens) for x in range(16)]
            for y in range(9)]
    palette_row = prg[PALETTE_ROWS + world - 1]
    pointer = int.from_bytes(prg[PALETTE_SETS:PALETTE_SETS + 2], "little")
    palette_start = 27 * 8192 + pointer - 0xA000 + 16 * palette_row
    palette = list(prg[palette_start:palette_start + 16])
    banks = [(b, b + 1, 0x16, 0x17) for b in prg[ANIMATION_BANKS:ANIMATION_BANKS + 4]]
    ticks = [n + 1 for n in prg[ANIMATION_SPEEDS + 4 * (world - 1):ANIMATION_SPEEDS + 4 * world]]
    # Map_DoAnimations uses one global bank choice selected by the player/bridge state.
    variants = {"default": [0, 1, 2, 3]}
    if world == 3:
        variants = {"bridges-down": [0, 1], "bridges-up": [2, 3]}
    elif world == 5:
        variants = {"default": [0]}
    elif world == 8:
        variants["final-camera"] = [0]
    return {"world": world, "screens": screens, "metatile_ids": grid, "palette_row": palette_row,
            "palette_indices": palette, "animation_banks": banks, "ticks_per_state": ticks,
            "variants": variants, "prg_offsets": {"layout": start, "metatiles": METATILES,
            "palette": palette_start, "animation_speeds": ANIMATION_SPEEDS + 4 * (world - 1),
            "animation_banks": ANIMATION_BANKS}}


def render_map(rom, layout: dict, state: int, profile):
    tiles = rom.prg[METATILES:METATILES + 1024]
    return dec.tile_sheet(rom.chr, layout["animation_banks"][state], tiles,
                          [tile for row in layout["metatile_ids"] for tile in row],
                          layout["screens"] * 16, layout["palette_indices"], profile)


def ingest_world1_exports(builder, images, durations, provenance, tags):
    """Keep the historical map package IDs and formats available from ROM frames."""
    def add(name, frames, format_name, animated=False):
        ident = 'map:' + name
        if ident in builder.ids:
            return
        buf = io.BytesIO()
        options = {'save_all': True, 'append_images': frames[1:], 'duration': durations, 'loop': 0} if animated else {}
        frames[0].save(buf, format=format_name, **options)
        file = builder.write(buf.getvalue(), 'graphics/map/' + name)
        title = {'world1_4x.gif': 'World 1 — animated map (4×)',
                 'world1_native.apng': 'World 1 — animated map (native)'}.get(name, name.replace('_', ' '))
        builder.add(ident, 'graphics', 'animation' if animated else 'graphic', title, 'rendered', [file],
                    tags=tags, provenance={**provenance, 'format': format_name},
                    meta={'world': 1, 'frames': len(frames), 'dimensions': list(frames[0].size)})

    for i, image in enumerate(images):
        add(f'world1_frame_{i:02}.png', [image], 'PNG')
    add('world1_native.apng', images, 'PNG', True)
    scaled = [image.resize((image.width*4, image.height*4), Image.Resampling.NEAREST) for image in images]
    add('world1_4x.gif', scaled, 'GIF', True)


def ingest(builder, rom, rgb_profile: Path | None = None) -> dict:
    if rom.metadata.rom_sha256 != inventory.ROM_SHA256:
        raise ValueError("World map decoding requires verified SMB3 USA PRG1")
    profile = dec.load_profile(rgb_profile) if rgb_profile else approximate_profile()
    profile_source = "supplied RGB24 profile" if rgb_profile else "built-in approximate NES RGB wheel"
    profile_hash = hashlib.sha256(bytes(channel for color in profile for channel in color)).hexdigest()
    n = 0
    for world in range(1, 9):
        layout = decode_map(rom.prg, world)
        prefix = f"graphics/maps/rom/world{world}"
        tags = ["map", f"world {world}", "rom direct"]
        provenance = {"stage": "graphics-library", "source_file": "ROM PRG/CHR",
                      "decoder": "world-map-prg1-1", "reference_commit": inventory.REF_COMMIT,
                      "prg_offsets": layout["prg_offsets"]}
        data = builder.write(json.dumps(layout, indent=2).encode("utf-8"), prefix + "/layout.json")
        builder.add(f"map:rom:world{world}:layout", "graphics", "map-layout", f"World {world} layout", "decoded",
                    [data], tags=tags, provenance=provenance, meta={"world": world, "screens": layout["screens"]})
        for variant, states in layout["variants"].items():
            images = [render_map(rom, layout, state, profile) for state in states]
            durations = [round(layout["ticks_per_state"][state] * 1000 / NTSC_HZ) for state in states]
            buf = io.BytesIO()
            images[0].save(buf, format="PNG")
            files = [builder.write(buf.getvalue(), f"{prefix}/{variant}.png")]
            if len(images) > 1:
                buf = io.BytesIO()
                images[0].save(buf, format="PNG", save_all=True, append_images=images[1:], duration=durations, loop=0)
                files.append(builder.write(buf.getvalue(), f"{prefix}/{variant}.apng"))
            render_provenance = {**provenance, "palette_profile": profile_source, "palette_sha256": profile_hash,
                                 "animation_variant": variant, "layers": "background only"}
            builder.add(f"map:rom:world{world}:{variant}", "graphics", "animation" if len(images) > 1 else "graphic",
                        f"World {world} {variant} background", "rendered", files, tags=tags,
                        provenance=render_provenance,
                        meta={"world": world, "frames": len(images), "dimensions": list(images[0].size)})
            if world == 1:
                ingest_world1_exports(builder, images, durations, render_provenance, tags)
            n += 1
    return {"stage": "rom-world-maps", "worlds": 8, "rendered_variants": n, "palette_profile": profile_source}
