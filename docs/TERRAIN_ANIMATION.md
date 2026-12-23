# Animated terrain

The level terrain pictures in the library are one still each. The game animates some background tiles (coins, question blocks,
and in some tilesets water, lava and muncher plants) by swapping a CHR page into the second background half every few frames
(`asset_enemies.animation_pages`: 4 pages of 8 frames, 26 pages of 8 frames in the plant-infestation levels, none in toad houses and
in the airship tileset when its base page is $6A). The enemy panoramas have always played that cycle; the terrain rooms did not.

`spritemine terrain-anim ROM LEVELS LIBRARY OUT --rgb-profile FILE (--reference-dir DIR | --fetch-reference) [--level NAME]`
(`tools/m5_objects/terrain_anim_run.py`, `src/spritemine/terrain_anim.py`) draws each level's terrain once per page of the cycle, as
`level_build` draws the still (decoded grid, the level's CHR pages and palette row), and writes `OUT/bundles/<slug>.pic0` per
animated level: an animbundle/1 folder (frame 0 is the still) plus `scene/scene.json` for the bridge, one full-picture entity
that steps through the pages with the game's own timing (133 ms per step, 532 ms cycle, exactly the cycle length). Part
`terrain-animated`, label `rendered` (decoded tiles drawn with the game's pages; not captured). `OUT/reports/<level>.json` and
`summary.json` list the page cycle, the number of 16 x 16 pixel cells that differ, picture sizes, and whether the library's still
is one of the pages. The library is only read. Levels where no page differs get no bundle (reason in the summary).

Why full pictures: the cycle has at most 4 distinct pictures (26 in the plant levels), so a loop costs at most 26 frames of
about 20 to 55 KB each, far under the bridge limits (4096 frames, 4.9 MB a frame); a scheme of small animated entities over the
animated cells would add scene code for no saving.

## Result on Library-Fixed2 (222 levels, no emulator needed)

139 levels animate (132 with 4 pages, 3 with 3, 4 plant levels with 26), 83 have no animated tiles (for example the toad houses,
the kings' rooms KNG1 to KNG7, W1Airship and W7Airship, CoinShipL, BigQBlock1L, 2L and 8L; the full list is in summary.json of a run), 0 errors, the library still equals one of the pages in all
222. Animated cells per level: 1 to 791. All bundles: 13.8 MB, largest frame 55 KB.

## Verification

The page cycle is the one `terrain_check.py` compares with MesenCE frames: on W101L, W105L, W1AirshipL and W702L (tilesets 1,
14, 10, 9) all 8,966,008 compared pixels are equal. The check does not cover levels without an object list; for CoinShipL the game's
rule for its tileset (base page $6A) gives a still page, as in W1AirshipL, which passes.

Not covered: palette animation (none found), the P-switch, and the unmodelled "random cell" decorations (the picture is the zero-seed map).
