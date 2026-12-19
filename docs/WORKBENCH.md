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

## Validation

Synthetic tests exercise independent motion, exact wrap, hash mismatch rejection, GIF/APNG/PNG output and invalid actor periods. The private native Tkinter smoke test opened the verified 1,313-entry catalogue (2,007 hashed files), loaded the World 1 map and a Goomba animation, built a 400 ms scene, verified exact wrap, and exported GIF and APNG (10 frames each, infinite repeat, every rendered tick verified) and inspected its still and the native Create tab. Selecting the ROM ZIP with the already verified matching library also confirmed fingerprint reuse. A fresh long ROM build through the GUI has not been rerun; the GUI calls the already verified CLI pipeline. The full local suite passed 313 tests, with 17 expected private-input or optional-tool skips.
