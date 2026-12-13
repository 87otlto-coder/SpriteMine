# SpriteMine testing and validation

## Current merged foundation — local Windows tests

The production source checkout is F:\Dev\ROMMAGE\SOURCE\SpriteMine. Keep the verified ROM and all extracted game data under FIXTURE.

~~~powershell
Set-Location -Path "F:\Dev\ROMMAGE\SOURCE\SpriteMine"
git fetch origin
git switch main
git pull --ff-only origin main
py -3.12 -m venv ".venv"
& "F:\Dev\ROMMAGE\SOURCE\SpriteMine\.venv\Scripts\python.exe" -m pip install -e ".[dev]"
& "F:\Dev\ROMMAGE\SOURCE\SpriteMine\.venv\Scripts\python.exe" -m pytest -q
~~~

Python 3.11 is also supported. Synthetic tests validate ROM parsing, mapper and bank offsets, ZIP safety, error handling, NES 2.0/CHR-RAM unsupported cases, CHR bitplane decoding and deterministic manifests. No game ROM is needed in CI.

**GitHub Actions:** As of the November 11 incident mitigation, main Tests uses hosted Windows runners only, with Python 3.11 and 3.12. Do not add Ubuntu/Linux/macOS jobs without the owner's authorization. The workflow does not upload copyrighted assets or build archives.

## Optional local SMB3 PRG1 integration

~~~powershell
Set-Location -Path "F:\Dev\ROMMAGE\SOURCE\SpriteMine"
$env:SPRITEMINE_TEST_ROM = "F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip"
if (-not (Test-Path -LiteralPath $env:SPRITEMINE_TEST_ROM)) {
    throw "Local verified SMB3 PRG1 ZIP missing."
}
& "F:\Dev\ROMMAGE\SOURCE\SpriteMine\.venv\Scripts\python.exe" -m pytest -q
Remove-Item Env:SPRITEMINE_TEST_ROM -ErrorAction SilentlyContinue
~~~

Expected known ROM SHA-256 (of the uncompressed NES member, not the ZIP file):
4377a7f5e6eb50bdd2ac6f249bf1a7085500aca8eb41f38545c3a2731c51a579.
PRG CRC32 A0ED7D20, CHR CRC32 C2928C49, combined CRC32 2E6301ED.
There are 16 CHR banks of 512 raw 8x8 tiles each. Public CI skips the opt-in private ROM test.

## Unmerged GUI and emulator research

Static GUI PR #4, MesenCE graphics proof PR #5 and stacked animation PR #6 each have separate tests and Windows owner-observed acceptance criteria; they are **not part of the main test suite until merged**.

The owner's private MesenCE slot-1 A/B/A harness reports full 16x16 background compositing agreement on three sampled Mario poses (256/256 for each), and the three-frame short timeline has one held pose across frames 448385–448387. These results require immutable private ROM, save state, emulator binary version, controller-latch history, frame/clock and source ROM/CHR mapping hashes. Preserve all raw evidence locally under FIXTURE.

The stock Lua 5.4.8 Windows research mock suite and Windows 3.11/3.12 Python jobs passed after merged research policy PR #9 and syntax follow-up #12. Graphics harness PR #5 and three-frame animation research PR #6 are both merged into the research base (not main). GUI PR #4 has Windows Qt smoke coverage, but its remaining native interaction tests have not been signed off. Synthetic CI cannot substitute for real MesenCE, and real MesenCE screenshots alone cannot establish complete decoded sprites or animations.

## Policy and acceptance

Follow docs/ACTIONS_INCIDENT_2026-11-11.md and AGENTS.md before changing or triggering hosted workflows. Never publish ROM data, capture buffers or private assets. Keep source hashes, decoder versions, offsets, MMC3 mapper state, frame/scanline indices, save-state SHA, emulator build and controller input history when evaluating real SMB3 output.

For unresolved cases (sprite priority, per-scanline CHR fetch, sprite limits, transparency behind moving backgrounds, complete animation durations, GUI interaction), mark them not tested or unsupported rather than implicitly passing them.

## Creative export acceptance (active milestone 1; owner pivot 2026-11-22)

**This overrides the old interpretation that more emulator/PPU research is the next acceptance step.** A passing unit suite is not evidence of a usable animated wallpaper. Before declaring the World 1-1 animated stage milestone complete:

1. Generate actual PNG frame previews and a **GIF file** from a headless browse/extract-or-capture/compose/animate/export command. The output must contain a recognizable stage **section**, static scene layers and at least two independently animated elements.
2. **Open/view the final GIF** (or review frame-by-frame and the actual loop playback) to check palette accuracy, clean alpha edges, placement/foreground ordering, independent timing, fixed camera, flicker/blank frames and the last-to-first loop seam. Repair visual defects; do not settle for an arbitrary successful encoder exit.
3. Rebuild the GIF from the same editable recipe and extracted/captured source assets. Record source ROM hash, asset source classes (`raw/captured/decoded/composed-edited`), input file hashes, generator version, frame timing, output path and resulting SHA-256. A changed artifact hash requires investigation, not an automatic claim of deterministic equality.
4. Keep the game-derived PNG/GIF/JSON project, screenshots and QA previews **private** under `F:\Dev\ROMMAGE\OUTPUT`, source ROM/save states under `FIXTURE` and reports under `REPORTS`. **Never upload copyrighted rendered GIFs or raw captured game artwork to public GitHub or Actions**.
5. Report the produced files, playback/inspection evidence, remaining defects and acceptance state. Milestone 1 is **not complete** if it only generated a report, contact sheet, still screenshot, synthetic test data or ROM forensic evidence.

For Milestone 2, require actual playable music and SFX exports, documented trim/loop selection and listening checks; music disassembly is not a requirement.

Refer to [product direction](PRODUCT_DIRECTION.md), [creative milestone roadmap](ROADMAP.md) and [AGENTS.md](../AGENTS.md) before adding another capture/ROM investigation gate. Technical research should fix a specific visual/audio output blocker rather than expand coverage for its own sake.
