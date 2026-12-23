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

## Checking every map against the emulator

`tools/m4_levels/native_check.py` checks each built map in a fresh headless MesenCE
(`--testRunner`), starting from power-on with no save state:

1. A script walks into World 1-1. When the game is about to load it, the script swaps in the
   layout pointer and tileset of the level to check, and an empty object list, so the game loads
   that level with its own code and no enemies or items.
2. The game's tile memory is compared cell by cell with our loader, run with the same random seed.
3. The script drags the player along a path so the camera sweeps the map, and saves frames,
   sprite memory and tile memory about every 40 frames.
4. Each frame is aligned using the scroll registers and compared with the rendered map. Sprite
   rectangles and cells the player has broken or collected are left out, as are the outer 16
   screen columns, which lag while scrolling. In split-screen levels the two transition lines are
   left out and the bottom strip is compared with the bottom of the map.

This checks the terrain and how it is drawn. It does not check how a player reaches a level,
where the camera is allowed to go in real play, or enemies and items.

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$fixture = "F:\Dev\ROMMAGE\FIXTURE\SMB3"
$mesen = (Get-ChildItem "$fixture\EmulatorRuntime\*\Mesen.exe" | Select-Object -First 1).FullName
python tools\m4_levels\native_check.py "F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip" <level_build output folder>\levels "F:\Dev\ROMMAGE\FIXTURE\SMB3\LevelCaptures\$stamp" "F:\Dev\ROMMAGE\REPORTS\SMB3\NativeCheck-$stamp" --mesen $mesen --rgb-profile "$fixture\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin" --fetch-reference
```

`--mesen` needs a `settings.json` beside `Mesen.exe` with script file access allowed. Use
`--only W101L W703L` to check named levels and `--jobs` to set how many emulators run at once. Some rooms drop Mario into lava
on load or during the drag, and a dead Mario moves no camera, so only the first screen is seen. `--hold 32,300` keeps him still
until the drag starts and `--height 200` drags sideways levels at one height above the lava (both are position writes only).

Further options, all off by default:

| Option | What it does |
| --- | --- |
| `--heights 48 200 288` | drags a sideways level back and forth at each of these heights |
| `--no-drag FRAMES` | does not move the player; captures for that many frames |
| `--camera-cap Y` | keeps the camera height at or below `Y` by writing the camera position, which the game itself never does |
| `--watch LABEL ...` | logs those bytes every frame into `watch.csv`, for finding out why a camera stops |
| `--pswitch FRAMES` | holds the P-switch timer from that frame on and compares with the switched graphics (see below) |

## Measured result, 2026-12-14

| Measure | Result |
| --- | --- |
| Level layout blocks in the ROM | 372 |
| Blocks reached from ROM pointer tables | 221, all built |
| Maps built (one block is used with two tilesets) | 222, of which 4 vertical and 9 with random cells |
| Blocks not attempted | 151: 102 empty placeholders, 9 copies of built blocks, 40 others |
| Maps whose tile memory matches the game | 222 of 222 |
| Cells that differ only by random decoration | 570 of 534,528; no unexplained differences |
| Frames compared | 7,701, of which 133 with a split screen |
| Frame pixels, screen columns 16 to 239, sprites excluded | 329,390,605 / 329,390,605 equal |
| Maps where every one of those pixels is equal | 222 of 222 |
| Map cells that appeared in a compared frame | 443,635 of 534,528 (83%) |
| Accepted M1 panorama, static terrain layer | 4,752 / 4,752 cells have the same tile |

The panorama is itself a composed artifact, so it is a consistency check and not a second native
source. Its enemy placement and movement are authored and were not compared.

The first run of this check, on 2026-12-13, matched 206 of 222 maps. None of the 16 differences was
a wrong map:

- **7 airship intro maps**: the game pins the bottom of the level to the bottom of the screen with a
  split screen (also used for water). Screen lines 161 and 162 show only the backdrop while it
  switches, and lines from 163 down show the map as if the camera were at its lowest position.
  The check now compares those frames that way.
- **7 airship and coin ship maps**: the camera sat a few pixels past an edge of the map, where the
  comparison could not follow it. Pixels outside the map are now left out.
- **2 bonus rooms**: the dragged player pressed a P-switch. The capture script now keeps the
  P-switch timer at zero.

See [LEVEL_LINKS.md](LEVEL_LINKS.md) for level-to-level links (pipes, doors, alternate areas, exits) and the 40 other layout blocks.

## Not verified or not covered

The cell counts below are those of the 2026-12-14 run. Reruns of the rooms that had stayed on one screen are counted in the
terrain check further down.

- 17% of map cells were never in a compared frame. In locked rooms and short areas the scripted
  sweep leaves the level early; 30 maps are less than half covered. 449 frames taken after the
  game had moved to another area, and 109 with the camera outside the map, were not used.
- Object placement has not been compared with gameplay.
- Among the 40 other blocks are hammer brother arenas, two-player arenas and bonus layouts, which
  are loaded by paths this tool does not follow yet. The rest are mostly labelled unused.
- Sprites, effects drawn at run time and map changes made during play are not reconstructed.

## Terrain check of the enemy panoramas (`tools/m5_objects/terrain_check.py`)

`native_check.py` verifies the decoded maps. The enemy panoramas draw their own terrain layer (palette from the game's
`Setup_PalData`, the level's CHR pages, the animated block pages, a zero random seed), so it is checked on its own: the tool
builds exactly that layer (`asset_enemies.terrain_layer`) and compares it with the frames of a `native_check.py` run, with
sprites masked out. No emulator is started by this step.

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$fixture = "F:\Dev\ROMMAGE\FIXTURE\SMB3"
python tools\m5_objects\terrain_check.py "F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip" <level_build output folder>\levels <native_check capture folder> "F:\Dev\ROMMAGE\REPORTS\SMB3\Terrain-$stamp" --also <rerun capture folders> --rgb-profile "$fixture\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin" --fetch-reference
```

Expected: `terrain_check.json` and `terrain_check.md` in the report folder, one row per level with objects. `--also` is
optional; a level takes its capture from the last folder that has it.

**Pass rule.** A level's terrain is validated (`passed`) when every compared pixel is equal (playfield, screen columns 16 to
239, sprites excluded, in every usable frame), every tile-memory difference from the zero-seed map is between two
random-decoration values, and at least half of its cells appeared in a compared frame. With less than half seen it is
`passed_partly_seen` and only the seen part is validated.

**Result, 2026-12-17** (202 levels with objects; captures: a full recapture of all 222 maps with palette dumps, a rerun of
ten maps with `--hold 32,300`, the seven airship intros without a drag, and the four lava rooms with `--hold 32,200
--heights 48 200 288`):

