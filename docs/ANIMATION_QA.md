# Headless animation coverage and loop QA

This read-only check works on a **finished unified library**. It does not
rerun the emulator, extract assets, create new artwork, alter loops, or
modify the library. Its JSON report belongs under private REPORTS and must
never be uploaded or committed.

## Run on Windows

Use the current checkout and select the **actual** library folder (not its
intermediate work folder). The command refuses an existing report or a
report inside the audited library.

~~~powershell
Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main'
$python = 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main\.venv\Scripts\python.exe'
$root = 'F:\Dev\ROMMAGE\OUTPUT\SMB3'
$library = Read-Host 'Enter the full path to your unified Library-* folder'
if (-not (Test-Path -LiteralPath (Join-Path $library 'catalog.json'))) { throw 'Unified catalog missing.' }
$reportDir = 'F:\Dev\ROMMAGE\REPORTS\SMB3'
New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
& $python -m spritemine.animation_audit $library --section sprites --out (Join-Path $reportDir "Animation-Sprites-$stamp.json")
if ($LASTEXITCODE -ne 0) { throw 'Animation audit reported unreadable files or metadata errors; inspect the JSON.' }
& $python -m spritemine.animation_audit $library --section panoramas --out (Join-Path $reportDir "Animation-Panoramas-$stamp.json")
if ($LASTEXITCODE -ne 0) { throw 'Animation audit reported unreadable files or metadata errors; inspect the JSON.' }
~~~

For a first quick pass, add `--skip-pixels` (frame timing still checked;
visual seam metrics and exact displayed repeats are not available).
`--match` limits review to a case-insensitive substring of the asset name.
A large panorama library can take substantial time to decode. The report
includes summary counts and per-file results so later audits can be compared.

## How to interpret the report

### Sprite animation completeness

- **Known poses**: rows in the existing sprite catalogue, not a denominator
  for all possible poses.
- **Listed poses**: those referred to by at least one timed sequence.
- **Export-backed poses**: listed poses associated with readable, multi-frame
  GIF or APNG files whose total duration agrees with the specified holds
  (within 5 ms for GIF centisecond rounding or 0.5 ms for APNG). When the
  displayed frame count equals the metadata step count, each hold is checked
  against the expected millisecond/centisecond duration as well. Otherwise
  fewer frames may be encoder coalescing, and only the total is checked.
  Both old unnumbered and newer numbered animation keys are recognised.
  This is metadata-to-file association, not independent pose-by-pose
  pixel identification. With pixel checks disabled, visual staticness is
  unknown. Files may legitimately coalesce equal adjacent frames.
- **Poses not in listed sequences** are candidates for additional continuous
  capture; **listed poses without verified exports** indicate a missing or
  timing-disagreeing export. A single-pose entry need not animate.
- Invalid indices, timed holds, inconsistent declared sequence lengths and
  orphaned file keys are metadata errors; unreadable files are errors.

### Loop accuracy

A seamless animation does **not** require its first frame to equal its last
frame. That rule would duplicate a boundary pose and can add a stutter.
Instead, each exported display transition is measured in premultiplied RGBA,
ignoring RGB under fully transparent pixels. An unusually large last-to-first
change (over 1.5 times the largest internal change) is a **review candidate**.
For transparent sprites we also compare visible bounding-box centre movement;
this catches a large positional jump even if only a few pixels change. A
finite/missing repeat flag, missing frame timing, visually static export,
identical boundary frames or exact repetition of the displayed pixel+duration
sequence are reported separately. An APNG default poster is excluded.

These checks neither prove a native cycle nor reject intentional one-shot
sequences and hard cuts. A reset can evade these metrics, for example when an
internal transition is equally large. Opaque panoramas get a pixel comparison,
not a foreground anchor metric. Inspect candidates visually and compare their
metadata against the original continuous observation before changing a cycle.

### Panorama period suggestions

The declared loop settings expose unmeasured cuts, authored holds and
individual periods that do not divide the full scene duration. The auditor
also searches the durations up to the current scene length (maximum 2,400
frames) and suggests the longest candidate that aligns strictly more of the
declared measured/own-life tracks. It excludes unmeasured cuts and never
writes overrides. This does not account for unlisted background cycles or
prove a track's actual post-trim length. A suggested duration is a hypothesis
to test with a fresh output; if no candidate improves the declared alignment,
the original duration is retained.

## Acceptance and next action

Run this pass on the existing library, then on a library regenerated after
the multi-animation/loop fixes in PR #75. Compare the before/after report
using the same filters: known pose denominator, export-backed poses,
unbacked pose IDs, timing discrepancies and candidate seams. Prioritise
individual review flags rather than seeking an arbitrary 100% against
the known-pose denominator. Any structural errors should be fixed, but
heuristic seam candidates are deliberately not a failing exit code.

The CLI exits 0 after a report with no unreadable exports or metadata errors,
1 after a report with such errors, and 2 for command/IO errors. Reported
coverage gaps and visual/timing candidates call for review, not automatic
asset regeneration. Public tests construct original synthetic shapes only.
Private full-library measurements and Windows visual QA are still required.
