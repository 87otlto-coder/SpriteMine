# Unified asset library

Status: 2026-12-17. Implemented in `spritemine.unified`; `library build` has been run end to end once on the project PC
(see "First full build").

## Why

Each stage wrote its own folder with its own catalog and page, so the assets of one game lived in about seven places:

| Today | Producer | Folder pattern under `F:\Dev\ROMMAGE\OUTPUT\SMB3` | Catalog |
|---|---|---|---|
| World 1-1 stage graphics, map package | `tools/m1_world11/build_library.py` | `Library-<ts>` | `catalog.json` (schema 1), `index.html` |
| Sprites, animations | `tools/m4_sprites/sprite_run.py` | `Sprites-<ts>` | `catalogue.json` (a list), `index.html` |
| Terrain maps | `spritemine.level_build` | `Levels-<ts>\levels` | `world*\*.json` per map, `levels.json` |
| Enemy panoramas | `tools/m5_objects/enemy_batch.py` | `AllWorlds-<ts>\<level>` (GIFs) | loop settings only in `REPORTS\SMB3\AllWorlds-<ts>\<level>\asset_enemies.json` |
| Links, special blocks | `spritemine.level_links` | `Links-<ts>` | `level_links.json`, `special_blocks.json`, two pages |
| Audio | `spritemine.audio_catalog` + `audio_loops` | `Audio-Catalog-<ts>` | `manifest.json`, `audio_loops.json`, `index.html` |

No page searched across them, evidence labels were spelled differently in each, loop settings lived in three places, and
dozens of failed or superseded runs sit next to the good ones.

## What it is now

One folder per build, `Library-<ts>` (new name; `Library-` folders of the old kind stay readable):

```
index.html        the viewer: tabs graphics / sprites / levels / links / audio / coverage, search, label filter
catalog.json      every entry: id, section, kind, name, label, files (path, sha256, bytes), tags, provenance, meta, loop
catalog.sqlite    the same rows, plus an FTS5 index where SQLite has it (python -m spritemine library search)
catalog.js        catalog + loops + report for index.html, so it opens from file:// with no server
loops.json        all loop settings as data (audio loops; per-panorama, per-object loop settings). The later UI edits this
build_report.json inputs, builder commit, per-stage counts, what was missing
graphics\ sprites\ levels\ links\ audio\   the files
```

Rules:

- **One label per entry**, from the fixed set in `docs/M4_FULL_GAME_COVERAGE.md`: `raw`, `decoded`, `captured`, `rendered`,
  `composed`. The adapter keeps the producer's own label where it has one (graphics library `source_class`, sprite
  `arrangement`); CHR sheets are `raw`, terrain maps and links are `decoded`, audio and sprites are `captured`, enemy
  panoramas are `composed` (game-driven movement, authored loops; the producer's own part-by-part labels are kept in
  `provenance.parts`).
- **Panorama frame counts.** The GIF writer (Pillow) folds a frame that is identical to the one before it into that frame and
  adds the time, so a panorama GIF can hold fewer frames than were rendered while keeping its full loop time. A panorama
  entry's `meta.source_frames` is the rendered count, `meta.frames_in_gif` is what the copied file really holds (read back
  with Pillow) and `meta.merged_duplicate_frames` is the difference. Older stage reports wrote the rendered count under
  `frames_in_gif`; assembling from them reads the real count from the GIF and keeps the report's number as `source_frames`.
  Library entries built before this change keep the old, higher `frames_in_gif` until they are reassembled. No picture or
  timing changes.
- **Provenance** on every entry: ROM SHA-256, builder commit, stage, source file name inside the stage folder, and the
  producer's own provenance block where it has one. Source folder paths are not written into entries.
- **Hashes are checked on the way in** where the producer wrote them (graphics library, audio manifest) and again by
  `verify`. A different ROM hash in any stage refuses the build.
