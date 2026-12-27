# Tetris (Tengen) visual and sound library

Open the Tengen NES image or its single-ROM ZIP in Workbench. Identification uses SHA-256 93be1e87830a17024e89fde85d4adb28dd6976a01a825bd713b40f505401560b of the NES image. Other editions do not select this importer.

The Windows project uses TOOLS/GameMusicEmu/gme.dll under ROMMAGE. For another installation set SPRITEMINE_TENGEN_GME to the absolute path of a trusted Game Music Emu DLL. A verified cache can reopen without the DLL. Fresh builds also use the shared Mesen CE runtime and 192-byte RGB palette under FIXTURE/SMB3. External installs can set SPRITEMINE_SMB1_MESEN and SPRITEMINE_SMB1_PALETTE to the corresponding trusted files. The importer uses a private copy of the verified image and discards intermediate captures after success. No prior gallery is required.

Open ROM builds a v2 cache alongside any v1 audio library. Explore shows 44 visual entries under Graphics and Sprites. Select a preview to play or scrub, switch media for the PNG sheet, or choose Open visual gallery for grouped browsing, individual PNGs and timing JSON. The gallery lives at Visuals/Tengen-Tetris-Visuals.html. Verified v2 caches reopen without either runtime.

The gallery covers 8 background layers, 6 complete screens, 5 sampled clips, 7 pieces, 14 dancer tracks across two formations and 4 neutral-colour CHR sheets (1,024 tile slots). Temporary emulator RAM changes trigger bonus states and select rotations. The decoder checks each of 28 staged piece composites and 8 backgrounds with sprites restored against Mesen. Piece previews use observed play palettes and a 24-tick display cadence. Dancers preserve observed pose durations with horizontal travel removed. The gallery records capture recipes, hashes and frame numbers. Clip boundaries are excerpts. Coverage is not exhaustive.

Explore lists 4 music selections, 5 events and 12 effects. Select a cue and use Play WAV or Export selected media. Open sound archive launches the offline waveform player, including repeat playback and individual WAV downloads. It is stored under Audio/Tengen-Tetris-Audio.html in the private library. Do not publish the cache.

## Scope and verification

The source image stays read-only. The in-memory adapter calls the original driver at $CF79, queues one command at $CFB1 and steps $CFCA. Commands $04 through $19 except the $08 stop request produced distinct clips. The four music names follow the selection table at $A043. Some event and effect labels are tentative.

Return ticks were measured on this revision from repeated sequences of the four channel pointers in RAM ($0220–$0223 and $022B–$022E), sampled after each update. The player preserves Loginska's initial pass and repeats the next pass. A separate clock probe maps ticks to samples. Playback renders twice and checks sample equality, channel agreement, levels and release margin. The 48 kHz mono WAVs and player are verified before cache publication.

To run synthetic tests in the development checkout with Pillow and pytest installed, use PowerShell.

    Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-SMB1'
    $env:PYTHONPATH = 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-SMB1\src'
    python -B -m pytest -q tests/test_tengen.py tests/test_workbench.py

## ScummBucketBridge

Use Other games in ScummBucket and open the Tetris (Tengen) export. The existing bridge uses an smb3- prefix for all SpriteMine ROM cache folders. The game and edition come from the manifests. The bridge also generates its own placeholder identity room with SMB3 wording. It is excluded from the counts below.

The SpriteMine bundle build command recognises the verified Tengen ROM or ZIP. Pass --library to use a verified combined Workbench library. With no explicit library it builds or reuses one under --cache. The default parts export all 65 assets.

- sprites exports seven pieces and fourteen dancer performances as objects.
- terrain exports eight backgrounds as rooms.
- maps exports six screens, five motion clips and four CHR sheets as rooms.
- audio exports twenty-one WAVs and preserves four music loop ranges in samples.

Visual timing comes from the sheet sequence in game ticks. Repeating a clip for preview does not verify a seamless loop. Keep exports and catalogues private.
