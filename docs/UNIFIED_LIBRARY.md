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

One command from the ROM ZIP (runs every stage, including MesenCE for sprites; hours):

```powershell
.\.venv\Scripts\python.exe -m spritemine library build `
  --rom 'F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip' --out $out `
  --rgb-profile 'F:\Dev\ROMMAGE\FIXTURE\SMB3\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin' `
  --graphics-zip 'F:\Dev\ROMMAGE\OUTPUT\SMB3\World11M1\World11_Frame450840_Graphics.zip' `
  --map-package 'F:\Dev\ROMMAGE\FIXTURE\packages\SpriteMine_World1_Map_Animated_Private.zip' `
  --mesen 'F:\Dev\ROMMAGE\TOOLS\Mesence\Mesen.exe' --gme 'F:\Dev\ROMMAGE\TOOLS\GameMusicEmu\gme.dll' --dry-run
```

`--dry-run` prints the exact stage commands and stops; drop it to run. `--reuse levels=<path> sprites=<path> ...` uses a
finished folder instead of running that stage (roles: `levels` (the `levels` folder), `links`, `sprites`, `graphics`,
`panoramas`, `panorama_reports`, `audio`); `--skip` leaves a stage out. Intermediate folders go to `<out>.work`.
A failing stage stops the build before assembling.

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