- **Loop settings stay data.** `loops.json` holds `audio.assets[<file>].loop` (`enabled`, `start_sample`, `end_sample`,
  `source`) exactly as `audio_loops.json` wrote it, and `panoramas[<level>]` with the per-object entries
  (`mode`, `start`, `length`, `pad_to`, `reverse`, `phase`, `flip_x`, `stomp_at`) from `tools/m5_objects/loop_config.py`.
  Entries point at their record through `loop` (`audio:<file>`, `panoramas:<level>`). The page only reads them; it honours
  the audio loop when playing.
- **Nothing is invented.** A stage that was not given is listed under `missing` in the report and on the coverage tab.
  Counts are counts of assembled entries, not coverage claims; each stage's own coverage numbers stay in `docs/`.
- Sources are only read. The old M3 library's `audio:` entries are not copied; the audio catalog supersedes them.

Not included yet (still only in their stage folders): the links stage's palette images and `_inventory`, the old per-level
terrain palettes, Mario-persist and other one-off research outputs, and the inventory report (`spritemine.inventory`).

## Catalogue and provenance schema (version 2)

One schema for every category, in `src/spritemine/unified/schema.py`. It is enforced three ways: `Builder.add` refuses an
invalid entry, `finish` validates the whole catalog (ids, paths, loop keys) before writing, and `library verify` /
`library validate` re-check a finished library, so an edited or older catalog is caught too.

Catalog: `{schema: 2, rom_sha256, labels, sections, entries[], detail_files[]}`. `schema` is an integer. An optional new
field keeps it; renaming, removing or re-meaning a field, label, id prefix or required key bumps it, and a reader refuses a
schema it does not know.

Entry (all keys required except `loop`; no other keys):

| Key | Rule |
|---|---|
| `id` | `<prefix>:<name>`, unique. Prefix fixes the section: `chr`, `stage`, `map` (graphics); `sprite`; `level` (terrain, panorama); `link`, `special`; `audio`. `~N` marks a source name that had to be de-duplicated |
| `section` | `graphics`, `sprites`, `levels`, `links`, `audio` |
| `kind` / `name` | non-empty strings (`kind` examples: `chr-page`, `terrain-map`, `panorama`, `area`, `special-block`, `music`, `effect`) |
| `label` | exactly one of `raw`, `decoded`, `captured`, `rendered`, `composed`, and it must be allowed for the producing stage (table below) |
| `files` | list of `{path, sha256, bytes}`: relative forward-slash path inside the library, 64-hex SHA-256 of the copied file. A `captured` or `composed` entry needs at least one file; link `area` entries are table rows with none |
| `tags` | list of non-empty strings, used by search |
| `provenance` | see below |
| `meta` | object; required keys per kind: terrain-map and area `prg_offset`, `tileset`; panorama `level`; special-block `prg_offset`; chr `size_bytes`; sprites `object_id`; audio `request` |
| `loop` | optional key into `loops.json`: `audio:<file>` or `panoramas:<level>`; must exist there |

Provenance (required on every entry): `rom_sha256` (64 hex, equal to the catalog's), `builder_commit` (key required, null when
unknown), `stage`, and `source_file` (the file name inside the stage folder it came from). Raw CHR entries instead carry
`chr_offset` and `raw_bytes_sha256` (hash of the exact ROM bytes the picture shows). Stage-specific evidence is kept
alongside (graphics library: `stage_provenance`; sprites: `arrangement`, `palette`, `tiles`; audio: queue, value,
source symbol, NSF hash, GME library; panoramas: `parts`).

