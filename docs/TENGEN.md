# Tetris (Tengen) sound library

Open the Tengen NES image or its single-ROM ZIP in Workbench. Identification uses SHA-256 93be1e87830a17024e89fde85d4adb28dd6976a01a825bd713b40f505401560b of the NES image. Other editions do not select this importer.

The Windows project uses TOOLS/GameMusicEmu/gme.dll under ROMMAGE. For another installation set SPRITEMINE_TENGEN_GME to the absolute path of a trusted Game Music Emu DLL. A verified cache can reopen without the DLL. No Mesen runtime, earlier HTML player or capture files are required.

Explore lists 4 music selections, 5 events and 12 effects. Select a cue and use Play WAV or Export selected media. Open sound archive launches the offline waveform player, including repeat playback and individual WAV downloads. It is stored under Audio/Tengen-Tetris-Audio.html in the private library. Do not publish the cache.

## Scope and verification

The source image stays read-only. The in-memory adapter calls the original driver at $CF79, queues one command at $CFB1 and steps $CFCA. Commands $04 through $19 except the $08 stop request produced distinct clips. The four music names follow the selection table at $A043. Some event and effect labels are tentative. The importer covers audio only.

Return ticks were measured on this revision from repeated sequences of the four channel pointers in RAM ($0220–$0223 and $022B–$022E), sampled after each update. The player preserves Loginska's initial pass and repeats the next pass. A separate clock probe maps ticks to samples. Playback renders twice and checks sample equality, channel agreement, levels and release margin. The 48 kHz mono WAVs and player are verified before cache publication.

To run synthetic tests in the development checkout with Pillow and pytest installed, use PowerShell.

    Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-SMB1'
    $env:PYTHONPATH = 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-SMB1\src'
    python -B -m pytest -q tests/test_tengen.py