| World | Levels | Passed | Passed, partly seen |
|---|---|---|---|
| 1 | 20 | 19 | 1 |
| 2 | 20 | 19 | 1 |
| 3 | 35 | 34 | 1 |
| 4 | 21 | 20 | 1 |
| 5 | 29 | 28 | 1 |
| 6 | 29 | 28 | 1 |
| 7 | 28 | 27 | 1 |
| 8 | 20 | 20 | 0 |
| Total | 202 | 195 | 7 |

319,747,007 of 319,747,007 compared pixels are equal. 448,378 of 495,216 map cells (91%) were seen; 324 cells hold a
different random decoration and were left out of the pixel comparison. No level failed. The seven partly seen are the airship
intro maps.

### The levels that had stayed on one screen

| Level | Cells seen before | Cells seen now | Why the camera stopped |
|---|---|---|---|
| W1 to W7 `Airship_IntroL` | 168 of 1,296 | 477 of 1,296 | the drag killed Mario; with no drag the cutscene itself scrolls, then loads the airship |
| W5F2L | 936 of 2,160 | 1,862 of 2,160 | Mario died in lava early in the sweep |
| W8H1L | 744 of 1,728 | 1,484 of 1,728 | the same |
| W8H2L | 744 of 1,728 | 1,481 of 1,728 | the same |
| W8H3L | 1,512 of 3,456 | 3,020 of 3,456 | the same |

**Airship intros.** The camera ran from the start to scroll position (342, 112), about 367 frames after the load, after which
the game loads the airship (`Level_JctCtl` = 3). No more of the intro map is ever on screen in this cutscene, so the other
819 cells are not verified. A separate run that also held the camera height down (`--no-drag 900 --camera-cap 108`) showed
597 cells of each intro with 551,808 of 551,808 pixels equal. The game never reaches that state, so those cells are reported
here and are not counted above.

### Background palettes that change during a level

The capture script writes the 32 bytes of palette memory at load and with every captured frame, and `terrain_check.py`
compares the background entries that can reach the screen. Frames taken after the game had left the level (tile memory
different in more than a fifth of the cells) are not looked at. Result: **no captured in-level frame of any of the 202
levels had a background palette different from the one at load**, and the 20 maps without objects showed none either. This
says nothing about events the captures never trigger.

Static findings from the disassembly (code that writes background colours during a level; **none of these was exercised or
compared with the renderer**):

| Code | When | Levels |
| --- | --- | --- |
| `ColorRotation_Do` (PRG007) with `RotatingColor_Cnt` bit 7 set by `Koopaling_WandGrab` | the wand is grabbed | the seven `Airship_BossL` maps |
| `EndLevelCard_InitForFanfare` (PRG002), then `Video_3CMAppear2` (PRG030) | the end card is touched | every level with `OBJ_ENDLEVELCARD` (52 object entries) |
| `CoinShip_CoinGlow` (PRG009), one entry, only when `Level_AScrlLimitSel` is `$11` | coin ship autoscroll | `CoinShipL` is the likely user; its load path was not traced |
| inventory code (PRG026), one entry | the item panel is opened | likely the map and toad houses; not confirmed |
| `Palette_FadeIn` / `Palette_FadeOut` (PRG026, PRG027), `Roulette_DoFadeOut` (PRG022) | transitions | any level, while entering or leaving |

The other colour writers found write sprite colours only. No lightning or flashing background code was found by searching.
The panoramas do not model any of these.

### A running P-switch

The game does not rewrite tile memory when a P-switch is stomped. While `Level_PSwitchCnt` is not zero it puts CHR page
`$3E` in the second half of the background pattern table (not in the plant and toad house tilesets), and it changes what a
touched tile does (`PSwitch_SubstTileAndAttr`). `native_check.py --pswitch 100` holds the timer at `$80` from frame 100 after
the load (only that byte is written) and compares the frames with the map drawn with page `$3E`.

Result, 2026-12-17, on the 33 levels that contain a P-switch block or P-switch door: tile memory at load identical in 33 of
33; 82,486,419 of 82,486,419 pixels equal with page `$3E`. As a control, the same frames drawn with the normal pages differ
in every one of the 33 (1,152 to 326,680 pixels). Cells the dragged player changed (stomped switches, collected coins,
bounced blocks) are left out, as in every run of this check.

Verified: how the level's tiles look while the switch timer runs. Not covered: the panoramas do not model a running
P-switch, the colliding behaviour of the substituted tiles was not tested, and the end of the timer was not captured.

**Bug found and fixed.** The panoramas animated every level with the regular `PT2_Anim` pages. The game does not: airship
tileset levels keep page `$6A` still (or step two pages at a time up to `$74`), World 7 plant levels have their own table and
toad houses do not animate. The first run of the check showed 98.75% on `W1AirshipL` for this reason.
`asset_enemies.animation_pages` now follows the game's code. Panoramas of those levels built before 2026-12-17 show wrong
animated tiles and should be rebuilt.

## Objects in World 1-1 (`tools/m5_objects/world11_objects.py`)

The level builder reads each map's object list from the ROM: an id and a tile column and row per
object. This tool checks that list for World 1-1 against the game and draws it on the terrain.

