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
- **Kuribo's shoe.** For each suit, a Goomba in a shoe (`$2B`) is staged on the brick arch at the left
  of World 5-3's inner map. The `shoe` key moves Mario under it and jumps: bumping the block throws the
  Goomba out. Mario is then put once just above the empty shoe (position only) and the game's own hit
  routine gives him the shoe. A staged Lakitu takes it away again with a spiny egg. The harness writes
  no object state and never writes `Player_Kuribo`. `times_seen_in_kuribo_shoe` in `catalogue.json`
  marks the poses seen with the flag set.
- **Leftover runs** stage, on World 1-1, the P-switch door (with the `pswitch` key holding the game's
  P-switch timer), the invisible lift (Mario put above it), id `$AB` and the level-event ids.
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
- **Mario's shoe from another bank.** Mario's worn shoe and the shoe that flies off use the bank the
  game keeps in the fifth `PatTable_BankSel` slot (`$0B`). Another object can load its own bank there
  (a Hammer Bro does), and the shoe is then drawn from its tiles. Such frames pass the pixel check,
  because the screen really showed them, so they are set apart by the bank number.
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

## Measured result, 2026-12-17 (shoe and leftovers build)

| Measure | Result |
| --- | --- |
| Emulator runs | 392, none failed |
| Frames recorded / checked against the screen | 645,008 / 27,001 |
| Rebuilt sprite pixels equal to the screen | 9,946,051 / 9,946,051 |
| Object ids placed in built level maps | 147 |
| Of those, captured | 112 (was 110) |
| Poses shown | 2,605 (was 2,457; 4,453 single sightings and 89 score-popup poses not shown) |
| Listed poses seen on a compared frame | 1,398 (none with a wrong pixel) |
| Poses seen with Mario in the shoe | 91 |
| Shoe poses | 12 for each of the 7 suits, 22 for the Goomba in its shoe, 1 for the shoe flying off |
| Natural object states seen on shown poses | normal 1,765, killed 97, shelled 23, kicked 18, squashed 2 |
| Mario poses shown by suit | small 32, big 40, fire 44, raccoon 52, frog 42, tanooki 52, hammer 47 |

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

- 35 placed object ids have no sprite pose of their own. None is shown to have art that
  is missing: 5 draw nothing and 30 are not objects but instructions to the spawn code (see
  the table below). That their listed outputs were captured does not mean every pose of those
  outputs was.
- Stomped, shelled, kicked and killed poses are those the game reached in play (counts above).
  Squashed poses are rare (2): the stomped Goomba's squashed state lasts only a few frames.
- The shoe was captured in one map and by the moves in one script (walk, jump, duck, B, turn). Small and
  frog Mario's shoe loss is not claimed to be complete.
- Objects whose poses come from disjoint 4 KiB CHR regions are split into numbered tile sets: the
  same object id drawn from different tiles in different levels. The green and black Cheep fish are
  one id ($77, named Spike Cheep in the disassembly), not two objects.
  Mario's climbing, sliding, statue and death poses are limited to the scripted scenes above.
- The pose count is inflated by objects with moving parts, such as Chain Chomp's chain or rotating
  hazards, where each relative position is a separate pose.
- World map sprites are only those the runs happened to pass.
- Animations are **captured sequences**: consecutive frames of one object slot (or routine) in one
  run, with the number of game frames each pose stayed (60.0988 frames per second). They are not
  the game's own animation tables and may start or end mid-cycle. Frames share one edge and are centred, so objects that move their
  hitbox relative to their art may jitter. The shared edge is the bottom, or the top where the recorded sprite positions
  show that the top stays put and the bottom moves (ceiling plants, upside-down jets). GIF delays are rounded to centiseconds.
- A pose seen only once is not put on a sheet. It is still shown in an animation when every tile it uses also appears in
  a sheet pose (a plant rising from its pipe is one such pose per pixel of height). `animation.frames_seen_once` counts them.
- Staged runs and position starts show what the game draws, not where it places things.

## The 37 ids that had no capture before this build

How the spawn code treats each id was read from `Level_ObjectsSpawnByScroll`, `LevelEvent_Do` and
`CannonFire_DrawAndUpdate` in the reference (tables in `src/spritemine/sprite_leftovers.py`). "Set in
N run(s)" means the game's own event or cannon-fire slot held that value in N emulator runs, including
the staged ones. A captured output shows that the object or routine is in the library, not that it was
captured from this particular id.

