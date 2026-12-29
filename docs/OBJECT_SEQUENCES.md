# Object sequences: coverage, naming, loops

How the sprite library's object and routine sequences are built (`sequences.py`, `animbundle.py`, `object_evidence.py`) and what is still open.

## Coverage
- The sprite run keeps every captured stretch that shows a pose no earlier stretch shows (`animation_sequences(cover_all=True)`, at most 60 per entry, each cut at 600 game frames). It used to keep three.
- A second stretch of the same state and facing that shows poses the first does not becomes a numbered variant, in captured order. A variant is marked "other tiles" when it draws CHR tiles the first sequence does not.
- Short sequences of two or more poses are exported for objects (hits, kicked shells and so on), named by their object state.
- A pose that no sequence uses and that was seen at least three times is exported as a single-pose still, titled with its pose number, object state and (for Mario) the Player_Frame values. Poses seen once or twice are not exported; the catalogue still lists them.
- Dropped fragments (`fragments_left_out`) are partial draws of a sprite that another captured pose shows whole; they stay dropped.

## Names
- A sequence is named an action only when the object's own routine says how its frame is chosen and the capture agrees (same number of poses and same hold length). Recorded in `extra.split.evidence` (routine, rule, expected hold and period). See `object_evidence.py`.
- Everything else is titled by what the capture shows ("cycle, 5 poses", "short, 3 poses ... killed", "single pose 4 of 9, state kicked"). No action is guessed.

## Loops
- An object cycle whose last pose differs from its first is cut to the longest stretch that returns to its first pose, keeping captured order and ticks (`closed_loop`). The cut is recorded in `extra.split.loop_trim`. A stretch that would keep less than half its frames is left whole.
- Routine-verified loops have been checked against the routine period (troopas, red troopas 16 frames; rotodisc 2).

## Not done
Naming from routines for most objects, routine-named entries (SObj_*), loop periods for objects whose routine was not read, and objects with no captured stretch of two or more poses.

## Export size and classes
- `bundle export-all --stills` now exports a still only for a sprite with no sequence. `--all-poses` adds a still for every pose that no sequence uses and that was seen 3 or more times (417 stills; the default export is 555 sprite bundles instead of 925).
- A folder built from several export runs needs one `classification.json` beside its `bundles` folder, or every asset shows as unclassified. `python tools/write_combined_classification.py <folder> <earlier classification.json> ...` writes it (composed and animated-terrain rooms take the record of the terrain room of the same name) and reports bundles left without a class.
