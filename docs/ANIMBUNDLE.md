# animbundle/1 export

`spritemine bundle export` writes captured sprite sequences from a finished unified library as `animbundle/1` folders, the
shared format between SpriteMine and the ScummBucket bridge. The full format rules and a validator live in the bridge repo
(`F:\Dev\SCUMMBUCKET\SOURCE\ScummBucketBridge\docs\ANIMBUNDLE.md`); this page says what SpriteMine writes.

```powershell
Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main'
.\.venv\Scripts\python.exe -m spritemine bundle export `
  --library 'F:\Dev\ROMMAGE\OUTPUT\SMB3\Library-20261218-010043' `
  --entry CHEEPCHEEPHOPPER --out 'F:\Dev\ROMMAGE\OUTPUT\Bridge\cheep'
```

Expected: one folder per captured sequence (`sprite_object_100_CHEEPCHEEPHOPPER.seq0` and so on), each with `bundle.json`
and `frames/`. Exit code 2 and a message on a missing entry, a library whose files no longer match `catalog.json`, or a sprite
with no captured sequence. No emulator runs and the library is only read.

What it does and does not claim:

- Source is `sprites/catalogue.json` (hash-checked through the catalog) and the sprite sheet. Each sequence in a record's
  `animations` list becomes one bundle, with the exact game-frame holds (`ticks`, 60.0988 per second as 600988/10000).
- Frames are cut with each pose's `sheet_rect` and placed on one equal-size canvas by `sprite_capture.animation_frames`, the
  routine behind SpriteMine's own GIF/APNG, anchored bottom-centre or top-centre as SpriteMine decided for that object.
  On the real library the first 19 frames of the Cheep-Cheep Hopper bundle matched SpriteMine's own APNG pixel for pixel.
- Label is `captured`. A sequence is a stretch of play that may start or end mid-cycle; `playback.loop.enabled` is false and
  `verified` false. Movement across the screen is not reproduced.
- The longer "reel" in SpriteMine's own APNG (which also includes poses seen once) is not exported; only the sheet-pose sequences are.
- Bundles from a real ROM contain game art: keep them under `F:\Dev\ROMMAGE\OUTPUT`, never in git.

## Whole library: `bundle export-all` and `bundle build`

```powershell
Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main'
# From a finished library: every sprite that has captured sequences
.\.venv\Scripts\python.exe -m spritemine bundle export-all `
  --library 'F:\Dev\ROMMAGE\OUTPUT\SMB3\Library-20261218-010043' --out 'F:\Dev\ROMMAGE\OUTPUT\Bridge\all\bundles'

# From the ROM ZIP: reuse a matching library or build one, then export everything
.\.venv\Scripts\python.exe -m spritemine bundle build --rom 'F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip' `
  --cache 'F:\Dev\ROMMAGE\OUTPUT\Bridge\cache' --search 'F:\Dev\ROMMAGE\OUTPUT\SMB3' --out 'F:\Dev\ROMMAGE\OUTPUT\Bridge\smb3'
```

- `export-all` writes `export_summary.json` next to the bundles: `exported`, `skipped` (no captured sequence) and `failed`
  (with reasons). Exit 1 if any entry failed. Cancel is checked between entries, so no half bundle is left.
- `build` prints `PROGRESS<TAB>fraction<TAB>message` lines. It looks for a finished library for the ROM's hash (`--library`,
  then children of each `--search` folder, then the cache). If there is none it runs `library build` with
  `--skip links graphics panoramas audio` (levels and sprites only, about 15 minutes) in a private staging folder and
  publishes into the cache only when it finished. The sprite-stage bar is an estimate: 392 runs is what the verified
  SMB3 build made. Output goes to `<out>.partial` and is renamed to `<out>` on success; `<out>` must not exist.
- Cancel: create the `--cancel-file` (the bridge does this from its Cancel command) or press Ctrl+C. The whole build
  process tree is killed (Windows Job Object), staging is removed, exit code 3. Exit 2 is an error, with a message.
- `--parts` chooses what is exported (default for `build`: `sprites maps terrain audio`; `export-all` default: `sprites`):
  `maps` (8 overworld renders, APNG variants where animated), `terrain` (222 decoded level terrain pictures; the `_objects.png` overlays are
  not exported, see below) and `panoramas` (201 enemy GIFs; opt-in because it needs the 25 minute panorama stage and every distinct frame
  becomes a full-size PNG). Picture bundles use a millisecond timebase (1000/1), anchor top-left, keep the library label
  (`rendered`, `decoded`, `composed`), and are not scrollable rooms. Identical frames share one file. Maps and terrain come
  from stages a sprite build already runs, so they add no build time.
- Terrain `_objects.png` overlays are debug marker images, not game art: RGB with no alpha, the same size as the terrain
  picture, and they differ from it only by small red boxes with a hex object label (about 0.14 percent of pixels in W101L;
  207 of the 222 terrain entries have one). They are intentionally not exported. Enemies and objects as drawn art are in the
  `panoramas` part. Checked by pixel difference for one level and the counts in the 20261222 library, not by reading the code
  that draws the boxes.
- `audio` writes one `soundbundle/1` folder per WAV: `sound.json` (id, name, label `captured`, provenance with the ROM hash,
  the WAV's SHA-256, seconds, tags, and the loop record copied from `loops.json` as data) and `audio.wav`. The WAV is a
  render of the original sound engine through an emulator, not decoded music data. It needs the audio stage (about 35 s,
  Game Music Emu discovered automatically).
- Not verified here: the real sprite-only build on the PC. The automated tests use synthetic libraries and a stubbed build.

## What `bundle build` makes from the ROM

`spritemine bundle build --rom FILE --cache DIR --out DIR` recognises Super Mario Bros. ([SMB1.md](SMB1.md)), Tetris (Tengen) ([TENGEN.md](TENGEN.md)) and
Super Mario Bros. 3. For Super Mario Bros. 3, when `sprites` and `terrain` are both among the parts (the default), it also:

- splits the captured stretches into named sequences and exports sprites that have none as stills;
- records every level's enemies and makes the rooms with composed enemy loops ([ENEMY_LOOPS.md](ENEMY_LOOPS.md));
- makes the rooms with animated terrain ([TERRAIN_ANIMATION.md](TERRAIN_ANIMATION.md)).

These need the build's intermediate files, so they are made in the same run and kept in `extras` beside the cached library. Levels that a step
could not make are listed under `left_out` in `export_summary.json`. Panoramas stay opt-in (`--parts ... panoramas`).