| Id | Name in the reference | Outcome | Evidence |
| --- | --- | --- | --- |
| 08 | PSWITCHDOOR | captured | staged with the P-switch timer running; its routine returns early otherwise |
| 2E | INVISIBLELIFT | captured | staged; Mario is put just above it, and landing on it makes it draw |
| 07 | WARPHIDE | draws nothing | ran in a slot; its init and normal routines reach no sprite-drawing routine (static) |
| 25 | PIPEWAYCONTROLLER | draws nothing | ran in a slot; its init and normal routines reach no sprite-drawing routine (static) |
| 65 | WATERCURRENTUPWARD | draws nothing | ran in a slot; its init and normal routines reach no sprite-drawing routine (static) |
| 66 | WATERCURRENTDOWNARD | draws nothing | ran in a slot; its init and normal routines reach no sprite-drawing routine (static) |
| AB | (none) | draws nothing | ran in a slot; its init and normal routines reach no sprite-drawing routine (static) |
| B4 | CHEEPCHEEPBEGIN | no art of its own | level event 1: jumping Cheep Cheeps; output JUMPINGCHEEPCHEEP (captured); set in 2 run(s) |
| B5 | GREENCHEEPBEGIN | no art of its own | level event 2: Spike Cheeps float past; output GREENCHEEP (captured); set in 2 run(s) |
| B6 | LAKITUFLEE | no art of its own | level event 3: clears Lakitu_Active so Lakitu leaves; set in 1 run(s) |
| B8 | CLOUDSINBGBEGIN | no art of its own | level event 5: background clouds; output FLOATINGBGCLOUD (captured); set in 9 run(s) |
| BA | TREASUREBOXAPPEAR | no art of its own | level event 7: treasure box; output TREASUREBOX (captured); set in 25 run(s) |
| BB | CANCELEVENT | no art of its own | level event 8: clears the level event; set in 3 run(s) |
| BC | CFIRE_BULLETBILL | no art of its own | cannon fire 1: no sprite of its own; output BULLETBILL (captured); set in 8 run(s) |
| BD | CFIRE_MISSILEBILL | no art of its own | cannon fire 2: no sprite of its own; output BULLETBILLHOMING (captured); set in 1 run(s) |
| BE | CFIRE_ROCKYWRENCH | no art of its own | cannon fire 3: no sprite of its own; output ROCKYWRENCH (captured); set in 5 run(s) |
| BF | CFIRE_4WAY | no art of its own | cannon fire 4: no sprite of its own; output SObj_Cannonball (captured); set in 2 run(s) |
| C0 | CFIRE_GOOMBAPIPE_L | no art of its own | cannon fire 5: no sprite of its own; output GOOMBA (captured); set in 1 run(s) |
| C1 | CFIRE_GOOMBAPIPE_R | no art of its own | cannon fire 6: no sprite of its own; output GOOMBA (captured); set in 2 run(s) |
| C2 | CFIRE_HLCANNON | no art of its own | cannon fire 7: no sprite of its own; output SObj_Cannonball (captured); set in 3 run(s) |
| C3 | CFIRE_HLBIGCANNON | no art of its own | cannon fire 8: no sprite of its own; output BIGCANNONBALL (captured); set in 2 run(s) |
| C4 | CFIRE_ULCANNON | no art of its own | cannon fire 9: no sprite of its own; output SObj_Cannonball (captured); set in 4 run(s) |
| C5 | CFIRE_URCANNON | no art of its own | cannon fire 10: no sprite of its own; output SObj_Cannonball (captured); set in 3 run(s) |
| C6 | CFIRE_LLCANNON | no art of its own | cannon fire 11: no sprite of its own; output SObj_Cannonball (captured); set in 3 run(s) |
| C7 | CFIRE_LRCANNON | no art of its own | cannon fire 12: no sprite of its own; output SObj_Cannonball (captured); set in 1 run(s) |
| C8 | CFIRE_HLCANNON2 | no art of its own | cannon fire 13: no sprite of its own; output SObj_Cannonball (captured); set in 2 run(s) |
| C9 | CFIRE_ULCANNON2 | no art of its own | cannon fire 14: no sprite of its own; output SObj_Cannonball (captured); set in 2 run(s) |
| CA | CFIRE_URCANNON2 | no art of its own | cannon fire 15: no sprite of its own; output SObj_Cannonball (captured); set in 2 run(s) |
| CB | CFIRE_LLCANNON2 | no art of its own | cannon fire 16: no sprite of its own; output SObj_Cannonball (captured); set in 2 run(s) |
| CD | CFIRE_HRBIGCANNON | no art of its own | cannon fire 18: no sprite of its own; output BIGCANNONBALL (captured); set in 1 run(s) |
| CE | CFIRE_LBOBOMBS | no art of its own | cannon fire 19: no sprite of its own; output BOBOMBEXPLODE (captured); set in 2 run(s) |
| CF | CFIRE_RBOBOMBS | no art of its own | cannon fire 20: no sprite of its own; output BOBOMBEXPLODE (captured); set in 3 run(s) |
| D0 | CFIRE_LASER | no art of its own | cannon fire 21: no sprite of its own; output Laser_PrepSpritesAndHit (captured); set in 2 run(s) |
| D3 | AUTOSCROLL | no art of its own | starts auto-scroll (ObjAutoScroller_Init) |
| D4 | BONUSCONTROLLER | no art of its own | sets the map bonus type and coin count |
| D5 | TOADANDKING | no art of its own | starts the Toad and King scene; output KingToad (captured) |
| D6 | TREASURESET | no art of its own | sets which treasure the level gives (Level_TreasureItem) |

