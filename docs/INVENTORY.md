# SMB3 PRG1 asset inventory (M4 work package 2, plus full-ROM discovery)

`spritemine.inventory` is a headless tool that accounts for every byte of the verified ROM, sorts
the blocks into classes and groups, exports what it can, and writes a measured coverage report.
**It does not provide complete coverage**, and the report says so (`complete_coverage: false`).

## Run it (PowerShell)

```powershell
Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main'
$env:PYTHONPATH = 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main\src'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
python -m spritemine.inventory `
  'F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip' `
  "F:\Dev\ROMMAGE\OUTPUT\SMB3\Inventory-$stamp" `
  "F:\Dev\ROMMAGE\REPORTS\SMB3\Inventory-$stamp" `
  --fetch-reference `
  --rgb-profile 'F:\Dev\ROMMAGE\FIXTURE\SMB3\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin' `
  --palette-capture 'F:\Dev\ROMMAGE\OUTPUT\SMB3\World11M1\World11_Frame450840_Graphics.zip'
```

Expected: the summary table is printed in a few seconds after the download. Both output folders must
not exist. `--rgb-profile` and `--palette-capture` are optional. Instead of `--fetch-reference`, pass
`--reference-dir <folder holding smb3.asm>` for a local copy of the pinned disassembly. Pillow is required.

Outputs (private; never commit or upload):

- `OUTPUT\...\inventory.json`: one record per block with bank, offsets, size, SHA-256, class, group,
  status (`raw`, `decoded`, `rendered`), classification confidence, verification and what is not decoded.
- `OUTPUT\...\raw`, `chr`, `palettes`, `metatiles`, `maps`, `levels`, `sprites`, `audio`, `screens`.
- `REPORTS\...\coverage.json` and `coverage.md`: the measured numbers, checks and gaps.

## Method

1. **Locations.** The [pinned Southbird disassembly](https://github.com/captainsouthbird/smb3/tree/09b1bd81a788de8ceec664a34094e84ddb463117)
   is read at run time (not stored in this repository). A small original assembler
   (`spritemine.refasm`) computes where every statement lands, and each predicted byte is compared with
   the user's ROM. The run stops on any mismatch. The loaded text is pinned by SHA-256, and it is parsed
   as data (no `eval`).
2. **Meanings.** Classes come from the reference's file names (`reference-file`), explicit label names
   (`reference-label`) or words inside label names (`keyword`, a guess). Anything else is
   `unclassified`. Byte verification proves where a block is, **not** that its name is right.
3. **Decoding.** Game bytes are always read from the ROM. Decoded: CHR 2bpp, palette sets, metatile
   layouts, world map layouts, map level tables, 9-byte level headers, object lists, object pattern
   selects, DPCM samples, music segment headers, PPU update streams.

## Measured result, 2026-12-13

| Measure | Result |
| --- | --- |
| ROM bytes accounted to a record | 393,232 / 393,232 |
| PRG bytes verified against the reference | 245,383 matched, 0 mismatched; the other 16,761 are `$FF` fill |
| PRG data bytes (not code, not fill) with a specific class | 113,839 / 127,052 (89.60%) |
| of those data bytes, classed only by a keyword guess | 18,911 (14.88% of data) |
| PRG data bytes parsed by a decoder | 80,128 / 127,052 (63.07%) with `--levels-report`; 39,579 (31.15%) without |
| CHR 1 KiB pages exported | 128 / 128 |
| CHR pages with a known user | 82 / 128 |
| Palette sets / tileset metatile layouts | 16 / 16 and 12 / 12 rendered |
| World maps (8 worlds and warp zone, 20 screens) | 9 / 9 rendered |
| Level layout blocks | 372 headers decoded, 221 reached from ROM pointer tables, 221 built as terrain maps ([LEVELS.md](LEVELS.md)) |
| Level object lists | 263 / 263 decoded, 2,077 placements |
| Object ids | 191 listed, 135 linked to a CHR page, 0 metasprites |
| DPCM sample table entries | 16 rendered to WAV, not listened to |
| Screen update blocks | 74 / 96 parsed, 0 composed |

"Level layout blocks" counts copies separately and includes empty and unused placeholders, so it is
not the number of playable levels.

## Checks and their limits

- Map level pointers land on a level block start for 320 of 321 entries. One World 3 entry does not
  and is left unresolved. Map object pointers: 299 of 299. Music segment header pointers: 72 of 72.
- Decoded World 1-1 palettes equal the frame 450840 palette RAM capture for all 28 stored entries
  (the other 4 are PPU mirrors). This covers one tileset and one frame.
- The World 1 map render is pixel-identical to frame 0 of the existing accepted map package. Both are
  ROM-derived from the same reference, so this is consistency, **not** an emulator comparison.
- No map, metatile sheet or palette render has been compared with an emulator screenshot.

## Not covered

Level blocks that no pointer table reaches ([LEVELS.md](LEVELS.md)), metasprites and
animation frames, composed title, ending, bonus and status screens, the text character map, music
and effect sequence formats, map sprites and animated map frames, and parameters written as immediate
operands in program code. Audio renders come from `spritemine.audio_catalog`, which needs GME.

## Research gate answers

1. **Blocked output:** there was no list of what the ROM holds, so M4 packages 3 to 7 had no denominators.
2. **Simplest alternative:** hand-written offset tables or emulator captures. Neither covers the whole ROM.
3. **Smallest experiment and stop:** re-size the reference and compare with the ROM. Stop at zero
   mismatches, or report the mismatches and classify only what matched. It reached zero.
4. **Visible improvement:** colored sheets for every tileset, all nine world maps, palette swatches,
   DPCM WAVs and a browsable private folder. The browser library does not yet import it.
