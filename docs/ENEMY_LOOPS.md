# Composed enemy loops (walkers and plants)

Status: authored (`composed`), never captured behaviour. Hoppers, fliers, water enemies and everything else are not part of this
export; they are listed in the per-level report with the reason.

## What it makes

`spritemine enemy-loops ROM LEVELS LIBRARY OUT --rgb-profile FILE (--reference-dir DIR | --fetch-reference) [--level NAME ...] [--jobs N]`
(runs `tools/m5_objects/enemy_loops_run.py`, so it needs a source checkout) writes, into a new folder `OUT`:

* `bundles/level_composed_<id>.pic0/` one bridge bundle per level that has something to compose: `bundle.json` (animbundle/1,
  `source.part` = `composed`, one frame: the decoded terrain picture), `scene/scene.json` and `scene/data/*` (a ScummBucket
  compiled scene, format version 5, `extra.composed_scene` names it).
* `reports/<level>.json` one row per level entry (verdict, platform, cycle, seam test, or the reason it was left out) and
  `summary.json` (counts over all levels).

The ROM and the library are only read.

## Rules

* **Walkers** (name has GOOMBA, KOOPA, TROOPA, DRYBONES, BUZZY or SPINY, and none of PARA, FLY, WING, FIRE, EGG, BIG, TWIRL,
  KOOPALING, CEIL, FLIPPED) patrol the whole platform they stand on, turn at walls and ledges, never fall, are never removed and never
  respawn. The platform is the run of ground under the middle of the 12x16 body box on the decoded terrain grid, with no wall in the
  box (the game's own red Koopas turn on the same ledges: in 1-1 the computed ranges equal the range the game walked, 95 px and 15 px).
  A platform under 32 px is a standing pose.
* **Speed and poses are measured** from the game's own recording of that enemy (`asset_enemies.life`, the one-enemy run on the 6502
  core): the walk cycle, the pixels per frame and the art. Native left and right art is used when both were recorded, else the mirror.
* **Plants** (PIRANHA, VENUSFIRETRAP) repeat the shortest window of their recording that starts and ends on the same picture and
  position; no such window means skipped.
* **One pixel jitter** between the recorded sprite and the object position (the object moves half a pixel a frame, the camera one)
  is removed: equal art takes the x offset it has most often.
* **Independent loops.** Each enemy is its own entity (`foreground-NN-name`, so the Workbench shows it in the Foreground track) with its
  own phase (entry number x 0.37 of its cycle). Its cycle is stretched, by a few percent at most, to a whole divisor of the scene length,
  and the scene length is chosen (120 to 300 s) so every cycle fits. The Workbench wraps the whole scene at its end; because every cycle divides
  it, the wrap is an ordinary step.
* **Seam test** (`enemy_loops.seam_test`, run for every looping entity): the state at `t` equals the state one cycle later at 400 times, and the
  wrap from the last millisecond to the first looks like an ordinary step. Results are in each report row and the summary (`seam_passed`,
  `seam_failed`).

## Not covered

Big enemies (their body box is not modelled), bosses, the airship and four-way cannons the panorama walk never spawns (no recording), slopes and one-way tiles (the terrain model treats them as whole rectangles), objects the enemies create (fire,
shells), animated terrain (the room's background is the first frame of the terrain picture), and what an enemy does when Mario is near.

## Hoppers, fliers, swimmers, jumpers, platforms (composed families)

Everything that is not a walker or a plant is planned by `spritemine.composed_families` from the game's own recording of the object (its
routine on the 6502 core, with the authored Mario path of the panoramas). The recordings are written once per level by
`tools/m5_objects/dump_batch.py` (`asset_enemies.py --dump-frames`, a private gzip pickle of the closed-loop frames) and read by
`enemy_loops_run.py --frames DIR`. Without `--frames` only walkers and plants are composed, as before.

Families (by object name, `classify`): fixed flier, cannon, chaser, hopper, platform, jumper, swimmer, thrower, other. Boss objects and
controllers or spawners that draw nothing of their own stay out, each row saying which. One rule per object, tried in this order:

1. **cycle**: the recording closes by itself (`best_window`: the shortest repeat holding for 90 percent of the loop, at least 24 frames;
   or `wrap_closes`: last frame to first is an ordinary step, or both are out of sight). Decoded.
2. **stride** (hoppers, swimmers, jumpers and chasers that cross): `find_stride` finds the most common repeat in the recording where
   the picture, height and vertical speed come back and x has moved one way (a hop, a stroke). That one recorded stride is repeated
   from one end of the object's region to the other and back, pictures mirrored on the way back unless the recording has the other
   direction itself. The stride (length, dx, arc) is decoded. The region (hoppers: the platform they land on; jumpers and swimmers:
   the unbroken run of liquid in their row, from the tile grid; others: the free air their recording covered), the turns, the number
   of strides per leg (at most 320 px each way, at least 48) and the phase are authored.
