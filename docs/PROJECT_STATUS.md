# SpriteMine project status

**M1 OWNER-ACCEPTED — 2026-11-23.** The project owner has accepted the working creative-production milestone: a 2,816×432 stationary World 1-1 panorama and 144-frame / 5.76-second looping export, with 51 background animation tracks, the original goal roulette, three Piranha Plants and 11 other enemy actors (66 tracks total). Rebuilds and GIF-to-PNG frame equivalence were verified privately; Windows CI on merged PRs #28, #29 and #31–#34 passed. **This is creative acceptance, not exhaustive native pixel verification.** Randomized clouds, certain renderer approximations, native-per-region validation and exact enemy behavior remain optional fidelity improvements. Historical sections below reflect progress at their original dates and may say "not accepted"; this current owner decision supersedes that status. **M2 creative audio catalog accepted 2026-11-27; native Windows GME DLL validation pending. Active milestone: M3 unified asset library (PR #40 merged 2026-12-13; implementation continues).**

**Historical branch status (2026-11-23; superseded by the owner acceptance above):** PRs #29 (compositor), #31 (World 1-1 source compiler) and #32 (ROM-derived roulette) have been merged into `main` with successful Windows checks. Full-width 2,816×432 original-source GIF export is working and was tested on the user's private ROM; **M1 was then still unaccepted** due to unresolved random clouds, broad native validation and enemy animation. [Full M1 acceptance](creative/SMB3_WORLD11_FULL_LEVEL_M1_ACCEPTANCE.md) defines the goal; PR #27 remains only an older bounded prototype. Prior sections below chronicle development and may refer to those PRs as draft.

**Updated: 2026-11-22 — owner-approved creative production realignment.** GitHub is authoritative. This file distinguishes merged code, unmerged evidence and actual creative outputs.

## ROM to ScummBucketBridge for three games (2026-12-27)

`spritemine bundle build` exports Super Mario Bros. ([SMB1.md](SMB1.md)), Tetris (Tengen) ([TENGEN.md](TENGEN.md)) and Super Mario Bros. 3
([ANIMBUNDLE.md](ANIMBUNDLE.md)) from their ROMs. For Super Mario Bros. 3 the build now includes split sequences, stills and the rooms with composed enemies
and animated terrain. Run on the project PC: all three opened in ScummBucket; Super Mario Bros. 3 took 71 minutes and matched
the combined export of 24 December (174 objects, 222 levels, 139 animated rooms, 85 sounds), except 201 panoramas (optional) and the enemies of W707L.

## Animated-asset bundle export (2026-12-21, feature branch)

`spritemine bundle export` writes captured sprite sequences from a finished library as `animbundle/1` folders for the
ScummBucket bridge ([docs/ANIMBUNDLE.md](ANIMBUNDLE.md)). Automated: 4 synthetic tests. Run once on the PC library
(Cheep-Cheep Hopper): frames match SpriteMine's own APNG pixel for pixel. Not covered: the longer "reel" with once-seen poses,
verified loops, any non-sprite section.

## Tkinter Workbench (feature branch)

The owner selected Tkinter and the ScummBucket Explore, Create and Export workflow. The initial native Workbench integrates the verified ROM-only library, editable authored layers, project JSON and scene exports. See [WORKBENCH.md](WORKBENCH.md) for scope, launch and validation.

## Creative quality (2026-12-18, feature branch)

ROM-only library preparation now discovers the installed emulator and audio library, derives the validated RGB profile, acquires the pinned reference, and captures a fresh World 1-1 graphics frame. A clean full build completed all stages, and the final assembly from its own generated intermediates verified 1,313 catalogue entries and 2,007 files with no missing stages or verification problems. All previous catalogue IDs are retained, and the 201 Creative Loop panoramas passed the complete closure and seam audit. See [UNIFIED_LIBRARY.md](UNIFIED_LIBRARY.md) and [CREATIVE_LOOP.md](CREATIVE_LOOP.md).

The direct world-map stage now decodes and renders all eight original overworld backgrounds from the verified ROM. See [WORLD_MAPS.md](WORLD_MAPS.md) for byte comparison, package parity, and the remaining native screenshot and runtime-state validation.

