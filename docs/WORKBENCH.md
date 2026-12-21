# SpriteMine Workbench

The native Windows workbench follows the owner-selected ScummBucket workflow using Tkinter, ttk and Pillow. The headless ROM pipeline is reused unchanged.

## Launch

From the existing Python environment:

```powershell
Set-Location 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main'
& 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main\.venv\Scripts\python.exe' -m spritemine.workbench
```

Choose **Open ROM** and select the supported SMB3 Revision A NES or ZIP. The first preparation invokes the existing full ROM-only Creative pipeline in a background process; Mesen and GME are runtime tools and the pinned reference is acquired by the pipeline. The private cache defaults to OUTPUT/Workbench in the canonical workspace. The build log and staging work remain private. Subsequent imports of the same ROM fingerprint reuse and verify the published cache. Alternatively open an existing verified library with **Open library** or `--library <absolute path>`.

## Explore

Search by name, ID, kind or tags; filter catalogue sections; select media and inspect its original provenance and loop record. Image and animation previews have play/pause, restart, step, seek, fit/native integer zoom and drag panning. WAV files can be played on Windows. Export the selected original media or use image media as a scene background or actor layer.

## Create

Use a background and independently timed layers. Every actor has start and turn coordinates, integer pixel scale, animation phase, visibility, and an authored period dividing the scene duration. Patrol movement is a linear out-and-back path. The scene wraps exactly because each track divides the export period. The scene's background animation is retimed to its duration. The layer list controls drawing order. Save and reopen a versioned JSON project with the corresponding source library loaded.

This first editor composes existing library media. Terrain-aware paths, respawn and the native per-level Creative Loop actor JSON remain available in the headless engine; editing those individual native tracks in the UI is future work. A flattened panorama can be a background. Source playback remains unchanged.

## Export

Export a lossless indexed GIF for scenes within the 256-color limit, an APNG for full-color animation or a PNG still. Exports use source dimensions and each scene export includes a JSON sidecar containing the recipe and SHA-256. Project references retain the game ID, ROM SHA-256, catalogue ID, relative media path, media SHA-256 and original evidence label. Movement is explicitly authored. Future cross-workbench exchange can use these identities, but importing external game objects is not implemented.

## Behavior notes (audit fixes)

- Animation frames are decoded once into a byte-budgeted cache (512 MiB), so scrubbing and loop wrap no longer re-decode a GIF from frame 0.
- A save dialog's own overwrite confirmation is honoured. Replacement is atomic: the export and its JSON sidecar are written and verified under temporary names, then moved over the old files. Failed or cancelled exports leave existing files untouched.
- Discarding a scene (New scene, Open project, Open library/ROM, closing the window) asks first when there are unsaved changes.
- Open ROM shows a progress bar, the latest build line, a Build log window and a Cancel button. Cancel kills the whole build process tree and removes the private staging folder; nothing is published. On Windows the build runs inside a Job Object (started suspended, so no child escapes it), because `taskkill /T` alone let a worker start a new Mesen during the kill. A successful build also removes its staging folder after publishing.

## Validation

Synthetic tests exercise independent motion, exact wrap, hash mismatch rejection, GIF/APNG/PNG output and invalid actor periods. The private native Tkinter smoke test opened the verified 1,313-entry catalogue (2,007 hashed files), loaded the World 1 map and a Goomba animation, built a 400 ms scene, verified exact wrap, and exported GIF and APNG (10 frames each, infinite repeat, every rendered tick verified) and inspected its still and the native Create tab. Selecting the ROM ZIP with the already verified matching library also confirmed fingerprint reuse. A fresh long ROM build through the GUI has not been rerun; the GUI calls the already verified CLI pipeline. The full local suite passed 313 tests, with 17 expected private-input or optional-tool skips.

Audit-fix pass (Linux, virtual display, synthetic library only): random-seek on a 4000x240, 300-frame GIF measured about 1.2 s per frame before and about 40 ms per frame after the cache; build streaming and cancel verified with a fake long command. Native Windows behaviour (dialogs, taskkill process-tree cancel, a real ROM build through the GUI) still needs testing on the owner's PC.
