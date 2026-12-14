# SMB3 sprite capture

`tools/m4_sprites/sprite_run.py` builds a private library of SMB3 sprites by running the game in
headless MesenCE and rebuilding what it draws from the ROM's own tiles.

## What a run does

- Every built level map is loaded with its own object list (the loading method is described in
  [LEVELS.md](LEVELS.md)) and the camera is dragged across it, so its enemies and items appear.
- World 1-1 and World 3-1 are also played by script with each of Mario's seven suits.
- Every third frame it records sprite memory, palettes, the game's sprite bank numbers, the
  split-screen mode, and which object slot or game routine wrote each hardware sprite.
- Each sprite is rebuilt from CHR ROM tiles. On sampled frames the rebuilt pixels are compared
  with the emulator's screen.
- Sprites written by one object in one frame form a **pose**. Poses that look the same are stored
  once.

## Frames that are left out or set apart

The game often shows less than an object's art. These frames are not listed as poses of it:

- **Partly off screen.** The game does not draw the hidden columns or rows and flags the object
  (`Objects_SprHVis`, `Objects_SprVVis`). Poses at the screen edges are skipped too.
- **Sprites written over.** A later effect, such as a smoke puff, reused one of the object's
  entries in sprite memory.
- **Rare pieces of a common pose.** Some gaps are not flagged (draw routines that run past the end
  of sprite memory, or drop rows above the screen). A pose whose sprites all sit inside a larger
  pose seen at least ten times as often is left out. This is a heuristic: it could drop a real
  but rare small pose.
- **Another object's tiles loaded.** Two objects in one screen can need different tile banks, and
  one of them then shows the other's tiles. These are listed separately, last, as unidentified
  shapes (`wrong_bank` in `catalogue.json`).

Sheets draw every pose of an object in its usual colours when the pose was seen in them, because
levels give the same enemy different palettes. All captured colour versions are in
`catalogue.json`. Mirrored poses share a column, with each facing in its own row.

Labels: arrangement and palette are `captured`, tile bytes are `raw` CHR ROM offsets. A pose is
what the game drew for one owner in one frame. It is **not** claimed to be a complete character,
an animation frame in order, or a full set of an enemy's states.

## Run it

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
$env:PYTHONPATH = "F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main\src"
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$fixture = "F:\Dev\ROMMAGE\FIXTURE\SMB3"
$mesen = (Get-ChildItem "$fixture\EmulatorRuntime\*\Mesen.exe" | Select-Object -First 1).FullName
python tools\m4_sprites\sprite_run.py "F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip" <level_build output folder>\levels "F:\Dev\ROMMAGE\FIXTURE\SMB3\SpriteCaptures\$stamp" "F:\Dev\ROMMAGE\OUTPUT\SMB3\Sprites-$stamp" "F:\Dev\ROMMAGE\REPORTS\SMB3\Sprites-$stamp" --mesen $mesen --rgb-profile "$fixture\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin" --fetch-reference
```

Open `index.html` in the output folder to browse the sheets; `catalogue.json` lists every pose
with its CHR offsets, colours and the run and frame where it was first seen. `--only W101L player`
limits the run. All outputs are game data and stay private.

## Measured result, 2026-12-14

| Measure | Result |
| --- | --- |
| Emulator runs | 262, none failed |
| Frames recorded / checked against the screen | 183,889 / 23,090 |
| Rebuilt sprite pixels equal to the screen | 7,539,249 / 7,539,249 |
| Object ids placed in built level maps | 147 |
| Of those, captured | 98 |
| Ids captured that no list places (spawned during play) | 14 |
| Mario suits captured | 7 of 7, on land and in water |
| Distinct poses | 3,283 |
| Poses set apart because another object's tiles were loaded | 3 |
| Partial poses left out by the rare-piece rule | 9 |
| Listed poses seen on a compared frame | 1,094 (none with a wrong pixel) |
| CHR tiles used by a captured sprite | 1,666 of 8,192 (the total includes background tiles) |

The pixel check covers the front-most sprite pixels only. Sprites behind the background and,
in split-screen levels, lines from 161 down are not compared. Poses never seen on a compared
frame rest on the same rebuilding method but were not individually checked
(`screen_pixels_checked` is 0 for them in `catalogue.json`).

A pixel match shows that a pose is what the screen showed. It does not show that the pose is
complete or meant to look that way; the rules above are what guard against that.

## Looked into

- The upside-down red Goomba is a Goomba knocked away by an ice block.
- The fourth Rocky Wrench pose is it holding its wrench up, not a misalignment.
- The blue Boomerang Bro was the coin ship level's sprite palette; the other levels draw it green.
- One Green Cheep pose is a spiky black fish (seen in a World 7 water level). It matches the
  screen; what the game calls it has not been verified.

## Not covered

- 49 placed object ids were not captured. Many are cannon fire, event and controller entries,
  which may draw nothing of their own (not verified); the list, which also includes Hammer Bro,
  some platforms and fire jets, is in the report's `sprites.json`.
- Only states that happen by themselves are seen. Stomped, kicked, dying and most hit states of
  enemies are not triggered. Mario's climbing, sliding, shoe, statue and death poses are not
  scripted, or not confirmed to have been reached.
- The pose count is inflated by objects with moving parts, such as Chain Chomp's chain or rotating
  hazards, where each relative position is a separate pose.
- World map sprites are only those the runs happened to pass.
- Animation order and timing are not exported yet.