The unified library adds a read-only quality audit and optional hash-verified map package imports. Local evidence and the reproduction command are recorded in [UNIFIED_LIBRARY.md](UNIFIED_LIBRARY.md). The optional [Creative Loop engine](CREATIVE_LOOP.md) adds editable independent authored actor clocks and verifies exact wrap closure. Source panorama cuts and native game-specific spatial closure remain separate open evidence.

## Status as of 2026-12-17 (M4 headless coverage, all merged to `main`)

Numbers below come from the merged PR descriptions and the docs linked in each row; emulator results were produced on the project PC (MesenCE 2.2.1) and are private. Nothing here claims complete coverage.

| Area | PRs | State and evidence | Not verified or open |
|---|---|---|---|
| Sprites | #48-#51, #68 | 112 of 147 object ids placed in built maps captured (the other 35 are 5 that draw nothing and 30 spawn-code instructions with no art). All seven Mario suits including Kuribo's shoe. 9,946,051 of 9,946,051 compared sprite pixels equal the screen over 392 emulator runs. [SPRITES.md](SPRITES.md) | Pixel check covers front-most pixels only; poses never seen on a compared frame are unchecked; a pose is not claimed to be a complete character. |
| Levels: maps, enemies | #52-#60, #65 | Terrain for 222 maps matches the game's tile memory. Enemy-only panoramas and object lists for Worlds 1-8 (1,707 object-list entries; per-level spawn counts in [LEVELS.md](LEVELS.md)); Hammer Bros, end cards, star bot. | Some entries do not spawn and the cause of a few is unexplained (see LEVELS.md). Object placement is not compared with gameplay beyond World 1-1. |
| Levels: terrain check | #65, #69 | 195 of 202 levels with objects pass: every compared pixel equal (319,747,007 of 319,747,007), 448,378 of 495,216 map cells seen. Palette changes: no captured frame changed the background palette. P-switch: 33 levels match while it runs (82,486,419 of 82,486,419 pixels). | 7 airship intro maps stay partly seen (477 of 1,296 cells): the game scrolls to one point and loads the airship. Palette-recolouring code (wand grab, end card, coin ship glow) is a static finding from the disassembly, not triggered in a capture. The panoramas do not model a running P-switch. |
| Levels: links | #64, #66, #70 | Header, pipe, door and exit decoding for all 222 maps, plus the 151 unreached layout blocks (40 non-trivial). MesenCE probe: 272 pipe and door entrances, 247 match the decoder, 0 differ, 25 not entered. 105 in-level transit pipes probed: 77 ran, 28 did not; the decoder names no far end, so "match" there only shows the pipe ran. A replay of the owner's World 1-1 recording confirmed both pipe trips. [LEVEL_LINKS.md](LEVEL_LINKS.md) | A match shows what the game does at the entrance, not that a player can reach it. Unentered: 7 Big [?] return pipes, 3 pipes under bricks or munchers, 3 ceiling pipes, 10 doors with no floor, 1 P-switch door (W7F1), the coin ship pipe, 28 transit pipes. Reasons in LEVEL_LINKS.md. |
| Audio | #61-#63, #67 | Loop settings as JSON (`audio_loops.json`), all labelled `captured`. Native Windows GME check passed 2026-12-16 (libgme 0.6.6 x64). `spritemine.apu_trace` runs the ROM's sound engine on the 6502 core and logs APU writes; exact loop periods were found for all 27 music requests (PR #67 writes them into the loop settings as source `apu-trace`); 26 of 27 agreed with the earlier marker-based catalog, and the Ending Theme is 3,072 frames (markers had inferred 3,073). `p_meter` needs a request every frame and now renders audibly. `$90` is requested by no file in the pinned disassembly and is labelled unused. The owner listened to the loops and found them fine (informal, not per asset). [SMB3_AUDIO_CATALOG.md](audio/SMB3_AUDIO_CATALOG.md) | Nothing is `decoded`: note events are not extracted ([NOTE_EVENTS_SCOPE.md](audio/NOTE_EVENTS_SCOPE.md) is scoping only). No per-asset listening review. |
| Old PR triage | closed #19-#25 and #27 (superseded; branches kept); #4 and #30 parked | PR #4 (PySide6 CHR browser) is the starting point for the UI; PR #30 is the MesenCE flight recorder. | Both stay open drafts, unmerged. |