One headless MesenCE run plays World 1-1 from power-on with ordinary keys (`hop+star` in
`capture_level.lua`): run right holding B, press A for 14 of every 24 frames, hold a long jump
before a pit read from the decoded map's bottom row, jump when blocked for 4 frames. The `star` key
only keeps Mario's star timer full so that he survives; no object, object state or position is
written, and objects appear by scroll position alone. The level, its object list and its tileset are
the ones the game loads itself. Every frame the run logs each object slot (state, id, position) and
the hardware sprites with the slot that wrote each one.

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
$env:PYTHONPATH = "F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main\src"
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$fixture = "F:\Dev\ROMMAGE\FIXTURE\SMB3"
$mesen = (Get-ChildItem "$fixture\EmulatorRuntime\*\Mesen.exe" | Select-Object -First 1).FullName
python tools\m5_objects\world11_objects.py "F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip" <level_build output folder>\levels <sprite library folder> "$fixture\ObjectCaptures\$stamp" "F:\Dev\ROMMAGE\OUTPUT\SMB3\Objects-$stamp" "F:\Dev\ROMMAGE\REPORTS\SMB3\Objects-$stamp" --mesen $mesen --rgb-profile "$fixture\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin" --fetch-reference
```

Open `index.html` in the output folder. The sprite library folder is a `sprite_run.py` output
(it holds `catalogue.json`).

### What is compared, and the result of 2026-12-15

| Measure | Result |
| --- | --- |
| Entries in World 1-1's decoded object list | 15 |
| Entries whose object the game placed in an object slot during the run | 15 of 15 |
| Placed exactly on the tile corner (column x 16, row x 16) | 12 of 15; the 3 piranha plants are 8 pixels right of it, centred on their pipes |
| Object instances the game created that match no list entry | 3, all `BOUNCEDOWNUP` (the bounce of a block Mario hit), which the game makes itself |
| Entries drawn with a pose from the sprite library | 15 of 15 |
| How far the camera got | camera left edge reached x = 2,560 of the 2,816-pixel map, so the last screen was shown |

Each entry was seen once: no object was respawned. The match requires the same id within 32 pixels
of the tile corner; every match was in fact exact apart from the piranha centring.

How the page is labelled:

- Terrain: decoded, equal to the game's tile memory (above).
- Object id and tile position: decoded from the ROM's list; the game placing the object there is
  `captured`.
- Pose and colours: `captured`, from the sprite library. The pose is the one seen most often in
  normal state, not a complete set of the object's poses.
- Where an object is drawn is not always its spawn position (the table on the page says which was used): Goombas and Koopas are drawn where the game left them after they settled (the most common y in normal state; the first red Koopa spawns in the air and lands on its block), and piranha plants are drawn fully out of their pipe (their smallest y) with the pipe's terrain cells drawn over them. The end card is a roulette: the page shows its faces as an animation in the order the game showed them (`roulette.gif`, 8 game frames per face), and the large image shows one face.
- Sprite offset (where the sprites sit relative to the object's position): `captured`, the most
  common value in the run. For objects that stood still it comes from those frames; objects that
  were always moving (Goombas, Koopas, Paragoombas) use frames in motion, where it can be off by
  the distance the object moves in a frame. The page names which was used.

### Not verified

- Only normal-state spawns were compared. Movement, patrol limits, projectiles, and objects made
  during play (block bounces, coins, power-ups) are not drawn or checked.
- One play-through: spawn order and positions were not compared with a human play-through, and
  objects were not compared pixel for pixel with the screen (the sprite library's own screen
  comparisons are in [SPRITES.md](SPRITES.md)).
- The result covers World 1-1 only. Other levels may use other object-list flags, and object
  lists that use the second lead byte or vertical levels are not covered.
- The `star` key changes Mario's survival, so what happens to enemies he touches is not play as a
  person would play it.

### Animated replay (`tools/m5_objects/world11_playback.py`)

Replays the run captured above as an animation. No emulator is needed: it reads the capture folder.
`--view panorama` (default) shows the whole map with a fixed camera and only the sprites owned by
object slots (enemies, plants, items, block bounces), so Mario, score popups and other effects are
left out; `--view camera` is the scrolling 256-pixel window, and `--hide-mario` leaves out the player
routine's sprites. Outputs: a GIF and an APNG, `frames.json` (per frame: camera, Mario, each object's
id, state, position and library pose number), `tracks.json` (one track per object instance), and
`enemy_tracks.png` (each object's path on the map).

How a frame is built:

- Terrain: the decoded map drawn with the background pattern pages the game had on that frame, which
  is what animates the question blocks and coins, and the tile memory of the latest snapshot at or
  before the frame. The capture saves tile memory every 150 frames, so a block Mario hit appears up
  to 150 frames late.
- Sprites: every hardware sprite the game had in sprite memory, rebuilt from CHR ROM tiles with that
  frame's palettes, first sprite on top, behind-background flag honoured.
- Camera: the picture on screen is drawn from the scroll registers latched before the frame's own
  update, so a frame uses the previous frame's camera (found by measurement: one frame behind).

**Movement is what the game's own code did in one scripted run (with star power).** It is not authored
and not a decoded rule, but it depends on what Mario did: stomped or star-killed enemies, and plants that
hide when he stands near their pipe. A different key sequence gives different movement.

Measured against the emulator's screen on 70 saved frames (columns 16 to 239, lines 0 to 175, camera view
with every sprite):

| Pixels | Equal |
| --- | --- |
| Covered by a sprite: 33,464 | 33,464 (100%) |
| Terrain: 2,726,216 | 2,725,632 (99.98%) |

Not covered: the status bar; tile changes between snapshots; the 8-sprites-per-line limit is not applied
in the panorama; the panorama shows an object only while it was on screen, because that is when the game
drew it.

## Enemy movement in World 1-1 (decoded by running the game's code)

Status: **decoded for the nine World 1-1 object types, with one open item (animation frame of the piranha plants).**

Method. The enemies' movement is code in the ROM, so it is not re-typed. `tools/m5_objects/enemy_check.py` runs the
game's own object loop body (the per-slot timers, then `Object_DoStateAction`, which jumps into the object group's
`ObjNorm_*` routine and the shared `Object_Move`) on `spritemine.cpu6502`. The inputs are the 2 KiB of CPU RAM and the
8 KiB of WRAM (tile memory and attribute table) the emulator recorded in one scripted run of World 1-1
(`SM_RAMLOG`). Two tests are made, over the frames in which an object is in normal state:

1. One-frame step: load frame t, run one frame of the object loop, compare with the RAM of frame t + 1.
2. Free-run rollout: from an object's first frame, carry its own simulated fields forward and replay only the world
   (Mario, scroll, other objects, tiles) from the capture; a divergence is counted once and the state resynchronised.

Routines read in the reference disassembly: `ObjInit_GroundTroop`, `ObjNorm_GroundTroop` (Goomba, green Koopa,
hopping ParaTroopa), `ObjNorm_RedTroopa`, `ObjNorm_ParaGoomba`, `ObjInit_GreenPiranha`/`ObjNorm_Piranha` (green
piranha, fire piranha, Venus fire trap), `ObjNorm_EndLevelCard`. In short: ground troops walk at X velocity +/-8 (4.4
fixed point, so half a pixel a frame) facing the way they were flipped, and turn at a wall; the red Koopa uses its own
routine; the hopper sets Y velocity to -$30 on each landing; plants keep an original Y and move between it and a
limit by timers and Mario's distance.

Result, one run (this run, 2,611 frames of RAM; Mario under star power, so enemy deaths are caused by Mario):

| Object | Frames tested | One-frame step: position exact | Rollouts | Label |
| --- | --- | --- | --- | --- |
| Goomba | 587 | 587 | 4, all frames exact | decoded |
| Paragoomba | 108 | 108 | 1, all exact | decoded |
| Green Koopa | 149 | 149 | 1, all exact | decoded |
| Red Koopa | 221 | 221 | 2, all exact | decoded |
| ParaTroopa, hopping | 283 | 283 | 3, all exact | decoded |
| Green piranha | 246 | 246 | 1, all exact | position decoded; animation frame unverified (95 of 246 frames differ in `Objects_Frame`) |
| Fire piranha | 245 | 245 | 1, all exact | position decoded; frame field differs on 22 frames |
| Venus fire trap | 91 | 91 | 1, all exact | position decoded; frame field differs on 16 frames |
| End level card | 1,079 | 1,079 | 1, all exact | decoded |

Limits, stated plainly:

- "Decoded" here means the ROM's own routine reproduces the emulator's positions, velocities, flip, state, timers and
  variables for every tested frame; it does not mean a hand-written rule set. The code is not copied: it runs from the
  user's ROM.
- Only what the run exercised is tested: no water, no wind, no object attribute that World 1-1 never shows, and one
  frame (the first frame of some hoppers' and green Koopa's rollouts) could not be run because the page registers in
  RAM were mid-change (counted as `frames_skipped_cpu_error`).
- What a movement depends on in Mario is replayed from the capture; a different Mario gives different enemy movement.
  The deaths (stomps, star kills) are events from Mario, counted as `state_changed_by_event`, not tested.
- The piranha animation frame is set partly by drawing code; positions match, the frame byte does not on some
  frames. Not resolved.

Run (private output, not committed): `python tools\m5_objects\enemy_check.py <rom zip> <levels> <work> <report> --mesen
<Mesen.exe> --rgb-profile <bin> --fetch-reference`; `--capture <w101_natural>` reuses a capture that holds `ram.bin`.

### Driving the panorama from the routines, and a run without star power

`world11_playback.py --drive sim_positions.json` draws each enemy at the position the game's routines give, run
free (no resynchronisation) on the 6502 while Mario, scroll, other objects and tiles are replayed from the capture.
The hardware sprites (shapes, poses) are still captured; only their positions are simulated. On the star run the
largest shift from the captured position is 0 px over 3,009 simulated object-frames, so the picture equals the
captured one, which is the check that the routines reproduce the run. Labels: terrain decoded, poses captured,
enemy positions simulated by the game's code.

Second run, `enemy_check.py --no-star` (input script `60:;2400:hop`, forced states none). Mario was killed at about
frame 1700, so the run covers only the first Goomba and the first Venus fire trap; 315 and 309 frames of free-run
rollout, all exact, positions and all fields (Venus: frame byte differs on 17 of 309 frames, as before). This widens
the evidence for those two types and shows the bot does not survive without star power; the other types are still
tested only in the star run. Surviving a full unassisted run needs a better bot or a human recording: open.

### Third run: Jason's own full run of World 1-1 (a MesenCE movie)

`enemy_check.py --movie <folder>` replays an unpacked MesenCE movie (`Input.txt` and `SaveState.mss`; the `.mmo` is a
zip and stays in the private fixtures) with `movie_replay.lua`. The headless runner has no movie command, so the
script loads the savestate from an exec callback and feeds the logged buttons with `emu.setInput` on each controller
poll. The movie's ROM hash equals the project ROM's. The replay reaches World 1-1 around frame 600, runs the whole
level (camera 0 to 2556) and returns to the map, as the human run did. It is a real unassisted run with stomps, not
the bot: 4,281 frames, no forced states, no star power.

Results (one-frame steps, then free-run rollouts with no resynchronisation; the halt flag is taken from the end of
the same frame, see below):

| Object | Frames tested | Positions exact | Rollouts | Notes |
| --- | --- | --- | --- | --- |
| End level card | 409 | 409 | 1, exact | decoded |
| Green Koopa | 120 | 120 | 1, exact | decoded |
| Red Koopa | 242 | 242 | 2, exact | decoded |
| ParaTroopa, hopping | 758 | 758 | 3, exact | decoded |
| Paragoomba | 127 | 127 | 1, exact | decoded |
| Goomba | 922 | 922 | 6, all exact (after the halt fix, below) | decoded |
| Green piranha, fire piranha | 330, 341 | all | exact | position decoded; animation frame byte differs on 94 and 31 frames |
| Venus fire trap | 614 | 614 | 2, exact | position decoded; animation frame byte differs on 109 frames |

Stomps and other kills (the object leaving normal state) are 16 events across the types; they are Mario's doing and
are not part of what is tested.

The one real discrepancy: a Goomba in slot 4, frames 1846 and 1868. The emulator moved it 0.5 px; the simulation
moved it a full pixel (`Objects_X`, `Objects_XVelFrac` and `Objects_Var7` differ). On frame 1846 the object in slot 5 (id 30, `OBJ_POWERUP_SUPERLEAF`) went from normal to empty: Mario picked up
a Super Leaf. The recorded RAM shows `Player_HaltGame` 0 at the end of frame 1846 and 22 at the end of frame 1847, so
the power-up transformation halted the game during frame 1847, in player code that runs before the object loop. The
check started from the previous frame's RAM and did not see the halt. **Tested and confirmed:** with
`Player_HaltGame` taken from the end of the same frame (and the halted branch fixed to run the objects' routines with
the timers skipped, as the game does), the Goomba is exact on all 922 frames in every field and all six rollouts are
exact. The star run is unchanged. The Goomba is therefore decoded; the earlier discrepancy was a limit of the check's
starting state, not of the routine. Jason's block-bounce guess was not it: the data pointed to the leaf.

The replay now runs inside `capture_level.lua` (`SM_MOVIE`), so it writes the same logs as a scripted run: sprites,
screens every 24 frames, WRAM every 150 frames. `world11_objects.movie_capture` drives it.

Animated panorama of the human run: `world11_playback.py --view panorama --drive sim_positions.json` on that capture.
3,282 frames rebuilt (581 to 3953, every second frame in the GIF), enemy positions from the game's routines (largest
shift from the capture 0 px), poses captured, terrain decoded. Camera view check against 137 emulator screens: 80,874
of 81,018 sprite pixels and 5,316,470 of 5,320,070 terrain pixels equal. Mario is not drawn.

### The faint star and cloud icons in the upper-left sky of World 1-1

Confirmed in the game by Jason (he checked it himself): they are really in the scene. Source, from the data: they are
background tiles, not sprites. The level builder lists 82 map cells of World 1-1 that the loader fills at random
(`random_cell_positions` in the level JSON; they differ between runs of the random generator `RandomN`, and an all-zero
seed leaves them empty), many of them in the top-left; the animated panorama takes the tile memory the game had, which
holds that run's random decorations. A rebuild from the ROM must therefore use the run's starting `RandomN` value
(`seed.txt` in the capture) to reproduce them; the decoded map image uses seed zero and does not show them.

### Rebuilding the run from the ROM's data and code (no emulator pictures)

`tools/m5_objects/asset_rebuild.py` builds a panorama of the human run without any emulator screen or sprite capture.
What each part comes from:

| Part | Source | Label |
| --- | --- | --- |
| Terrain | level loader on the 6502 with the run's starting `RandomN` (so the random sky decorations match), `Level_BG_Pages` | decoded |
| Question-block and coin animation | ROM rule `PatTable_BankSel+1 = PT2_Anim[(Counter_1 & $18) >> 3]` | decoded |
| Objects: spawn, movement, drawing | the game's `LevelLoad_CopyObjectList`, `Level_SpawnObjsAndBounce` and object routines running on the 6502; sprite art from CHR ROM; colours from the game's `Setup_PalData` | decoded (run, not copied) |
| Run inputs | camera and Mario position per frame, the frame the first screen spawns, the starting `Counter_1`, from the replay log | input, not decoded |
| Mario's code | not run: stomps, kicks, star kills, item pickups and block hits do not happen | missing |
| Blocks Mario hit or broke | static map | missing |

Measured against the emulator's object table for the same run (3,343 frames, from 611 to 3953; matching by object id and
position, since an enemy Mario killed still holds a slot in the rebuild): 2,810 of 3,693 emulator object-frames (76%) are
reproduced exactly with no Mario interaction. The 883 not reproduced and 2,224 extra object-frames are the objects Mario
changed (killed enemies keep walking in the rebuild) and what follows from them. The first frame at which an object of
each type is missing: Goomba 1822, hopping ParaTroopa 2392, green Koopa 2509, red Koopa 3305, end card 3773 (it needs
Mario to finish the level).

Things found while building it, each needed to get the game's code to behave: the tile attribute table must be filled with
the tileset's own bank mapped (else every tile is solid), the level object code runs with bank 0 at `$C000`,
`Level_VertScroll` must be set for sprites to be on screen, and Mario's position must be valid on the spawn frame (a
Goomba faces him when it spawns).

### Two panoramas of 1-1 (enemy scene and Mario replay)

- `tools/m5_objects/asset_enemies.py`: the enemy scene. Each of the 15 decoded objects is spawned by the game's own
  spawn code as a camera scrolls along the level at half a pixel a frame with Mario parked at the left edge, then moved and
  drawn by its own routine on the 6502 with nothing touching it (no stomps, no kills). All 15 entries spawned. Each
  enemy's life is looped from its own start over the decoded terrain. The enemies' own fire from the plants is not shown.
- `world11_playback.py --view panorama --all-sprites`: the Mario replay panorama, from the human run, with Mario, the
  Super Leaf, the kicked shell and every other captured sprite. This is captured, not rebuilt from assets.
- `asset_rebuild.py` (the earlier rebuild that follows the run with the enemies left alone) is kept as the measurement of
  how far the game's routines alone match the run.

Update to the enemy panorama: each enemy is now run on its own (every other object slot is cleared as soon as it is spawned
by the game) with a camera that follows it, so the game never despawns it for being off screen. It walks, turns at walls,
hops or falls into pits by the game's own routines (a Goomba and three hopping ParaTroopas were removed by the game in
the pits within 600 frames). The loop is **authored** to fit a panorama: at 600 frames an enemy still alive is replaced by
the library's `SObj_Poof` puff where it stands, and a puff at its spawn point brings it back as the loop restarts. The game
has no such respawn. The roulette card just loops. Not shown: objects the enemies make themselves (plant fire).
Run: `asset_enemies.py <rom> <levels> <library> <output> <report> --seed-from <capture> --rgb-profile ...`.

The Mario replay panorama (`world11_playback.py --view panorama --all-sprites`) now also has **authored** puffs: where the
game spawned or despawned a walking enemy at the edge of its 256 pixel view (25 such events in this run), the library's
`SObj_Poof` is drawn there instead of the enemy popping in or out, because a panorama has no view edge. Everything else
is the capture as recorded, including kills and falls. The count is in the report as `authored_puffs`.

**Pipe clipping of the piranha plants.** In the enemy panorama the rising and sinking plants were drawn over the pipe rim.
Cause: the game hides a plant behind its pipe with a behind-background cover sprite (tile 119) that has a lower sprite
index than the plant's own sprites, so it wins the sprite-versus-sprite priority and then hides itself behind the pipe.
That tile lives in the common sprite pattern bank (`PatTable_BankSel+3`), which `Player_DoGameplay` sets to 4 every frame;
Mario's code is not run in the rebuild, so the bank was 0 and the cover tile was blank. The rebuild now sets that bank as
the game does (60 in Giant World). The Mario replay panorama uses the captured banks and was already correct.

**End-of-level roulette card.** The card cycled through wrong pictures in the enemy panorama for the same reason as the plant
covers: its art (Mushroom, Flower, Star, frames 0 to 2 changing every 8 ticks in `EndLevelCard_Untouched`) is in the common
sprite bank that Mario's code sets, which was empty. With the bank set the card cycles Mushroom, Flower, Star as the game does.
The first 30 frames of a newly spawned card (empty box) are left out of the loop.

**W101L (World 1-1) black right side.** The terrain picture is black from about column 155 (x 2485), with a sawtooth edge, and holds
only the ground strip, white outlined hills and the end-card outline. This is most likely the game's authentic goal area, not a
decode fault (about 90 percent sure): it starts at the last placed object (column 0x9B), the enemy panorama agrees, and
`PROJECT_STATUS.md` already records the black zigzag goal edge as authentic. Not checked by playing the level in the emulator.

**Enemies that stay (Mario replay panorama, `--all-sprites --persist`).** Authored, by `persist.py`. Not-yet-seen enemies
stand idle at their spawn point (the game's draw routine run once on the captured state of the frame each first appeared,
camera centred on it; the end card shows one fixed face). An enemy the game deleted off screen, never stomped, kicked or
changed, carries on from its last captured state: the game's own object routine on the 6502 with Mario's position and the
frame counter from the capture and the camera following it, until the game removes it (it fell down a hole) or the capture
spawns it again. Enemies the capture shows killed or changed are not continued, and a continued enemy that Mario would have
met ends where the game's collision code changes its state (Mario's own code is not run). This replaces the edge puffs for
this view. The report lists each entry (`persisting_enemies`).

Piranha plants in that view (`persist.py`) are not held back: before the capture spawns them, between sightings and after the
last one they keep to their own cycle, run by the game's routine with Mario treated as standing 100 pixels away (the plants
hide when he is on the pipe). Before the first sighting the cycle is a loop taken from a few frames after the plant spawned
and wrapped at a point with the same height and direction (303, 141 and 237 frames for the three plants); the game's cycle is
not exactly periodic, so this is authored. Sprite palette bits are taken from what the capture drew each tile with.

**Timing of blocks after being hit.** The delay came from the capture, not the rendering: tile memory was saved every 150
frames, so a block Mario hit changed up to 150 frames late. The capture now has `SM_TILELOG` (`tiles.bin`): tile memory on
every frame it changes (31 changes in this run, the first at frame 671). The replay uses it, applied one frame after it is
written: against the emulator's screens, tile memory applied on the same frame gives 5,317,661 of 5,320,070 terrain pixels
equal, one frame later 5,317,917, two frames 5,317,246 (the old 150 frame snapshots: 5,316,470). The remaining 2,153
different terrain pixels are not explained yet. Old captures without `tiles.bin` still work, with the old delay.

**Enemies cut at the view edge (Mario replay panorama, `--persist`).** The capture holds only the part of an enemy inside the
game's 256 by 192 view (the game does not draw the hidden columns and rows), so an enemy entering or leaving at an edge, or
jumping above the top of the view, looked cropped and then popped to the full picture at the switch between captured and
persisted. Now, on frames where an enemy is near an edge and the capture has fewer sprites of it than the game's own draw
routine produces with the camera centred on it (both ways), the full picture from the routine replaces the captured sprites
of that slot (805 enemy-frames in this run, counted per enemy in the report as `frames_swapped_for_the_full_picture`).
Authored: the position is the game's, the picture is complete where the real screen would have cut it.

**Coins and bricks at the end of the Mario replay panorama.** After the card is taken the game swaps the animated background
page (`PatTable_BankSel+1`) for the course clear screen's page (page 94 here, from frame 3820), which holds other tiles, so
the terrain drawn with it showed a placeholder texture for the last 134 frames of the loop. On those frames the replay now
uses the page the game's own rule gives, `PT2_Anim[(Counter_1 & $18) >> 3]`, with `Counter_1` from the capture's RAM log, so
bricks and coins keep animating normally until the loop resets (the report lists `terrain_page_overrides`). The course clear
screen itself (black background, text) is not part of the panorama.

**Colour of idle enemies (Mario replay panorama, `--persist`).** Enemies waiting before they were seen, or continuing after
leaving the view, are drawn by rerunning the game's routine, which leaves the sprite palette bits unset when started from a
spawn-time state; some Goombas came out red instead of tan, and the single stomped frame of one Goomba also skewed its own
map. Every enemy now takes the palette select its tiles had in the capture, pooled over all captured instances of the same
kind (the most common value per tile; listed per enemy as `palette_by_tile` in the report). Para-Goombas stay red because
the capture draws them with that palette.

**The last Koopa (kicked shell) and the pit (Mario replay panorama).** The capture does record the red Koopa's shell sliding
right and falling into the pit at column 140 (the game removes it at frame 3554), but the game's view ends before it gets
there, so the hardware sprites of those frames are not in sprite memory and the shell vanished at the view edge. For a
Koopa in the kicked state (5) the full picture from the game's routine, camera on it, now replaces the missing captured
sprites on those frames, so the shell is drawn sliding on and dropping into the pit until the game removes it. The position
is the captured one; only the missing picture is authored (counted in `frames_swapped_for_the_full_picture`).

## Enemy-only stage construction for other levels (no reference video)

`tools/m5_objects/asset_enemies.py --level <name>` builds the same looping enemy panorama for any decoded level: the level's
object list is copied in by the game's own loader, the game's spawn code places the enemies as a camera scrolls along, and
the game's object routines move and draw them. No run, video or capture of that level is used.

**Underground, World 1-5 (`W105L`, tileset 14), chosen because its enemies are the families already run.** All 13 decoded
entries spawned (Buzzy Beetles, green and red piranha plants, green Koopas, a Venus fire trap) and none was removed by the
game within 600 frames. Terrain colours use the background palette the game's own `Setup_PalData` produced instead of the
decoder's static table (which is only verified for World 1-1; it shows the same pixels where both agree). Checked against
four emulator screens of a scripted Mario drag through the level (not part of the panorama, private): 98.3% and 98.2% of the
playfield pixels equal on the two screens with little Mario, water and coin overlap, 89.1% and 75.0% on the two with water,
coins and Mario in view (those pixels are not separated from sprites). Terrain is therefore plausible but not yet verified
tile by tile for this level. (Superseded: the terrain check above passes for 1-5.)

**Castle, World 1 fortress (`W10FL`, tileset 2), tried for comparison.** All 12 entries spawn (7 Podoboos, 3 Roto-Discs,
a Dry Bones and the Boom-Boom boss). The first version missed the three Roto-Discs: the object is the disc, which starts up
to a radius away from the decoded pivot position, so it was not matched to its entry; matching now allows 96 px for them.
What moves is the game's own code (Podoboos jumping out of the lava, discs orbiting, Dry Bones walking, Boom-Boom hopping)
and the lava animates by the background pages; only one disc per entry is drawn, as the entry produces one object here. The
motion is small on a 2,800 px wide image, so the GIF looks nearly still when scaled down. Behaviour was not compared with a
real run, and the terrain colours have not been checked against the emulator for this level.

**World 1-2 (`W102L`, hills), a first try that was not underground.** 13 of 16 entries spawned; the three pipe Goomba
generators (`CFIRE_GOOMBAPIPE_R`) are generators, not enemies, and have no instance.

Authored, as in the 1-1 panorama: the loop and the respawn puff. Decoded: spawn points, movement and poses (the game's
code). Not shown: anything Mario does, anything the enemies create (fire, micro Goombas), and generators.

**First frame of the loop (levels other than 1-1).** The first castle panorama opened on a frame without a single sprite:
Podoboos waiting in the lava, enemies still entering at the camera's edge and the boss were spawned but not drawn inside the
view yet. For these levels each enemy's life now starts at the first frame where all of it is drawn well inside the view
(between 40 and 208 px across), so every enemy is on screen from the first frame. The World 1-1 panorama is unchanged.

**Dry Bones collapse and get up; stacked view (castle).** A Dry Bones does not die when stomped: the game's hit code
(`ObjHit_DryBones`) only sets `Objects_Var5` to 9 and stops it, and its own routine then crumbles it, holds the pile, rebuilds
it and has it face Mario again. With no Mario in the panorama, an authored stomp (the same two writes the game's hit code
makes, at the 60th frame of its life, once) lets that code show the collapse; the standing up and the walk back toward where
it came from (it faces the parked Mario) are the game's. The lava animates by the background pages (checked in the stills).
Every frame of the castle GIF differs from the one before it (measured); because the panorama is 2,560 px wide, a viewer
that scales it down shows little movement, so `--stack N` also writes the same frames cut into N strips laid one under another.

**Seamless loops for other levels (castle, underground).** The respawn puff looked jarring in these levels, so for levels
other than 1-1 (unchanged) there is no puff and every enemy simply loops. A Dry Bones loops by itself: after the authored
stomp it collapses, stands up and walks back, and its loop ends where it is back at its starting spot, so its restart only
turns it to face its first way again (one authored turn). The loop length is the Dry Bones' (327 frames in the castle); the
other enemies are cut to that length and restart together, so a Podoboo or disc may jump at the restart.

**Loop rework (castle).** The loop is now 640 frames. Dry Bones: the authored stomp comes at about frame 360, so it walks for
six seconds before it collapses, stands up and walks back. Podoboos: measured to jump every 137 to 155 frames in the game;
one jump is held in the lava to 160 frames and repeated 4 times, so the loop has no seam. Roto-Discs: measured to return to
the same place every 160 frames, so the loop is exact. Boom-Boom: its running and crouching, 320 frames chosen where the start
and end poses match (0 px mismatch), repeated twice. The Podoboo hold and the stomp time are authored; the rest is the game's code.

## Loop settings as data, and World 1 enemy coverage

**Loop config.** For levels other than 1-1 the tool measures a loop for every enemy and writes it, with the reason, to
`<level>_loops.json` in the report folder. `--loops <file>` lays a file of the same shape over the measured values, per
object-list entry. The settings are `mode` (`cut`, `cycle`, `own_life`), `start`, `length`, `pad_to`, `reverse`, `phase`,
`flip_x` and `stomp_at`; they are documented in `tools/m5_objects/loop_config.py`, which has no emulator or ROM code, so a
future UI can read and write the same file. `flip_x` mirrors the movement and the picture about the spawn point so the
enemy goes the other way; `reverse` and `phase` are authored too. All three are authored: the game does none of them. A
sprite only partly inside the view cannot be mirrored in a byte and is hidden for that frame. The default settings reproduce
the approved castle GIF frame for frame (compared by hash). Tested by `tests/test_loop_config.py`; the flip, reverse and
phase settings were run once on the castle and looked as expected in stills.

**Coverage of the World 1 levels (enemy-only build, no reference video).** Terrain colours are the game's `Setup_PalData`.
Terrain is checked by the terrain check above.

| Level | Entries | Spawned | Not spawned, and why |
|---|---|---|---|
| 1-2 W102L (hills) | 16 | 13 | 3 pipe cannons that generate Goombas: generators, not enemies |
| 1-3 W103L | 15 | 15 | none |
| 1-4 W104L (water) | 18 | 16 | auto-scroll controller and bonus controller: not drawn objects |
| 1-5 W105L (underground) | 13 | 13 | none |
| 1-6 W106L | 12 | 12 | none |
| Fortress W10FL | 12 | 12 | none |
| Underwater W1UNL | 11 | 10 | auto-scroll controller |
| Alt fortress W10F_AltL | 5 | 1 | auto-scroll controller and treasure-box objects |
| Airship W1AirshipL | 16 | 3 | cannons and Bullet Bills (generators) and auto-scroll: blocked, because the camera is auto-scrolled |
| Hammer Bro levels W1HBA, W1HBB | 2 | 0 | the Hammer Bro does not spawn from the level's object list in this rebuild: blocked |
| King room KNG1L | 1 | 0 | Toad and the King: ending scene, blocked |
| Bonus rooms | 0 | none | no objects |

Known limits: levels with auto-scroll are shown with the same parked camera, so their enemies appear in positions that depend
on the scroll; objects the game removes within the recording (the first Goombas and Koopas of 1-3) loop for a shorter time, so
when the cycles do not divide the loop (up to 2400 frames) they restart with a seam; Mario, projectiles made by enemies and
generators are not shown.

## Enemy-only build, Worlds 2 to 8

Run with `tools/m5_objects/enemy_batch.py`, which runs `asset_enemies.py` for every decoded level that has objects. 181 levels
ran without an error (one name, W504_EndL, is shared by two levels, and the tool picks by name, so only one of them is run).
Terrain colours are the game's own; terrain is checked by the terrain check above. Mario, enemy-made objects and generators are not shown.

| World | Levels run | Entries | Spawned | Not enemies | Beyond level width | Out of list order | Unexplained |
|---|---|---|---|---|---|---|---|
| 1 | 20 | 148 | 119 | 29 | 0 | 0 | 0 |
| 2 | 20 | 154 | 128 | 26 | 0 | 0 | 0 |
| 3 | 35 | 223 | 183 | 40 | 0 | 0 | 0 |
| 4 | 20 | 182 | 157 | 24 | 0 | 1 | 0 |
| 5 | 29 | 250 | 215 | 34 | 1 | 0 | 0 |
| 6 | 29 | 235 | 223 | 12 | 0 | 0 | 0 |
| 7 | 28 | 249 | 217 | 19 | 13 | 0 | 0 |
| 8 | 20 | 266 | 163 | 103 | 0 | 0 | 0 |
| Total (1 to 8) | 201 | 1707 | 1405 | 287 | 14 | 1 | 0 |

Rebuilt 2026-12-17. This table replaces the earlier World 1 table above. Columns: "not enemies" are generators (cannons, Bullet Bills, Rocky Wrench
holes, Cheep swarm events), controllers (auto-scroll, pipe-way, bonus) and scene objects (treasure boxes, Toad and the King).
"Beyond level width" are entries placed past the level's last screen (the end cards of 5-7, 7-7 and 7-9, and 7-7's
Paragoombas): the game spawns by scrolling and the camera cannot scroll that far, according to the decoded level width (not
an emulator test). "Out of list order" is the 4-F2 sideways piranha, which the game never spawns (below). No entry is left unexplained.

Fixes made while diagnosing: dual Roto-Discs failed to match because the matching radius covered only the single-disc kinds;
Boom-Boom is not spawned at its decoded y (4-F2: decoded 624, spawned at 368), so a boss is matched by its column; vertical
levels needed a vertical camera (`Level_7Vertical` and `Level_VertScrollH`); Hammer, Boomerang, Heavy and Fire Bros are removed
unless `Map_EnterViaID` matches their battle; and the game has only five enemy slots and looks at an entry's column once, so
earlier enemies that are still alive can keep a later one from ever spawning. An entry that is missed is now traced a second
time with every other object removed (`spawned_alone` in the report). That recovered about 25 entries in Worlds 2 to 8; in
play, such an entry may not appear if the slots are full. The loop of 5-2 underground is 2400 frames (a seam is possible).
The spawned entries have only been counted, not watched.

### Check in the emulator with a star bot

`tools/m5_objects/star_bot.py` loads a level in MesenCE, drags Mario through every entry with the star timer held (so the
game's own star contact kills what he touches and frees slots) and records which entries appear. It was run on the 14 levels
that had unexplained misses before the "alone" retrace. Of those 29 previously unexplained entries, 20 appeared in the game.
The 5-7 end card was not seen, as expected for a card past the level width. So the retrace with other objects removed agrees
with the game: those enemies do appear once earlier ones are gone.

**Rooms that were wrongly called "camera locked" (2026-12-17).** In 5-2's alternate room (`W5F2_AltL`) and at the far end of
`W80F_AltL` the camera had stopped, and their later entries were reported as untested. The cause was not a scroll lock: Mario
had died (loaded this way he falls into lava in 5-2; in 8-F he dies during the drag), and a dead Mario moves no camera. Watched
in the emulator: `Player_IsDying` is set and `LevelJctBQ_Flag` (the game's sideways lock) and `Level_AScrlConfig` stay 0. The
bot now reruns a room whose camera stopped short, first holding Mario still on load and then also dragging him above the lava.
Result: the camera reaches the end of both rooms, 25 of 26 entries appear in `W5F2_AltL` (the one not seen is a Podoboo, 10 or
11 between runs, and Podoboos keep their slots) and all 22 in `W80F_AltL`. This holds for a Mario who is held and flown by
position writes, not for play.

Limits: Mario is moved by position writes, not played; autoscroll is off; hazards a star cannot kill keep their slots. Not
seen in the earlier run and not retested: a flipped red piranha in `W606_UnderL`, a Podoboo in `W8H2L` and two Cheep swarm
triggers (events, not objects).

### The last two unexplained entries (2026-12-17)

**7-1 maze, the red troopa at the end (rebuild bug, fixed).** The rebuild told the game's spawn routine that a vertical level
was scrolling up while its camera moved down. In vertical levels `Scroll_LastDir` is 1 for down and 0 for up (prg008), the
reverse of what the rebuild wrote, so the game looked for objects above the screen. With the direction corrected the troopa
spawns (without the fix it does not). Sideways levels are unchanged.

**4-F2 bonus room, the sideways piranha (the game never spawns it).** The list has its entries on rows 13, 46, 55 and 47. On
entering an area the game indexes the list by screen (row / 16) assuming it is in screen order (prg005, `PRG005_BEB6`), and
each spawn walk stops at the first entry of another screen. Row 47 is on screen 2 but sits after a screen 3 entry, so no walk
reaches it. The game's own index table, read from the emulator, is the same as the one `spritemine.object_spawn` computes.
Across all levels only one other entry is out of order this way (an auto-scroll controller in `W306L`). The star bot did not
see the piranha either. Summaries now list such entries as `entries_unreachable_by_spawn_walk`.

## Panorama loop seams (fixed 2026-12-18)

Two things made the restart of a panorama visibly wrong.

- **Plants popped.** A plant's cycle (146, 162, 242 or 258 frames were measured in World 7) does not divide the 640-frame
  loop, so the cut fell mid-appearance. A plant now loops from the moment it is out of sight to a later one, holding only
  whole appearances, and stays out of sight until the loop ends (authored). It keeps the recorded timing against the others.
- **Plant infestation levels showed a wrong terrain frame.** `PlantInfest_PatTablePerACnt` has 27 bytes but the game's
  counter wraps at the value stored in front of it (26). The panoramas played the 27th byte. The terrain animation there is
  208 frames, so those levels now loop at 624 frames instead of 640.

- **Short lives stretched the loop.** An enemy the game removed early (walked off, fell) gave the whole loop an odd
  length, capped at 2400 frames, which cut every other object mid-cycle. Such an enemy no longer counts; it starts over
  whenever its recording ends, as before.

Other enemies with no measured cycle are still cut at the loop length and can jump at the restart. Some plants are never
seen in their panorama (the camera is never where the game brings them out); that is unchanged.

## Panorama capture camera (2026-12-23)

The enemy panoramas record each decoded object by running the game with only that object alive, with a camera that cannot let the
game remove it for being off screen. For a horizontally scrolling level that camera used to sit at height 239 (the bottom of the
scroll range) for every object. An object placed higher than the camera's view (a Koopaling in a boss room, fire jets, bolt lifts,
walkers on upper ledges) stayed alive for the whole recording but was never drawn: the game's sprite RAM held no sprite.

`asset_enemies.life_any_camera` keeps the recording exactly as before (camera 239, then the "alone" retry) and only if that recorded
no frame with a sprite drawn, records again with the camera height that centres the object, then with height 0, and uses the first
recording in which the game draws it (`camera_override` says which). An object no camera shows keeps the usual recording. Probe on
37 levels and 483 entries: 397 entries drawn at 239 recorded identically; of 202 entries with no drawn sprite 102 are now drawn
(the six Koopaling rooms, W5 and W7 airship jets, bolt lifts and props, and walkers and plants in 13 levels); 100 are still not drawn
(cannon and bullet-bill generators, water currents, auto-scroll and bonus controllers, end-of-level cards, and the para-Goombas of
7-7 whose position is outside the tried cameras). Fire jets fire in bursts and a Koopaling in a locked room is shown as the game
draws it with the camera fixed; the picture is the game's own sprite RAM, not a reconstruction of a fight.

## Koopaling boss rooms: authored Mario path (2026-12-23)

The game's Koopaling walks toward Mario. The panorama recording parks Mario at the camera's left edge, so in the seven airship
boss rooms (W1 to W7 Airship_BossL, 256 px wide) the boss walked to the left wall and stayed there: in W2 it was within 35 px of the
wall for 1059 of 1500 frames. For this one boss `asset_enemies.sweep_mario_x` moves the parked Mario from 24 px to 194 px right of the
camera's left edge and back, one pixel a frame (340-frame period); every other object keeps the parked Mario. Measured on W2 with the same
1500 frames: 116 frames within 35 px of the wall (64 with a 2 px sweep), x range unchanged (14 to 208). The sweep is authored, not a recording of play.
The 640-frame panorama window is not a multiple of the 340-frame period, so the loop closes with a visible jump of the boss.
Rebuilt: W1 to W7 Airship_BossL into `Library-Fixed4-20261223-114139.work` (distinct frames per loop up from 126/129/160/140/119/160/127 to
132/142/160/145/125/160/128).