| Stage | Section | Allowed labels |
|---|---|---|
| `chr` | graphics | raw |
| `graphics-library` | graphics | decoded, captured, rendered, composed (the producer's own label is kept) |
| `sprites` | sprites | captured, decoded, rendered |
| `levels` | levels | decoded |
| `panoramas` | levels | composed |
| `links` | links | decoded |
| `audio` | audio | captured |

Enforcement already found real data the adapters had not handled: unreached special blocks with no label (now
`special:unlabelled:<offset>`), and a panorama with no source file name. Checked against the real PC catalog JSON (174
sprites, 222 areas, 40 special blocks, 85 audio files, 207 graphics entries) with stub files: all pass.

## Commands (PowerShell)

Assemble what already exists (no emulator, minutes; this is the first thing to try):

```powershell
Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main'
$o = 'F:\Dev\ROMMAGE\OUTPUT\SMB3'
$out = Join-Path $o ('Library-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
.\.venv\Scripts\python.exe -m spritemine library assemble `
  --rom 'F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip' --out $out `
  --graphics "$o\Library-20261213-222607" --sprites "$o\Sprites-20261217-160008" `
  --levels "$o\Levels-20261213-231924\levels" --panoramas "$o\AllWorlds-20261217-112820" `
  --panorama-reports 'F:\Dev\ROMMAGE\REPORTS\SMB3\AllWorlds-20261217-112820' `
  --links "$o\Links-20261217-154234" --audio "$o\Audio-Catalog-20261217-152155"
.\.venv\Scripts\python.exe -m spritemine library verify $out
Start-Process (Join-Path $out 'index.html')
```

Expected: a JSON summary of entry counts per section, `verify` printing `"problems": []`, and the page opening with six tabs.
Search without the page: `python -m spritemine library search $out goomba --section sprites`.

One command from the ROM (iNES or ZIP), with no prepared game-data packages. Install the supported MesenCE 2.2.1 executable and Game Music Emu library under `F:\Dev\ROMMAGE\TOOLS` or make them discoverable on PATH. The build derives the validated 2C02 RGB profile from the installed emulator, acquires the pinned and hash-checked reference automatically, and boots the ROM to capture the same-frame PPU/palette pair needed by the legacy World 1-1 composition.

```powershell
.\.venv\Scripts\python.exe -m spritemine library build `
  --rom 'F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip' --out $out `
  --panorama-mode creative
.\.venv\Scripts\python.exe -m spritemine library verify $out
```

`--dry-run` prints the stage commands without writes or network access. `--panorama-mode` defaults to `source` and accepts `creative` for authored closed loops. `--rgb-profile`, `--graphics-zip`, `--map-package`, `--map-source` and `--reference-dir` are optional validation overrides. `--mesen` and `--gme` optionally locate installed program dependencies. `--reuse levels=<path> sprites=<path> ...` uses a
finished folder instead of running that stage (roles: `levels` (the `levels` folder), `links`, `sprites`, `graphics`,
`panoramas`, `panorama_reports`, `audio`); `--skip` leaves a stage out. Intermediate folders go to `<out>.work`.
A failing stage stops the build before assembling.

The freshly generated graphics capture is accepted only when its physical CHR bytes match the six required ROM pages. The build retains its actual capture frame and file hashes in provenance. On the project PC, a fresh frame at 1013 reproduced all 201 legacy stage image/GIF IDs and SHA-256 hashes exactly. The generated RGB profile also matched the previous independently verified palette profile. The ROM input is read-only; emulator copies, snapshots and other intermediates are private under the build's work directory.

## Verified ROM-only full library (2026-12-18)

Ran `library build --rom <original ROM ZIP> --out <new library> --panorama-mode creative --jobs 6` with no supplied graphics ZIP, RGB profile, map package, capture, reference directory or tool paths. The full build completed every stage. Mesen and GME were discovered from the installed workspace tools. The reference was fetched and verified once, and all game-data intermediates were generated within the build work directory.

- 222 terrain maps, 262 link/special-block entries, 174 sprite catalogue entries, 201 Creative Loop panoramas, 85 audio entries and eight direct overworld maps. All 392 sprite runs completed; the generated sprite catalogue was identical to the previous one and all 9,946,051 compared sprite pixels agreed. All 27 music loop periods were confirmed; the existing `resume` request still emits no signal.
- The 201 Creative Loop GIFs and editable loop recipes were identical to a separate complete, validated batch. See [CREATIVE_LOOP.md](CREATIVE_LOOP.md).
- Initial clean assembly had 1,307 entries and 2,001 verified files. A final reassembly using only that same fresh build's intermediates restored the six historical World 1 map IDs and formats from directly decoded frames. All six matched the prior exported pixels and frame timings. All previous 1,295 catalogue IDs are present, plus 18 direct map entries. The other 1,088 original non-panorama, non-package entries retained their file hashes exactly.
- Final catalogue (`ROMOnly-Full-Verified-20261218`) has 1,313 entries and 2,007 files. `verify` and `validate` returned zero problems, the missing-stage list is empty, all eight worlds are present and `library audit` confirmed all 201 Creative Loop records. The original ROM ZIP SHA-256 was unchanged.

The clean build and final reassembly are private under `F:\Dev\ROMMAGE\OUTPUT\SMB3`. The complete original and current map state, source object coverage and native visual limits remain described in their stage-specific documents.

## First full build (2026-12-17, project PC, commit b233b2b)

Times: levels 57 s, links 22 s, sprites 14 min 14 s, graphics 13 s, panoramas 25 min 5 s (`--jobs 4`), audio 34 s,
assembly 11 s. `verify`: 1,921 files checked, no problems. `validate`: no problems. 1,285 entries: graphics 351
(144 raw, 180 rendered, 27 decoded), sprites 174 captured, levels 423 (222 decoded maps, 201 composed panoramas),
links 262 decoded, audio 75 captured; `missing` empty. The `resume` sound request produces no signal and has no entry.

Compared with the earlier `AllWorlds-20261217-112820` run: all 201 GIFs and 362 stills are byte-identical, and every
field of every `asset_enemies.json` except `tool_git_commit` is equal.

That build left out the ten solo voice files of the overworld and underground themes (the build did not pass `--stems`).
The build now passes them.

## Not verified

- The viewer was exercised in headless Chromium on a synthetic library (tabs, search, detail dialog, audio loop
  controls, no console errors), not on the full-size one.
- Disk use: files are copied (or hard-linked with `--link` on the same drive), so a library is as large as its parts
  (audio and GIFs dominate). The first full library is about 610 MB, plus 1.5 GB of intermediate folders.

## Creative quality audit (2026-12-18)

### Direct ROM world maps

On SMB3 USA PRG1, `library assemble` and `library build` now add decoded overworld layouts and rendered background maps for all eight worlds automatically. No map package or reference download is needed for this stage. `--rgb-profile` is optional for the map renderer. It supplies an exact RGB24 transfer profile when available; otherwise the renderer uses its built-in approximate NES RGB wheel. See [WORLD_MAPS.md](WORLD_MAPS.md) for the verified scope and animation variants. Package imports can still accompany these entries for validation.

`library audit LIBRARY [--seam-level LEVEL ...]` reads existing catalogue, sprite capture metadata and loop settings without modifying the library. It reports map entries by declared world tag, unverified cut tracks and misaligned measured periods, and exact repeated pose/hold cycles found within a single contiguous observed state. A candidate needs at least three repeats and two distinct pose indices. It is not a named action, proof of movement closure, or a complete animation. The optional seam metric compares the last-to-first changed pixel fraction against internal transitions; it is a triage signal, not a visual acceptance test. The library remains untouched.

The unified `assemble` and `build` commands also accept repeatable `--map-source WORLD=PATH` arguments to import already-existing, user-supplied map render packages (folder or ZIP). Each package must provide `manifest.json` with the matching ROM SHA-256 and a nonempty filename-to-SHA-256 map. Filenames must be flat and safe, and images must be readable PNG or GIF. An optional manifest `world` must agree with the explicit world argument. Duplicate world packages are refused. Use a new output library and retain the original inputs; the original `--map-package` build option remains supported. This does not generate maps or establish native coverage. No additional world map package was present in the inspected workspace.

### Local evidence

Reproduced locally on `Library-20261218-010043` using a feature branch based on GitHub main `c0eff2f`. Six map files are present for World 1. Worlds 2–8 have no map entries. Of 201 panorama loop records, 152 contain at least one unverified cut track and zero have a measured track whose declared period fails to divide the export period. Among 174 sprite catalogue entries, 93 have joined reels and 209 observed pose-cycle candidates span 83 distinct `(owner, id)` identities. These are metadata and pose-pattern measurements, with visual continuity and spatial closure still requiring validation.

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
python -m spritemine.cli library audit F:\Dev\ROMMAGE\OUTPUT\SMB3\Library-20261218-010043 --seam-level W7I1L --seam-level W7I2L
```

The two previously inspected levels were remeasured from both the older library (`Library-20261217-230012`) and the current library. Values are fractions of changed pixels, shown as percentages.

| Level | Older wrap / largest internal | Current wrap / largest internal | Current GIF frames |
| --- | --- | --- | --- |
| W7I1L | 0.5900% / 5.5379% | 0.2760% / 0.3348% | 132 |
| W7I2L | 0.8027% / 7.3303% | 0.6657% / 0.8317% | 156 |

The wrap is below the largest internal transition in all four GIFs. The current library still needs visual and actor-position closure validation.

The complete scan of all 201 current panorama GIFs found 86 whose wrap changed more pixels than any internal transition (84 with cut tracks and two without). Sixty-one GIFs had a zero-pixel wrap. The median wrap change was 0.4312%, and the largest was 5.5477% at W5T2L (largest internal 5.3379%). The metric measures full-frame pixel changes and provides a shortlist for review. A zero-pixel wrap alone establishes neither actor closure nor consistent timing.

To reproduce the complete scan, pass each catalogue level to the existing optional argument and write the JSON outside the library. The original run is retained privately in `F:\Dev\ROMMAGE\REPORTS\creative-quality-audit-20261218.json`.

```powershell
$library = 'F:\Dev\ROMMAGE\OUTPUT\SMB3\Library-20261218-010043'
$catalog = Get-Content -Raw (Join-Path $library 'catalog.json') | ConvertFrom-Json
$seamArgs = @($catalog.entries | Where-Object kind -eq 'panorama' | ForEach-Object { '--seam-level'; $_.meta.level })
python -m spritemine.cli library audit $library @seamArgs
```

The existing private World 1 ZIP also passed the new importer. Running `library assemble --rom` with the original ROM ZIP and `--map-source` with the World 1 package produced 144 raw CHR entries and six rendered map entries in a new private library. `library verify` checked all 151 files with zero problems, and the ROM ZIP SHA-256 was unchanged. Package imports remain optional and their map entries have explicit import provenance.

## Classification

Every entry carries an optional `classification` (`src/spritemine/classify.py`): `category`, `subcategory`, `basis`
(`kind` = the producing stage already says it, `reference-name` = mapped from a reference-disassembly label, `none`),
`confidence` (`stated`, `name-table`, `name-pattern`, `none`) and a `note`. It says what kind of thing an entry is, never
who it is, and it is not looked up from pixels. An entry nothing supports stays `unclassified` with the reason in `note`.
World 5 `T<n>`/`TD` are towers, World 8 `T<n>` tanks, `BS` the battleships and `H<n>` hand traps, World 7 `I<n>` piranha plant stages and
World 2 `ST` the desert; the same patterns in any other world stay `special-course`. A bundle export always applies the rules of the
current code, also to a library built earlier.
Search finds entries by category (it is in the SQLite and full-text index).

```powershell
Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main'
.\.venv\Scripts\python.exe -m spritemine library classify 'F:\Dev\ROMMAGE\OUTPUT\SMB3\ROMOnly-Full-Verified-20261218' `
  --json 'F:\Dev\ROMMAGE\OUTPUT\SMB3\classification.json' --list-unclassified
```

Expected: a summary by `section/category`; works on older libraries (the table is computed, nothing in the library is
written). `bundle export-all` also writes `classification.json` next to the bundles for the bridge. Checked on the 18 Dec
library offline: 1,313 entries, 0 unclassified; this is coverage of the rules, not a claim that each category is verified in game.