**Open items.** Desktop UI (M5; first version: pick a level, edit loops and direction, export, with loop settings kept as JSON). Note-event extraction for audio. The unentered link entrances and 28 transit pipes above. The 7 partly seen airship intro maps (blocked by the game, not by the tools). Updating the sprite and level libraries from `main` when the owner wants a fresh build. Unifying the separate stage libraries into one searchable library is done by `library build` ([UNIFIED_LIBRARY.md](UNIFIED_LIBRARY.md)); first full run on the project PC 2026-12-17. The full-size viewer page has not been checked.

## M4 direction (proposed 2026-12-13)

Jason approved broadening headless extraction toward all SMB3 assets instead of starting the desktop UI now; the UI is M5. Ordered work packages, gates and the coverage inventory method are in [M4_FULL_GAME_COVERAGE.md](M4_FULL_GAME_COVERAGE.md). Package 1 (one-command library build) is in a separate code PR. Nothing in M4 is complete yet and no coverage is claimed.

## M4 package 2: asset inventory (2026-12-13, awaiting acceptance)

`spritemine.inventory` accounts for every ROM byte, byte-verifies all non-fill PRG bytes against the pinned disassembly and reports measured coverage: 89.60% of PRG data bytes have a class (part of it by keyword guess), 63.07% are parsed by a decoder (31.15% before level maps were counted) and no metasprites are reconstructed. Details, commands and gaps: [INVENTORY.md](INVENTORY.md). `spritemine.level_build` builds terrain maps for all 221 level blocks that the ROM pointer tables reach; all 222 maps have tile memory identical to the game in MesenCE and match it pixel for pixel over the frames compared. See [LEVELS.md](LEVELS.md). World 1-1's decoded object list is checked against normal play: all 15 entries were placed by the game at the decoded tile (piranhas centred 8 px right) and are drawn with library poses; movement and other levels are not checked.

`tools/m4_sprites` captures sprites from MesenCE and rebuilds them from CHR ROM: 112 of the 147 object ids placed in built maps (of the other 35, 5 draw nothing and 30 are spawn-code instructions with no art of their own), all seven Mario suits including Kuribo's shoe, climb, slide, statue and death poses, enemy hit states reached in play, and captured-sequence GIF/APNG exports, with every compared sprite pixel matching the screen. Poses are not claimed to be complete characters. Details and gaps: [SPRITES.md](SPRITES.md).

## CURRENT PRIORITY — M3 unified asset library and composition (PR #40 merged 2026-12-13; implementation continues)

