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
- **Played scenes.** For 23 enemy types, four copies are staged in World 1-1 and Mario plays against
  them four ways (small Mario stomping, fire Mario shooting, raccoon Mario with the tail, big Mario
  with a star). Reactive keys in the harness (`auto` jumps when an object is 12 to 48 pixels ahead,
  `firing` taps B, `star` keeps the star timer full) only press buttons or fill the star counter;
  the game's own code then moves each object into stomped, shelled, kicked or killed states. No
  object state is written by the harness. (An earlier attempt that wrote the state directly drew
  leftover pieces and was dropped.)
- **Mario scenes.** Each of the seven suits climbs a staged vine and slides down the first slope of
  World 1-2 (Mario is put at a start position next to it; position only). Small Mario walks into a
  Goomba (death) and Tanooki Mario crouches and presses B (statue).
- **Mario's frame numbers.** Every frame the harness logs `Player_Frame`. Each Mario pose lists the
  values seen with it (`mario_frames` in `catalogue.json`) and the names the reference gives that
  value (`PF_STATUE` is $1E, `PF_CLIMB_SMALL` $4A, `PF_SLIDE_SMALL` $33, `PF_DIE` $4B). The game reuses
  numbers across suits and many are offsets from a `_BASE` name, so names are candidates.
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
  (`poses_not_shown`) and not shown. This can also hide a real but very rare pose.
- **Score popups.** Several popups share one routine and overlap, so one popup per pose cannot be
  separated. The `Score_` routines are not shown (87 poses).
- **Another object's tiles loaded.** Two objects in one screen can need different tile banks, and
  one of them then shows the other's tiles. These shapes belong to no object and are not in the
  library; `poses_not_shown` in the report counts them and names the objects whose draw routine
  was running (`wrong_bank_drawn_for`).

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

## Measured result, 2026-12-15 (hit states and Mario scenes build)

| Measure | Result |
| --- | --- |
| Emulator runs | 376, none failed |
| Frames recorded / checked against the screen | 620,408 / see sprites.json |
| Rebuilt sprite pixels equal to the screen | 9,368,906 / 9,368,906 |
| Object ids placed in built level maps | 147 |
| Of those, captured | 110 |
| Poses shown | 2,457 (4,457 single sightings and 89 score-popup poses not shown) |
| Listed poses seen on a compared frame | 1,286 (none with a wrong pixel) |
| Natural object states seen on shown poses | normal 1,743, killed 91, shelled 21, kicked 18, squashed 2 |
| Mario poses shown by suit | small 20, big 26, fire 32, raccoon 40, frog 21, tanooki 31, hammer 26 |
| Mario display frames reached | statue $1E, climb $4A (small) and $28 (frog) and $2C (big suits), slide $33 (small) and $31, death $4B |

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

- 37 placed object ids were not captured. `uncaptured_object_evidence` in the report's
  `sprites.json` gives, for each, whether it ever ran in an object slot, whether its init and
  normal routines can reach a drawing routine in the reference (`draw_reach.py`, which follows
  every jump, branch, call and word table, so it over-approximates), and where the code mentions
  its constant. Result: 07 Warp Hide, 25 Pipeway Controller and 65 and 66 Water Current cannot
  reach any drawing routine, so they draw nothing of their own (static evidence, and they ran
  without sprites). 08 P-Switch Door and 2E Invisible Lift can reach drawing routines but ran
  and drew nothing in these runs: not shown to draw nothing. The other 31 (cannon-fire and event
  ids, AB, D3 to D6 and so on) are not in the object tables at all; they never ran in a slot, and
  the references show the game handling them elsewhere. Whether those draw anything through
  other code is not established.
- Stomped, shelled, kicked and killed poses are those the game reached in play (counts above).
  Squashed poses are rare (2): the stomped Goomba's squashed state lasts only a few frames.
- Kuribo's shoe was not reached: the Goomba-in-shoe object was staged and Mario jumped on or
  around it, but the game never put Mario in the shoe in these scripts.
- Objects whose poses come from disjoint 4 KiB CHR regions are split into numbered tile sets: the
  same object id drawn from different tiles in different levels. The green and black Cheep fish are
  one id ($77, named Spike Cheep in the disassembly), not two objects.
  Mario's climbing, sliding, shoe, statue and death poses are not scripted, or not confirmed.
- The pose count is inflated by objects with moving parts, such as Chain Chomp's chain or rotating
  hazards, where each relative position is a separate pose.
- World map sprites are only those the runs happened to pass.
- Animations are **captured sequences**: consecutive frames of one object slot (or routine) in one
  run, with the number of game frames each pose stayed (60.0988 frames per second). They are not
  the game's own animation tables and may start or end mid-cycle. Frames are anchored bottom-centre only, so objects that move their
  hitbox relative to their art may jitter. GIF delays are rounded to centiseconds.
- Staged runs and position starts show what the game draws, not where it places things.

## Exports

`animations/<owner>.gif` and `.png` (APNG, exact millisecond timing, transparent) hold the best
captured sequence per owner. `catalogue.json` gives, per owner, up to three sequences (`animations`:
pose index, game frames, object state) and, per pose, `sheet_rect`: the
`[x, y, width, height]` of the pose on the owner's sheet PNG (a mirrored facing has its own rectangle).
