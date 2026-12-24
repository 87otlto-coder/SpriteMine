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
