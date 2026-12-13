# SMB3 level reconstruction

Headless tools that rebuild SMB3 US PRG1 level maps from the ROM and measure them against
captured frames. Outputs contain game data and stay private.

## Method

The level format is a command stream whose meaning is spread over per-tileset generator code.
Instead of re-implementing those generators, `spritemine.level_build` runs the game's own
`LevelLoad_ByTileset` routine from the ROM on a small 6502 and MMC3 core (`spritemine.cpu6502`)
and reads tile memory back. The pinned
[Southbird disassembly](https://github.com/captainsouthbird/smb3/tree/09b1bd81a788de8ceec664a34094e84ddb463117)
is read at run time only to find addresses, after every byte is checked against the ROM.

- Only terrain and static blocks are drawn. Enemies and items come from the decoded object lists
  and are shown as numbered boxes on a second image (horizontal maps only). They are not sprites.
- Some cells depend on the game's random number generator. Each level is run with three seeds, and
  cells that differ are listed in the level's JSON as `random_cell_positions`. The image shows the
  zero-seed result.
- One level, `W507_LowerL`, uses a generator with a bad branch in the shipped game that runs into a
  `BRK`. The core resumes two bytes later with registers unchanged, which assumes the game's
  interrupt handler has no other effect on the load. This is not verified against an emulator.
- Level background colours and pattern pages come from values the loader leaves in memory.

## Run

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$fixture = "F:\Dev\ROMMAGE\FIXTURE\SMB3"
python -m spritemine.level_build "F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip" "F:\Dev\ROMMAGE\OUTPUT\SMB3\Levels-$stamp" "F:\Dev\ROMMAGE\REPORTS\SMB3\Levels-$stamp" --fetch-reference --rgb-profile "$fixture\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin" --native-frames "$fixture\GraphicsValidation" "$fixture\MesenCE" "$fixture\RuntimeInvestigation"
```

It needs the package installed (`python -m pip install -e .`), downloads the disassembly into
memory, and takes a few minutes, mostly for matching frames. Open `index.html` in the new output
folder to browse the maps. The report folder holds `levels.json` and `skipped.json`.

To count the maps in the inventory, add `--levels-report <report folder>\levels.json` to the
`spritemine.inventory` command in [INVENTORY.md](INVENTORY.md).

To check World 1-1 terrain against the accepted M1 stage recipe:

```powershell
python F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main\tools\m4_levels\compare_panorama.py <stage folder>\recipe.json <output folder>\levels\world1\W101L_<offset>_ts1.json
```

## Measured result, 2026-12-13

| Measure | Result |
| --- | --- |
| Level layout blocks in the ROM | 372 |
| Blocks reached from ROM pointer tables | 221, all built |
| Maps built (one block is used with two tilesets) | 222, of which 4 vertical and 9 with random cells |
| Blocks not attempted | 151: 102 empty placeholders, 9 copies of built blocks, 40 others |
| World 1-1 captured frames matched | 60 of 61 unique; one does not show this level |
| Frame pixels, sprite rectangles excluded, screen columns 8 to 239 | 2,657,280 / 2,657,280 equal |
| Same, columns 8 to 255 | 2,838,762 / 2,841,600 equal |
| Part of World 1-1 those frames cover | 330 of 2,816 pixels of width, bottom of the level only |
| Accepted M1 panorama, static terrain layer | 4,752 / 4,752 cells have the same tile |

All 2,838 differing pixels are in the rightmost 16 screen columns. The likely cause is the NES
updating palette attributes late while scrolling; that has not been confirmed. The panorama is
itself a composed artifact, so it is a consistency check and not a second native source. Its enemy
placement and movement are authored and were not compared.

## Not verified or not covered

- Only World 1-1 has been compared with emulator frames, and only a small part of it. All other
  maps, including every tileset other than Plains and all vertical maps, were only looked over by
  eye on contact sheets (a sample per tileset, first screens).
- Object placement has not been compared with gameplay.
- Among the 40 other blocks are hammer brother arenas, two-player arenas and bonus layouts, which
  are loaded by paths this tool does not follow yet. The rest are mostly labelled unused.
- Animated background frames other than the four used for matching, sprites, and map changes made
  during play (broken blocks, opened doors, switches) are not reconstructed.
