# SMB3 sprite capture

`tools/m4_sprites/sprite_run.py` builds a private library of SMB3 sprites by running the game in
headless MesenCE and rebuilding what it draws from the ROM's own tiles.

## What a run does

- Every built level map is loaded with its own object list (the loading method is described in
  [LEVELS.md](LEVELS.md)) and the camera is dragged across it, so its enemies and items appear.
- World 1-1 and World 3-1 are also played by script with each of Mario's seven suits.
- Every frame it records sprite memory, palettes, the game's sprite bank numbers, the
  split-screen mode, and which object slot or game routine wrote each hardware sprite.
- Auto-scroll is switched off in the game's own scroll setting so the camera sweep reaches objects in
  airships and similar levels.
- **Staged runs** put one object type on World 1-1's first screen through an object list in spare RAM
  and let the game's own spawn and draw code run. They show what an object draws, not where the game
  places it. This captured Hammer Bro and the ceiling Podoboo, which never spawned in the sweeps.
- **Forced states.** For 23 enemy types, copies were put into shelled, kicked, killed, squashed and
  poof-death object states after they spawn. This did not work as a source of poses: forcing the
  state does not set the matching animation frame, so the game drew leftover or foreign pieces (a
  Goomba as a Bullet Bill shape, a second figure beside a Bro, a Bob-omb as an orange burst).
  Poses seen only after a forced state are therefore not shown (32 poses); a pose that was also
  seen in play stays, and its `object_states_forced` shows the forced sightings.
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
- **Seen once or twice and never compared with the screen.** These are most often an object
  caught half drawn between two poses (Bowser's sixth pose was one). They are counted
  (`poses_not_shown`, 3,530) and not shown. This can also hide a real but very rare pose.
- **Score popups.** Several popups share one routine and overlap, so one popup per pose cannot be
  separated. The `Score_` routines are not shown (87 poses).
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

## Measured result, 2026-12-15 (every-frame build)

| Measure | Result |
| --- | --- |
| Emulator runs | 291, none failed |
| Frames recorded / checked against the screen | 563,330 / 23,580 |
| Rebuilt sprite pixels equal to the screen | 7,936,477 / 7,936,477 |
| Object ids placed in built level maps | 147 |
| Of those, captured | 110 |
| Ids captured that no list places (spawned during play) | 16 |
| Mario suits captured | 7 of 7, on land and in water |
| Poses shown | 2,069 (3,530 single sightings, 32 forced-only poses and 87 score-popup poses not shown) |
| Poses set apart because another object's tiles were loaded | 2 |
| Partial poses left out by the rare-piece rule | 21 |
| Listed poses seen on a compared frame | 1,062 (none with a wrong pixel) |
| Owners with an exported animation (GIF and APNG) | 138 |
| CHR tiles used by a captured sprite | in `sprites.json` (of 8,192; the total includes background tiles) |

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

- 37 placed object ids were not captured (list in the report's `sprites.json`). The cannon-fire
  ids (BC to D0) are handled by the game's separate cannon-fire arrays, never an object slot
  (read from the disassembly, and no run showed one in a slot). Others (07, 08, 25, 2E, 65, 66,
  AB) ran in a slot in some run but wrote no sprites; B4, B5, B6, B8, BA, BB, D3 to D6 never
  occupied a slot. Whether each draws nothing of its own is not verified.
- Stomped, kicked, killed and squashed poses exist only where they happened in play; forced ones
  are not shown (see above).
- Objects whose poses come from disjoint 4 KiB CHR regions are split into numbered tile sets: the
  same object id drawn from different tiles in different levels. The green and black Cheep fish are
  one id ($77, named Spike Cheep in the disassembly), not two objects.
  Mario's climbing, sliding, shoe, statue and death poses are not scripted, or not confirmed.
- The pose count is inflated by objects with moving parts, such as Chain Chomp's chain or rotating
  hazards, where each relative position is a separate pose.
- World map sprites are only those the runs happened to pass.
- Animations are **captured sequences**: consecutive frames of one object slot (or routine) in one
  run, with the number of game frames each pose stayed (60.0988 frames per second). They are not
  the game's own animation tables and may start or end mid-cycle. Sequences with a forced state
  are marked and ranked last. Frames are anchored bottom-centre only, so objects that move their
  hitbox relative to their art may jitter. GIF delays are rounded to centiseconds.
- Staged runs and forced states show what the game draws, not natural play.

## Exports

`animations/<owner>.gif` and `.png` (APNG, exact millisecond timing, transparent) hold the best
captured sequence per owner. `catalogue.json` gives, per owner, up to three sequences (`animations`:
pose index, game frames, object state, forced or not) and, per pose, `sheet_rect`: the
`[x, y, width, height]` of the pose on the owner's sheet PNG, and `sheet_rect` of its mirrored
facing is in the sheet layout order (first facing row, second facing row).
