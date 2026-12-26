# Polish pass: what the panoramas and composed rooms now do, and what they do not

Every statement is labelled: proven (measured in the game's code or in MesenCE), authored (a choice made for the panorama), or open.
Nothing here is committed with game data; tests use synthetic frames.

## Proven

- **Airship question blocks and coins do not animate in the game.** `prg030` animation code: tileset 10 does nothing while the background
  page is `$6A`. A per-frame log of `PatTable_BankSel+1` in MesenCE over all 222 levels shows tileset 10 staying on 106 in 28 of 31
  airship levels; only W8BSL, W8T1L and W8T2L swap pages (112, 114, 116). All other tilesets cycle 96, 98, 100, 102 (tileset 5: 26 steps).
  The animated-terrain rooms follow exactly this rule, so a still airship block is the original behaviour.
- **`Level_NoStopCnt` was never counted** by the object harness (`prg008` increments it once per frame). The airship propellers, the fire
  jets and about fifty other animations read it and stayed on one picture. `Rebuild.frame` now counts it.
- **Slopes were never switched on.** `prg008` sets `Level_SlopeEn` for tilesets 3 and 14 (hills, underground); the harness skips that code, so
  walkers passed through slope tiles (the Buzzy Beetles of W2PY_InsideL stood in the floor).
- **Cannon generators never fired.** `OBJ_CFIRE_*` entries live in the CannonFire arrays, which only `CannonFire_UpdateAndDraw` runs. The
  panorama now runs it per generator (camera held at the generator's height: it does not fire above the top of the view).
- **Plants drew in front of pipes in composed rooms.** The composed renderer dropped the sprite attribute "behind the background" (`0x20`).
- **Objects near the top of the 239 pixel view lost their top** (Roto-Discs swinging up from a pivot): 405 entries in 91 levels sit within 48 px
  of it; those that really get that close are recorded again with a centred camera.
- **The Angry Sun** waits until the level has scrolled to its fifth screen (`Sun_WaitFarEnough`), so it never moved in a recording with a slowly
  scrolling camera.

## Authored (labelled as such in every export)

- **Mario's path.** Every object in a panorama sees the same Mario: from 24 to 184 px right of the camera's left edge and back, one pixel a frame,
  period 320 frames (two sweeps in the 640 frame loop), facing the way he moves. Before, he was parked at the left edge, so every object that
  seeks or flees him (Koopalings, Boos, Hot Foots, Thwomps, Lakitus) went left.
- **The Angry Sun starts at its attack column** (screen 5, x 180); what it does from there is the game's.
- **Bob-omb explosions** happen once per loop and are gone in between.
- **Composed rooms** (patrols, plant loops, standing poses) remain authored; the terrain under them is now the rendered animated terrain.
  Scene length: the shortest multiple of the terrain cycle (532 ms, 3461 ms in plant levels) up to 60 s in which every loop is within 8 % of its
  natural speed; if none is, the best one.
- **Seams.** A panorama loop of an object that has no cycle of its own is the 640 frame window of its recording whose end meets its start best
  (`loop_config.best_cut`), where it was the first 640 frames.

## Not done, with the reason

- **W5 four-way cannons rotating.** `CFire_4Way` swaps two 2x2 tile sets (90 and 45 degrees) with a tile change event and fires special-object
  cannonballs. Both need the tile-change path and the special-object draw in the harness; they are not modelled.
- **King cutscenes (KNG1..7).** `OBJ_TOADANDKING` only sets a flag; the scene is `Cinematic_ToadAndKing` (13 sprites, seven poses, text in the
  graphics buffer). It runs on the 6502 core in an experiment but is not part of the export.
- **W6Airship_BossL colours, W7I1L/W7I2L plant places:** not resolved; see the report.

## Pass 3 additions

Proven (by recording, emulator capture or ROM bytes):
- Fire jets repeat every 472 frames (recorded self-similarity, 4 percent of frames differ by a flicker); props every 8 frames; Rocky Wrench cannons in W7AirshipL every 960 frames.
- W6Airship_BossL: a MesenCE capture of 570 frames compared 432 tile cells with 0 differences. The dark teal blocks, orange wall bars and wood floor are the real room. (An earlier comparison covered 0 cells and proved nothing.)
- W7I1L and W7I2L object lists: the raw ROM bytes (id, x, y per object) match the decoded entries exactly, so the plant placements are the game's own data.

Authored (labelled in each loop's `source`):
- A loop of 960 frames (instead of 640) when a long cycle does not divide 640: the longest wait of each such object is held a few frames longer (472 held to 480, 1.7 percent) so that two turns fit the loop. Candidate loops are 640, 960 and 1280 (all multiples of the 320-frame Mario path).
- Composed rooms: a patrol whose natural cycle is over 50 s is sped up to 50 s before the scene length is chosen; this removed the three rooms of 160-200 s.

Not done / cannot close:
- Rocky Wrench (W8AirshipL) and Boom Boom hops (W6F2_AltL) have no exact period in the recording; they keep the best cut. Objects that react to Mario or to the game's random numbers (Boo, Lakitu, Para-Koopa hops) likewise.
- Four-way cannon rotation and its cannonballs, the King cinematic of KNG1L to KNG7L: done in pass 4, below, with the limits listed there.

## Pass 4: sprite bank of the airship tileset

Proven: prg008 writes PatTable_BankSel+3 = 60 only when Level_TilesetIdx is 10, and that index is Level_Tileset - 1 (Giant World, tileset 11 here). The harness (asset_rebuild.py) used 60 for tileset 10, the airship. A MesenCE capture of W8BSL with its real object list shows bank 4 there. Effect: sprites whose tiles live in that bank were drawn from the wrong CHR page in every airship and tank level (the Bob-omb explosion stars looked like red blocks with pink bars) and Giant World levels were drawn with bank 4 instead of 60. Fixed; the 31 tileset-10 and 12 tileset-11 panoramas and three composed rooms were rebuilt.

Not checked: other sprite bank bytes (PatTable_BankSel+4 and up) are set by each object's own routine and were not changed.

## Pass 4: throne rooms

Decoded: the object list of KNG1L to KNG7L is one OBJ_TOADANDKING that only starts the scene. The king, Toad and the pose changes are drawn by Cinematic_ToadAndKing (PRG024), which the harness never called. It is now run with World_Num of the room and Cine_ToadKing set; the 13 sprites repeat a 192-frame pose cycle (measured), so the panorama loops on it. Checked against a MesenCE capture of KNG1L: same sprite rows (camera is the bottom 192 lines of the 432-line room).

Not shown: the dialogue box and its typed text (written to the nametable through the graphics buffer, waits for the A button), Mario, and the world-specific wording. Say so wherever these rooms are shown.

## Pass 4: four-way cannon

Decoded from CFire_4Way and ChngTile_32x32: every 61 frames the generator swaps its 2x2 tiles between the 90 and 45 degree set (tile event at timer $1D) and 32 frames later fires two SOBJ_CANNONBALL special objects (direction CannonFire_Var and the opposite one); the harness now runs SpecialObjs_UpdateAndDraw and BrickBusts_DrawAndUpdate for it and the panorama swaps the cannon block's tiles per frame. Two rooms: W1AirshipL, W5AirshipL.

Not done: no MesenCE comparison of the cannonball trajectories; the composed (Workbench scene) rooms do not model it.

## Staged Thwomps (authored)

W3F1L: each of its three Thwomps drops when a named Dry Bones comes within 48 px of it, then waits and rises as the game does. This is staged, not captured. The motion is the game's own Thwomp routine (wait, fall, ground, 64-frame wait, rise); the only authored part is where Mario is placed for that object's recording: at the Thwomp for 4 frames when the Dry Bones is near, and half a 256 px wrap away otherwise (the game compares only the low byte of the X distance). The data is `tools/m5_objects/staging.json` (object, watch, near, hold, settle per level), the loop's `source` says "authored" and lists the drop frames, and drops later than 260 frames before the loop end are left out so every loop closes at rest. The Dry Bones is not affected (the game has no such interaction). Entries: Thwomp 3 by Dry Bones 5, Thwomp 6 by 9, Thwomp 10 by 12. The composed Workbench room has no Thwomps (walkers and plants only).

## Throne room dialogue (KNG1L to KNG7L)

Decoded: Cinematic_ToadAndKing queues the dialogue box (8 rows) and then one letter every 4 frames through Graphics_Buffer, as nametable writes at $2886 and $28A7. The harness now plays the NMI's part (decodes the buffer after each frame, `src/spritemine/nametable_writes.py`) and the panorama draws those tiles from the game's own font bank ($5E, tiles $80 and up) with BG palette 3 (border 2C, fill 3C, text black). Frames are recorded from tick 1, 960 of them (five turns of the 192-frame pose cycle): the box appears at tick 32, typing ends at tick 531, then the finished message stays until the loop restarts and the box vanishes.

Checked against MesenCE (real object list, KNG1L and KNG6L): the box area (176 x 64 px) matches with 0 differing pixels in 20 KNG1L frames and 16 KNG6L frames. The text is identical for all seven worlds (same decoded tiles, checked by running the routine with World_Num 0 to 6); the game chooses between two messages by Map_Objects_IDs (the "HELP" bubble on the map), not by world. The first message ("the King has been transformed") is shown; the second one, used after the airship, is not.

Authored: the hold on the finished message (the game waits for the A button) and the loop restart. Not shown: Mario (the cinematic does not draw him; the real room shows him standing at the left). No game text or assets are in the repository or its tests (the tests use synthetic bytes).