## Exports

`animations/<owner>.gif` and `.png` (APNG, exact millisecond timing, transparent) hold the best captured
sequence per owner, followed by parts of further ones until every sheet pose that can be shown has been. The added
parts are **joined**, so there is a jump between them, and their holds are cut to 32 frames. `catalogue.json` lists them
under `animation` (`anchor`, `poses_shown`, `stretches`) and gives, per owner, up to three sequences (`animations`:
pose index, game frames, object state) and, per pose, `sheet_rect`: the
`[x, y, width, height]` of the pose on the owner's sheet PNG (a mirrored facing has its own rectangle).

## Splitting stretches into cycles (`spritemine sequences`)

A captured stretch (`animations` in `catalogue.json`) is a long run of play: for Mario it mixes walking, jumping, swimming
and so on. `spritemine sequences` cuts each stretch into segments, using only evidence the capture recorded:

- **Mario:** the game's `Player_Frame` value, logged every frame in the run's `player.csv` (needs `--work`, the run's work
  folder). The log leads the drawn pose by one frame, which the code corrects for. A segment continues while the values
  allowed by the reference's `PF_*` equates (value, range, suit, and swim values only in water runs) keep one action in
  common. `action` is set only when exactly one action is shared. Values the equates do not name, such as 0x19 or 0x44,
  stay `action: null` with the raw values listed.
- **Everything else:** the object state recorded with each step (normal, killed, shelled, kicked ...).
- **Facing and standing:** runs captured after this change also log `Player_FlipBits` (the reference documents $00 as facing
  left and $40 as facing right), `Player_XVel` and `Player_InAir` in `player.csv`. With those columns a sequence says
  `left` or `right` (`orientation_basis: Player_FlipBits`) and a walk base frame with no movement is `stand`, not `walk`.
  Runs captured earlier have only `native`/`mirrored` (a hardware flip of the sprites, not proof of facing).
- `kind`: `cycle` (4+ steps, 2+ poses), `hold` (one pose) or `short`.
- Entries with no stretch of two poses (32 on the 18 Dec library) are listed under `without_sequence`, not guessed. Checked
  on that library: 27 have exactly one captured pose in thousands of sightings (platforms, lifts, Thwomps, clouds ...), so
  they have no captured animation to find; 5 have 3 or 4 poses never seen in one stretch (ARROWONE, BOUNCEDOWNUP,
  FLOATINGBGCLOUD, AIRSHIPANCHOR, TORNADO). `bundle export-all --stills` exports each captured pose of such a sprite as a
  one-frame bundle labelled a still (`extra.split.kind` = `still`), never as an animation.

```powershell
Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main'
.\.venv\Scripts\python.exe -m spritemine sequences `
  --catalogue 'F:\Dev\ROMMAGE\OUTPUT\SMB3\ROMOnly-Full-Verified-20261218\sprites\catalogue.json' `
  --work 'F:\Dev\ROMMAGE\OUTPUT\SMB3\Sprites-20261218-001955.work' --out 'F:\Dev\ROMMAGE\OUTPUT\SMB3\sequences.json'
.\.venv\Scripts\python.exe -m spritemine bundle export-all --library 'F:\Dev\ROMMAGE\OUTPUT\SMB3\ROMOnly-Full-Verified-20261218' `
  --sequences 'F:\Dev\ROMMAGE\OUTPUT\SMB3\sequences.json' --out 'F:\Dev\ROMMAGE\OUTPUT\Bridge\split'
```

Expected: a summary (records, sequences by kind, how many player sequences got a reference name). Offline check on the
18 Dec catalogue with 21 of the player logs: 142 records, 299 sequences (186 cycles), 67 named from the reference; the
work folder path above is an assumption that it is the run `catalogue.json` came from (frame numbers matched on the one run checked).
`export-all --sequences` writes one bundle per exportable cycle (`extra.split` carries action, orientation, Player_Frame
values and object states) and still marks loops as not enabled or verified.

## Sequence splitting: tail attack and step cap
`sequences.py` keeps a tail attack whole (the game flips Mario's facing twice inside its 18 frames, Player_TailAttackAnim), and keeps up to 240 steps per sequence (it was 24, which cut long cycles).
