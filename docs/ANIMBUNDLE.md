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