3. **pingpong**: a path that does not repeat (a Boo following the authored Mario, a red Paratroopa) plays forward for at most 360
   recorded frames and then backward, pictures turned. Authored closure.
4. Anything else: a still (labelled "does not move in its recording") or nothing, with the reason.

Checks per object (`check_cycle`): solid-tile overlap not above the recording's own overlap by more than 2 points, swimmers and
jumpers inside liquid (jumpers may leave it only upward and return), hoppers touching ground at each landing. Art drawn behind
the background (OAM priority bit) is split into a front and a `-behind` layer with the terrain occlusion mask, as for plants.

The scene length is still chosen from the walkers and plants alone (so their loops are unchanged); the other loops are fitted to the
scene or to a whole multiple of it up to 60 s, and strides adapt their leg length to the scene. Boos are recorded for composed rooms
with Mario authored 96 px above the floor (the panoramas keep him on the floor, which put Boos inside the floor row); the row says so.
Not included: objects without a recording (airship and four-way cannons), bosses, and the spawned shots of cannons other than bullet
bills and Rocky Wrenches.

### Full run over the 222 decoded levels (Fixed8 library, recordings `Library-Fixed9-dumps-all-*`, composed folder `composed8-20261224-130412`)

134 rooms composed (11 levels have no object list; the rest have only excluded or unrecorded objects). 1235 loops, all
passing the seam test. Per family, composed rooms hold: fixed fliers 241 of 253, chasers 154 of 160, hoppers 97 of 135, platforms 82 of 116 (33 stay
still because the game's platform waits for Mario), jumpers 92 of 93, swimmers 50 of 55, throwers 32 of 32, cannons 76 of 171 (81 have no recording,
below). Walker and plant entities are byte-identical to the previous run (a scene that is longer is a whole multiple, so the old scene is its first
part). Known gaps: airship and four-way cannons, big enemies, and the shots of cannons other than bullet bills and Rocky Wrenches are not recorded by
the panorama walk (96 objects "no recording"); 131 of 853 new loops differ from the recorded speed by more than 8 percent because no scene up to
60 s fits every loop of that room; 137 loops overlap solid tiles in half of their frames or more (Rocky Wrenches popping out of their hatch,
Rotodiscs, Boos, which the game also lets pass through terrain).

### Review fixes after the PR 108 run (camera, turnarounds, shots, objects the decode cannot place)

- **Dives cut at the bottom.** The playfield is 192 lines; the game hides sprites below it. A recording whose fixed camera sat too high lost the lower
  sprites of a Thwomp drop or a flying Paratroopa (W5F1L: 3 of 6 sprites; W7I2L: the Paratroopa left the picture). `asset_enemies._lift_camera`
  records such an object again with the camera moved down (at most to 239) until its lowest sprite is on line 160; walkers, plants and Podoboos keep
  their camera. Authored camera, game behaviour unchanged. Objects with a sprite below line 176 in some frame: 136 before, 84 after (no Thwomp left).
- **Hops played backwards.** A path that does not repeat used to play forward and then in reverse, which runs gravity backward (a Fire Snake landed
  head first). A path with two or more hops now uses `turnaround_plan`: its first `c` frames, then the same frames mirrored in x, both in forward time.
  Authored closure, labelled `turnaround`; it starts from the first state that recurs, and where the recording sits in solid tiles itself the solid-overlap check is not applied. Composed rooms: reversed play 122 rules before, 84 after; turnaround 59; still 97 to 76. The paths without a matching cut still use the reversed play (rule `pingpong` in each room's report).
- **Cannon shots.** The recording camera used to hold at the generator, so the game removed a shot 256 px away. It now follows the shot (3 px a frame
  at most, authored) up to the end of the 640-frame recording (W801L bullet: about 750 px). Composed rooms keep the repeating shots recorded with a held
  camera (`dump_batch.py --no-follow-shots`).
- **Boo in terrain.** A flier that overlaps solid tiles in half its frames is trimmed to its longest clear stretch (120 frames or more); with none it
  is kept as recorded.
- **Objects the decode cannot place.** `enemy_loops.undecoded_spot`: an entry beyond the last decoded column (W707L: 4 screens decoded, object list to column
  104) or a plant on an empty tile is left out of recordings, never moved. Open question: whether the W707L layout decode is truncated.

### W707L: object list pairing (found after PR 109)

The ROM's map tables point 19 map nodes at the layout W707L ("7-7 outside", a 4-screen stub of 45 layout bytes): World 7 with its own list (`W707O`, one end card)
and 18 World 8 nodes with the list `W8HBO`, which holds a 7-screen level's objects. The decode is not truncated; `object_lists[0]` was simply the World 8 list.
`enemy_loops.object_list_for` now picks the list whose objects fall inside the decoded map. Scan of all 222 levels: 15 have more than one list, one (W707L) has
objects other than an end card beyond the map. The real 7-7 content is the alternate layout `W707_MainL` with `W707_MainO`.
