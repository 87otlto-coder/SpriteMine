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

Hoppers (their in-place hops would be decoration, not behaviour), fliers, water enemies, big enemies (their body box is not modelled),
bosses, moving platforms, slopes and one-way tiles (the terrain model treats them as whole rectangles), objects the enemies create (fire,
shells), animated terrain (the room's background is the first frame of the terrain picture), and what an enemy does when Mario is near.
