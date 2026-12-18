# SMB3 PRG1 overworld maps

The blocked output was the unified world-map library. Capturing maps or importing prepared packages requires external game-specific inputs. The existing inventory decoded static layouts, so the smallest experiment was to promote its metatile renderer to a hash-gated ROM-only catalogue stage and decode the map animation bank and timing tables.

## Proven locally

- Source reference is captainsouthbird/smb3 commit `09b1bd81a788de8ceec664a34094e84ddb463117`. `refasm.compare` matched all 245,383 emitted PRG bytes, with zero mismatches or unevaluated bytes. The other 16,761 PRG bytes were unwritten by the assembler. The layout, palette and animation table offsets were resolved from that reference and are gated by the verified ROM SHA-256.
- Layout sizes are 1, 2, 3, 2, 2, 3, 2 and 4 screens respectively for Worlds 1–8. Each is 16×9 metatiles per screen, terminated by $FF. All eight layout grids and frame-zero rendered RGB pixels matched the previous ROM inventory with the same supplied RGB profile.
- World 1 layout and all four animation PNGs matched the existing private package pixel-for-pixel using that same profile.
- `Map_DoAnimations` selects four CHR banks and times them with the per-world clock. It skips animation for World 5, selects two frames according to World 3's bridge state, and stays on bank zero when the player is on World 8's fourth screen. The renderer exports separate World 3 bridge-state variants and whole-map World 8 normal/final-camera variants. Delays are the ROM counter plus one tick, rounded to milliseconds for APNG.
- ROM-only `library assemble` generated eight decoded layouts and ten rendered variants. All 170 files (including the existing CHR entries) verified with zero problems. The original ROM ZIP hash was unchanged.

## Reproduction

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
python -m spritemine.cli library assemble --rom 'F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip' --out F:\Dev\ROMMAGE\OUTPUT\SMB3\ROMWorldMaps-20261218
python -m spritemine.cli library verify F:\Dev\ROMMAGE\OUTPUT\SMB3\ROMWorldMaps-20261218
```

For exact RGB comparison, use `--rgb-profile` with the optional 192-byte display profile and `--map-source` with a validation package. Layout JSON is labelled `decoded`. PNG and APNG artwork is labelled `rendered`, and the profile hash and reference commit are recorded. Imports keep separate catalogue IDs and provenance.

## Hypotheses and unresolved scope

The standalone map renderer's default RGB profile is a display approximation, since the ROM supplies NES color indices. A full unified build now obtains the validated RGB profile from its installed emulator. The measured profile reproduced the prior map pixels exactly. Native screenshot pixel comparison and animation timing capture for Worlds 2–8 remain outstanding. The variants represent the original background tile data and bank rules. Runtime state changes such as cleared levels, locks, moving enemies, Mario and HUD sprites are not yet reconstructed. The full unified build automatically generates its legacy graphics capture, as documented in [UNIFIED_LIBRARY.md](UNIFIED_LIBRARY.md).
