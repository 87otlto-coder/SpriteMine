# Creative Loop playback

Creative Loop is an optional authored panorama renderer using the source object's capture poses and decoded terrain. The default `source` mode retains the existing source playback pipeline.

Each creative actor is described by an independent entry in the level's `_loops.json` (`schema: 2`, `mode: creative`). Coordinates are world pixels relative to its anchor. `origin`, `phase`, `motion.offsets`, `motion.phase`, `animation.frames`, `animation.phase` and `lifecycle` can all be edited as data. Animation frame numbers select the source capture's OAM poses; they are reproducible against the same verified ROM and decoder. All movement, timing and lifecycle are authored in provenance, including reversed source motion and retimed pose art.

- `patrol` uses one-pixel horizontal steps, stops before an unsupported edge or wall and returns to its origin. The ROM's tileset floor threshold table supplies a conservative whole-cell collision model. Bounds describe the body relative to the actor anchor. Both feet must be supported at every step. Facing mirrors the source sprite about the actor anchor when it changes direction.
- Unclassified actors use a reversible contiguous source motion/pose clip. Plants use a longer clip to include their travel. The roulette selects a source cycle and retimes its art for the scene clock. The chosen motion and timing are authored.
- Respawn is independent per actor. The lifecycle has `active_ticks`, `hidden_ticks`, `puff_ticks`, `respawn`, and an optional phase and `puff_offset`. A respawn begins its motion track again at the anchor. A puff can play at the outgoing and incoming positions. Setting puff ticks to zero disables the effect; without a hidden interval an immediate authored reset is visible.
- A scene duration is an exact common multiple of every movement, animation, lifecycle, terrain animation and export-sampling clock. Invalid requested durations and common multiples above 2,400 ticks are refused. The exporter samples up to 16 possible starting phases and selects an actual low-change transition as its authored edit point (`scene_phase`). Every actor state and the fully rendered frame are checked at that phase and one full period later before GIF export. The last exported frame is one sampling interval before wrap, so normal per-frame changes remain visible. The recipe can also supply its own phase.

Creative rendering converts OAM pixels to local actor coordinates once, then places them directly on the world canvas. The source viewport is used for pose discovery only. The game may omit parts of a sprite during its source capture; this does not reconstruct missing poses or projectile children. The terrain model is conservative and does not implement slope shapes, dynamic platforms, hazards or inter-actor collisions.

## Headless use

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
python tools\m5_objects\asset_enemies.py 'F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip' F:\Dev\ROMMAGE\OUTPUT\SMB3\Levels-20261213-231924\levels F:\Dev\ROMMAGE\OUTPUT\SMB3\Library-20261218-010043\sprites F:\Dev\ROMMAGE\OUTPUT\SMB3\CreativeLoop-W101L F:\Dev\ROMMAGE\REPORTS\CreativeLoop-W101L --level W101L --mode creative --every 4 --fetch-reference --rgb-profile F:\Dev\ROMMAGE\FIXTURE\SMB3\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin
```

Pass `--loops` with the generated, edited level JSON and a new output/report directory to rerender. The batch renderer accepts `--mode creative` and unified `library build` accepts `--panorama-mode creative`. A unified library built from the creative stage retains the complete recipe in `loops.json`, labels its panorama `composed` and records authored movement in provenance. `library audit` distinguishes exact creative clock closure from unresolved source cut tracks. Visual acceptance continues to require reviewing the rendered animation, including intentional lifecycle changes.

## Private local validation (2026-12-18)

Generated four playable GIFs from the verified ROM. All 30 rendered actor states and the complete rendered frame matched exactly at the chosen export phase and one full scene period later. World 1-1 included seven terrain-aware patrols and three respawn lifecycles. The measured GIF wrap transition was below the largest internal transition in every sample.

| Level | Actors | Scene ticks | Wrap changed pixels | Largest internal change |
| --- | ---: | ---: | ---: | ---: |
| W101L | 15 | 128 | 0.4669% | 0.6371% |
| W7I1L | 7 | 1,664 | 0.2473% | 0.5642% |
| W7I2L | 6 | 1,664 | 0.5213% | 0.7636% |
| W5T2L | 2 | 64 | 0.1661% | 5.5351% |

The prior W5T2L export had a 5.5477% wrap. The authored phase places its current wrap on a lower-change transition; the large internal visual change still exists. First-frame visual samples were inspected locally. The prior World 1-1 Source GIF and the new default Source GIF had identical SHA-256 hashes. The Creative Loop batch, direct and recipe-replay World 1-1 exports also had identical SHA-256 hashes. Unified assembly of that batch verified all 173 files, preserved authored provenance and reported clock closure for all 15 actors. The ROM ZIP SHA-256 was unchanged.

### Full 201-panorama validation

The complete independent Creative Loop batch succeeded on all 201 existing panorama levels. `validate_creative.py` decoded all 3,864 GIF frames, checked the total exported durations, infinite repeat flags, per-actor clocks and rendered closure evidence, and verified that every recipe had authored provenance. All 201 passed. The 1,405 rendered actor instances include 195 terrain-aware patrols and 100 respawn lifecycles. Of 1,707 decoded object-list entries, 302 did not spawn an instance (287 existing controller/non-enemy classifications, 13 beyond level width, one blocked, one out-of-order). Twenty-six panoramas have no rendered actors. There were zero unexplained missing entries in the existing batch classification.

No GIF had a wrap transition larger than its largest internal transition (previous Source library: 86). Seventy-one wraps changed zero pixels, the median was 0.1358%, and the largest was 1.5090% (W302L; internal maximum 1.7128%). Last/first/second-frame contact sheets from the ten largest wraps were visually reviewed; expected background animation and authored respawn changes are visible. This establishes the measured wrap conditions across the full baseline library; a complete human review of every actor action throughout every GIF has not been performed. The original Source cut-track measurements remain valid for Source playback.

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
python tools\m5_objects\validate_creative.py F:\Dev\ROMMAGE\OUTPUT\SMB3\CreativeLoop-All201-20261218 F:\Dev\ROMMAGE\REPORTS\CreativeLoop-All201-20261218 F:\Dev\ROMMAGE\OUTPUT\SMB3\Library-20261218-010043\catalog.json F:\Dev\ROMMAGE\REPORTS\CreativeLoop-All201-Validation-20261218.json
```