M1 is owner-accepted (merged). M2 creative audio catalog is owner-accepted (merged through PR #39); its technical closure still needs a native Windows GME DLL smoke test, which is **headless, CLI only, with no GUI** (see the [catalog runbook](audio/SMB3_AUDIO_CATALOG.md)). The first M3 deliverable, the unified private asset library (PR #40), is merged into `main`. The sections below are dated history.

SpriteMine is now a **creative asset extraction/composition/animation/audio production kit**. The first deliverable is an **owner-accepted, full 176×27-cell two-dimensional World 1-1 panorama and independently animated GIF**, constructed from usable SMB3 assets with independently moving elements and an editable/reproducible composition recipe. Browse, extract/capture, compile, animate, preview and export **headlessly before UI**. See [product direction](PRODUCT_DIRECTION.md) and [new creative roadmap](ROADMAP.md). This supersedes historical research-first or UI-first orders below.

**Milestone 1 status: COMPLETE BY OWNER ACCEPTANCE (2026-11-23).** The first full-width ROM-derived scene was extended to include all documented World 1-1 enemies and its original roulette; the final private export has 144 temporal frames. Some parts remain creatively approximated and full native equivalence is not claimed.

**Then:** milestone 2 audio capture/trim/loop/export WAV (music + SFX); milestone 3 reusable asset/project catalog and additional exports; milestone 4 Windows PySide6 UI wrapping proven workflows.

**Relevant unmerged code:** [PRs #21–#25](https://github.com/87otlto-coder/SpriteMine/pull/25) include headless Mario/sprite and World 1-1 background/PPU research. On 2026-11-22 the owner reported **61 local tests passed** on PR #25's accepted implementation and the actual offline verifier returned **13 frames / 638,976 native RGB gameplay pixels / zero mismatches** for a bounded World 1-1 bonus room; prior CPU/CIRAM validation passed 104 frames. These results are genuine but narrow technical evidence, **not a rendered animated stage** and **not merged main features**. Use whichever tested modules shorten the GIF-production path; do not deepen PPU or full-level research without a specific creative blockage. [Static PySide6 PR #4](https://github.com/87otlto-coder/SpriteMine/pull/4) is also unmerged and intentionally deferred until the production pipeline is proven.

**Next engineering output:** extend the existing full-stage GIF with real source-derived enemy motion, beginning with Piranha Plants, and run broad-scene visual QA. Review the GIF itself for composition, alpha, authentic palette, independent motion and seamless loop; save private local files under `F:\Dev\ROMMAGE\OUTPUT` and QA under `REPORTS`. Preserve original ROMs/captures under `FIXTURE`.

## Merged baseline — main

**Phase 0 foundation: implemented, tested and merged via PR #1 (2026-11-09).**

- Read-only iNES 1.0 .nes and single-ROM ZIP parsing, mapper and PRG/CHR checks.
- ROM SHA-256, PRG/CHR offsets, deterministic manifests, raw 2bpp 8x8 tiles and 8 KiB CHR bank exports.
- Synthetic Python tests and an opt-in user-local SMB3 PRG1 ROM integration test.
- GitHub Actions main Tests workflow is Windows-only (Python 3.11/3.12), most recently passing in run 43105552063. No copyrighted game data is present.

Verified private ROM SHA-256 (of the uncompressed NES member, not the ZIP file): 4377a7f5e6eb50bdd2ac6f249bf1a7085500aca8eb41f38545c3a2731c51a579. Mapper 4, 256 KiB PRG / 128 KiB CHR, 16 CHR banks / 8,192 raw tiles. Raw tiles do not automatically identify game actors.

**Still not accepted or merged on main:** desktop browser, live emulator adapter, character/sprite inspector and audio catalog. The source-level compiler, 2D composition engine and first full-width GIF builder were merged through PRs #29, #31 and #32, but M1 visual acceptance remains open.

## Unmerged code and independently reported evidence

| Work | Where it lives | Evidence and remaining limit |
|---|---|---|
| Static CHR explorer | [PR #4](https://github.com/87otlto-coder/SpriteMine/pull/4) -> main | PySide6 ROM/CHR bank/tile browser and export; native UI validation is not fully recorded in the PR |
| Emulator capture feasibility | research/smb3-emulator-feasibility (research base) | Real PRG1 CHR/OAM/palette/MMC3 phase probes, RGB reference tests; no stable production adapter |
| Three-pose A/B/A graphics proof | [PR #5](https://github.com/87otlto-coder/SpriteMine/pull/5) merged into research/smb3-emulator-feasibility, **not main** | On owner's Windows MesenCE slot 1: standing 138+118, walking-right 138+118, rising-jump 194+62 out of 256 pixels per pose; repeated enabled RGB and CPU input verification |
| Contiguous short timeline | [PR #6](https://github.com/87otlto-coder/SpriteMine/pull/6), merged into research/smb3-emulator-feasibility (not main) | Three real consecutive frames 448385–448387, same 16x16 Mario RGBA pose held for three frames. A complete walk/jump cycle is not yet proven |

The real graphics observations are supported by locally held source state, captures, comparison reports and hashes and are **not reproduced in public GitHub CI**. They should be preserved outside this public repository. Do not claim all sprites, all animations, hardware priority/overflow, level decoding or audio are complete.

## Repository health and CI policy

- [PR #7](https://github.com/87otlto-coder/SpriteMine/pull/7) merged 2026-11-11: storage/evidence retention guidance and removal of redundant feature/research push test triggers.
- [PR #8](https://github.com/87otlto-coder/SpriteMine/pull/8) merged 2026-11-11: Actions incident record and **Windows-only** hosted CI policy.
- Incident source was primarily accumulated browser-build artifacts in another repository (mk-dos-archive); SpriteMine main Tests currently has no artifact upload.
- Research Windows CI migration [PR #9](https://github.com/87otlto-coder/SpriteMine/pull/9) and full-Lua syntax follow-up #12 passed hosted Windows and merged into the research base. Graphics #5 and animation #6 inherited the same Windows policy (maintenance PRs #13/#14), preserving synthetic Lua/MMC3/CHR/RGB tests. GUI #4 inherited Windows-only Qt checks (maintenance PR #11) and is mergeable but remains open for remaining native UI acceptance.
- An old duplicate artifact-policy workflow run is queued even though later authoritative main runs succeeded; do not conflate the stale queue with current main CI failure.

## Next engineering decisions (current, supersedes earlier research/UI-first plans)

1. Build a **headless browse → extract/capture → stage composition → animated-GIF renderer** using existing CHR and native art/frames. Create the smallest recognizable World 1-1 section with a fixed camera and two independent animated objects.
2. **Open and inspect the actual GIF.** Fix visual issues, alpha, palette and loop seam; preserve a deterministic editable composition recipe, source labels and private output hashes. Milestone 1 is not done until this is successful.
3. Start **music/SFX audio extraction** only after stage GIF acceptance; deliver playable WAV outputs and a looped music example.
4. Build reusable asset/project organization from proven creative exports; then finish native GUI acceptance/integration for PR #4 and build the Windows application.
5. Keep Windows-only CI, source immutability and copyright safeguards. Review/test and integrate only the useful portions of unmerged research PRs #21–#25. New deep ROM/PPU research requires a specific GIF/audio output blocker and a smaller alternative check.

See README.md, docs/ROADMAP.md, docs/ACTIONS_INCIDENT_2026-11-11.md and research runbooks on their respective branches.

## Headless composition engine candidate

The local composition branch adds a recipe-driven PNG/GIF renderer and
terrain-aware motion tracks. Windows verification covers synthetic inputs and
exports. See the [scene composition guide](creative/SCENE_COMPOSITION.md).
[World 1-1 acceptance](https://github.com/87otlto-coder/SpriteMine/pull/28) remains open.

## First source-driven World 1-1 main-area build (draft PR #31)

[Draft PR #31](https://github.com/87otlto-coder/SpriteMine/pull/31), based on
PR #29, adds a private-ROM-only headless compiler for the full 176 × 27 logical
World 1-1 canvas, a frame-local PPU/palette-aware metatile renderer, version-1
private scene recipes, source provenance and visual reference tests. The ROM,
extracted artwork and independent game captures stay out of GitHub.

Local private verification on 2026-11-22: 15 Python tests passed; a bounded
pipe-floor screenshot crop matched 7,680 / 7,680 displayed pixels; a compressed
recording of the late-pipe scene put 45,758 / 46,176 compared pixels within 50
RGB units per channel (mouse excluded); the goal black/sky silhouette matched
4,960 / 4,960 classified pixels. **Only the first result is an exact screenshot
pixel check.** The video-derived checks are approximate and must **not** be
counted as lossless native RGB24 coverage. The game's black zigzag goal edge and
outlined black goal scene are authentic, not rendering corruption.

The model executes 84 / 86 parsed commands, with randomized-cloud placement
unresolved. Big-block shadows and goal geometry are still provisional until
lossless native map validation. Dynamic CHR mapping, animation, enemy tracks,
bonus-room composition and final complete GIF acceptance remain open. This
milestone is **not complete**. See
[the compiler runbook](../tools/m1_world11/README.md) and
[scene composition documentation](creative/SCENE_COMPOSITION.md).


## Original goal-card roulette and animated full-stage preview (draft PR #32)

[Draft PR #32](https://github.com/87otlto-coder/SpriteMine/pull/32) (stacked on
[PR #31](https://github.com/87otlto-coder/SpriteMine/pull/31), then
[PR #29](https://github.com/87otlto-coder/SpriteMine/pull/29)) adds the
headless source-backed 4-phase World 1-1 background animation and the original
3-symbol end-level roulette. The result is a **private, full-width looping GIF**
(2,816 × 432; 12 distinct frames; 130 ms per frame; 1,560 ms combined loop),
plus numbered PNGs, editable recipe and deterministic SHA-256 manifests.

The card uses original ROM OAM 8x16 pattern indices $51/$53/$55 (mirrored
second half), captured sprite palettes 1/2/1, and source placement (2688,336)
from object record $41,$A8,$15. Original disassembly routine
`EndLevelCard_Untouched` changes the card every 8 game ticks (~133.1 ms
NTSC). These assets are **decoded privately from the user's original PRG1 ROM**,
not copied from the compressed gameplay recording or hand-drawn.

On 2026-11-22: 9 local targeted tests passed with private source data; the
12-frame GIF and corresponding PNG RGB pixels matched exactly, and two exports
produced the same GIF SHA-256. GitHub CI is synthetic, with private integration
tests skipped. The owner H.264 recording demonstrates the same mushroom,
flower and star visually, but is not a lossless native-frame validation.

**M1 is not yet accepted:** full-level geometry and dynamic CHR coverage are
provisional; randomized clouds, enemy/object motions and the collected card
fanfare / end sequence remain open. The completed private output is an
animation-preview milestone, not a fully verified final World 1-1 scene.
Runbook: [goal roulette](../tools/m1_world11/GOAL_ROULETTE.md).

## First original-source World 1-1 Piranha wallpaper pass (draft PR #33)

[Draft PR #33](https://github.com/87otlto-coder/SpriteMine/pull/33) adds the
three original World 1-1 pipe plants (Venus Fire Trap, standard green, green
fire) to the complete-width source-backed scene. Sprite OAM tiles and palettes
come from the verified owner's PRG1 ROM and frame 450840 MesenCE snapshot;
placement comes from W101O records at ROM file offset 0xC537. Only source code,
regression tests and instructions are public. Private visual preview: 2,816×432,
144 PNG time slots at 40ms, 5.76s looping GIF. The GIF may merge identical
frames, but decoded cumulative timing agrees pixel-for-pixel with all 144 PNGs.

**Explicit limits:** motion cycles and pipe occlusion are authored wallpaper
approximations, not exact native OAM masks, player-proximity gating or fireball
behavior. Goal-card and CHR animation rates are ~120ms vs original ~133ms in this
higher-rate exported preview. All three source positions are reproduced, but
full stage native pixel QA, clouds and remaining enemy movement are open.
**M1 is not complete.** See [Piranha wallpaper runbook](../tools/m1_world11/PIRANHA_WALLPAPER.md).

## Full source-placement enemy wallpaper pass (draft PR #34)

[Draft PR #34](https://github.com/87otlto-coder/SpriteMine/pull/34)
adds the 11 remaining World 1-1 source enemy entries: four Goombas,
two red Koopas, one green Koopa, a Paragoomba, and three hopping green
Paratroopas. Source graphics are OAM components reconstructed from CHR-ROM
and a verified frame-450840 MesenCE palette/CHR snapshot. All 15 W101O
entries are now represented as source positions in the private scene:
14 enemies plus one untouched goal roulette. This artistic wallpaper displays
them simultaneously; runtime enemy activation is not represented.

Private local output: one fixed **2,816×432**, **144-frame**, **5.76-second**
looping GIF and matching numbered PNGs, with **66 independently controlled
tracks** (51 original background, 1 goal, 3 plants, 11 additional enemies).
The decoded GIF matched all 144 private PNGs exactly in RGB space, and a
second private build produced identical new assets/recipe. Original source
sprite artwork and capture are not checked into the public repo.

**Limitations:** enemy motion, terrain-contact adjustments, OAM piece
alignment and simultaneous presentation are authored wallpaper choices, not
verified emulator gameplay. Random clouds, per-region native pixel
acceptance and visual approval of the complete animated stage remain open.
M1 is not yet accepted. Runbook:
[ground actors](../tools/m1_world11/GROUND_ACTORS_WALLPAPER.md).

## M2 first captured-audio workbench pass (draft PR #36)

[Draft PR #36](https://github.com/87otlto-coder/SpriteMine/pull/36)
provides a headless **captured audio → inspect/edit recipe → PCM16 WAV export**
workbench. It requires no music sequence decoding or APU simulation. Input can be
signed PCM16 WAV directly, or a video/audio container converted to PCM16 with
optional FFmpeg. Versioned JSON clip edits, SHA-256 source/output provenance,
frame-accurate trim intervals, sample-continuous overlap loops and SFX fades
are implemented. Tests are synthetic only on public CI.

The first private source was the owner's 2026-11-22 MesenCE SMB3 PRG1 gameplay
recording (H.264/AAC, 23.232s, 48kHz stereo, SHA-256
`2706294c870f0851c6559c1a7a73201728b6350e38a993538866ff0c8fa5cebc`).
First private deliverables: **6.10s provisional bonus-room music loop**, **3.27s
provisional main-stage music loop** and **1.45s captured goal-card pickup audio**.
All three WAV outputs reproduced byte-for-byte in a second export; 16 synthetic
unit tests pass locally. The private WAVs, video and capture metadata remain
outside public GitHub.

**M2 remains in progress.** The AAC soundtrack includes music and SFX mixed
together; editorial loop boundaries are not verified native song markers.
Audio quality and musical seams need owner listening review. Next: capture a
clean original WAV directly from MesenCE 2.2.1 (separate music and effect takes),
then tune the trims and verify again. Runbook:
[audio capture and export](audio/M2_AUDIO_CAPTURE_AND_EXPORT.md).

## M2 — isolated original sound-engine playback (2026-11-24; PR #37)

Owner listening review rejected the earlier mixed gameplay WAVs: game effects
intruded and musical loop cuts were inaccurate. Keep PR #36's general capture
editor, but no longer use mixed gameplay captures for isolated music.

The new headless module runs the verified PRG1 ROM's original sound engine
through a private in-memory NSF adapter and a separately installed Game Music
Emu shared library. It maps source banks 28, 29, 31 and invokes the original
sound engine without gameplay. No downloaded NSF, copyrighted ROM/audio,
or third-party library code is committed. Credits and original source references
are in the [isolated audio runbook](audio/SMB3_ISOLATED_AUDIO.md).

Private GME 0.6.3 playback tests produced four PCM16 48kHz stereo WAVs:
Overworld intro + first cycle, Overworld loop (25.562s), Underground loop
(19.172s), and isolated coin (1.000s incl. decay). Native loop-segment markers
repeat at intervals consistent with 1536 and 1152 engine ticks respectively.
Separate diagnostic playback locates markers at 2ms resolution; no diagnostic
tones are added to normal renders, and no editorial crossfades are applied.
12 synthetic tests passed; 13 passed with private ROM and GME, including
byte-identical repeat exports. Some full-scale PCM samples remain in the
intro and Underground output; listening and exact APU-state equality have
not been established. Windows DLL playback remains unvalidated.

**M2 remains in progress** pending owner listening acceptance and Windows
native playback validation. Do not claim every music track/SFX or the original
music sequence format has been decoded. This is isolated execution of original
code, not an independently reverse-engineered sequencer.

## M2 — source-request audio catalog (2026-11-27; PR #38)

The owner approved the first isolated original-ROM audio renders. PR #37 is
merged. The catalog extension enumerates 67 documented queue/value pairs:
27 set-2 music requests, seven jingles, 33 sound-effect requests. All music
requests yielded recurring source markers; all seven jingles and 32 effects
rendered audible output. Standalone resume was silent. P-Switch and Toad House
are byte-identical isolated renders and share source segments; context-driven
differences are not claimed. Nine delayed-entry music requests have separate
initial playback through the selected repeat boundary. Ten solo voice renders
for Overworld/Underground use GME mute masks, not source separation.

Private local build: 85 WAVs, offline HTML listening index, provenance
manifest. All 75 primary WAV hashes match across independent full builds.
Eighteen local audio tests pass, including two private ROM/GME tests; all 85
WAV headers and manifest hashes verified. Twelve primary WAVs contain 342
full-scale PCM samples, disclosed without postprocessing. Loop markers have
2ms resolution, not exact APU phase equality. Context-dependent effects,
per-asset listening and native Windows DLL playback remain open. The library
covers documented requests, not all gameplay audio or distinct sequences.

See [catalog runbook](audio/SMB3_AUDIO_CATALOG.md). All game data/audio remains
private. M2 is in progress pending final owner acceptance.

## M2 — owner review and music presentation correction (2026-11-27)

**Creative audio catalog accepted by the owner**, with a naming correction:
MUS2B_OVERWORLD ($04F5/$10) is the Ground Theme used in World 1-1, not
the World 1 map theme (MUS2A_WORLD1, $04F5/$01). PR #38 passed Windows CI
and was merged. The naming follow-up preserves stable request names and
filenames but adds human-readable display_name and exact source_symbol
metadata for all 27 music requests. World 1-1 and bonus room usage is
verified from the pinned source level headers. The existing private catalog
was upgraded without re-rendering: all 85 existing WAV hashes and WAV
headers match the original manifest, and all original metadata fields
are unchanged. 19 local audio tests passed, including two private ROM/GME
tests and a new naming regression test.

The owner described the expanded audio library as very good. This establishes
creative acceptance, not exhaustive per-track listening or native Windows
DLL acceptance. M2 technical closure remains gated on an actual Windows GME
DLL smoke test. Known limitations remain: source-marker rather than exact
APU-state loop equality, 342 full-scale samples in 12 primary WAVs, one
silent resume request, source aliases and state-dependent effect previews.
The next milestone can begin catalog/UI integration once the naming follow-up
is integrated; do not reopen the approved audio extraction design without
a specific defect. See the catalog runbook for native validation commands.

## M3 — first unified private asset workbench (2026-11-27)

Owner approved the isolated audio library and World 1 background map test,
and explicitly authorized moving to M3. M2 creative acceptance stands;
native Windows GME validation remains outstanding. M3 is active.

First integration: 292 hash-verified existing private files (204 graphics,
3 animations, 36 music exports, 7 jingles, 32 SFX, 10 solo channels), plus
metadata for the silent resume request. Stable scoped IDs, search and type
filters, browser previews, original-file export and provenance are supported.
The second creative composition reuses the World 1 animated background map
and correct map theme, with independent loops and an editable JSON recipe.
A 14.4s 1024x576 30fps H.264/AAC preview was produced using FFmpeg; it is
not an exact shared audiovisual loop. Five synthetic tests passed; all
292 asset hashes verified, metadata byte-identical on rebuild, private ZIP
integrity passed. The map is background only; no native map pixel comparison,
HUD or moving map sprites. The prototype map extractor is not yet integrated.

M3 remains in progress pending owner review, flexible import/editing and
native Windows browser/FFmpeg validation. See [M3 workbench](creative/M3_ASSET_LIBRARY.md).
No private game assets or generated media are committed.

## Level gaps and terrain check (2026-12-17)

The two unexplained object-list entries are explained (one rebuild bug, fixed; one entry the game never spawns) and the
panoramas' terrain layer is checked against the emulator: 191 of 202 levels pass, 11 pass on the part seen, none fail.
Details, limits and commands are in [LEVELS.md](LEVELS.md).

## Composed enemy loops (2026-12-22, feature branch)

Walkers (Goomba, Koopa, Troopa, Dry Bones, Buzzy, Spiny) patrol the whole platform they stand on and plants repeat a closed cycle, each
as its own scene entity with its own phase, over the decoded terrain. Authored (`composed`), never captured; hoppers, fliers, water
enemies, big enemies and bosses are left out and listed with the reason. A run over all 222 decoded levels of Library-Fixed-20261222-213649:
65 levels composed (141 patrols, 163 plants, 61 walkers left standing), 143 levels have no walker or plant, 11 have no object list, 3 had
nothing composable, 0 errors; all 304 loop seam tests pass. 52 walker or plant entries are never drawn in the recording (the enemy panorama's
fixed camera height, see the capture gap noted for the boss rooms) and 34 walkers have no clean walk cycle. Rules, limits and commands are
in [ENEMY_LOOPS.md](ENEMY_LOOPS.md). Not checked on Windows beyond the Workbench load of three levels (see the PR).
