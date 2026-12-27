# Super Mario Bros. extraction

Use Workbench Open ROM with a .nes or single-ROM .zip. SHA-256 f61548fdf1670cffefcc4f0b7bdcdd9eaba0c226e3b74f8666071496988248de selects this builder. Other SMB1 revisions are unsupported.

The Windows checkout discovers the existing local Mesen CE runtime and RGB profile under ROMMAGE. For another installation set SPRITEMINE_SMB1_MESEN to the trusted Mesen.exe and SPRITEMINE_SMB1_PALETTE to the 192-byte Mesen CE 2.2.1 default 2C02 RGB24 file. Validated executable SHA-256 is 8ef403d6b9af32075416193914d7993ce8480b347fe1f20a0cfd9815374933e7. No prior captures or network connection are needed.

## Rebuild in PowerShell

Use Python 3.11 or later with Pillow installed. The example expects the project fixture layout and a new output folder.

    Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-SMB1'
    $env:PYTHONPATH = 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-SMB1\src'
    $fixture = 'F:\Dev\ROMMAGE\FIXTURE'
    python -m spritemine.cli smb1 "$fixture\ROMs\Super Mario Bros..zip" --out "$fixture\SMB1-Library" --palette "$fixture\SMB3\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin" --mesen "$fixture\SMB3\EmulatorRuntime\mesence-8ef403d6b9af3207-a76dbd831587ce04\Mesen.exe"
    python -m pytest -q tests/test_smb1.py

Replace the --mesen argument and its value with --inventory-only for inventory.json and SMB1.html. The visual build also provides index.html, a verified JSON/SQLite Workbench library, the grouped character viewer and the environment atlas. Keep the output private. The temporary ROM copy and raw observations are discarded. Workbench reuses a verified cache.

## Verification and scope

- The 857 inventory rows include candidate sprite parts and audio references. The separate audio pass plays the driver directly. The bridge export is described below.
- inputs.json holds controller instructions and RAM staging rules. Each of 133 recordings is replayed and compared before publishing. Workers check pixels against the emulator and compare consecutive periods for loops. The 177 entries include staged poses and short sequences. PNG strips and timing JSON preserve source timing. APNG previews use rounded milliseconds at 60 ticks per second.
- The terrain parser runs in 55 area/world combinations. Workers compare tile numbers and palette attributes against PPU nametables and independently check output pixels. The 60 entries cover 32 stages, 19 bonus visits and 9 connections across 34 layouts. The top 32 pixels are omitted. Shared rooms repeat by route. Castles 4-4, 7-4 and 8-4 are linearised. Panoramas exclude sprite layers, moving platforms and dynamic palette effects.
- The workers run with interpreter optimisation disabled for data checks. The source ROM stays read only. Staging changes emulated state and does not demonstrate gameplay reachability.

## Automatic audio in Workbench

Open ROM automatically captures 40 isolated audio cues alongside 177 sprite entries and 60 environment views. In Explore, select the audio section, choose a cue, then use Play WAV or Export selected media. Open sound archive launches the offline HTML player for waveform seeking, comparison and repeat playback. The alternative event FC-10 has an unconfirmed trigger.

This checkout finds the trusted local Game Music Emu DLL under ROMMAGE/TOOLS/GameMusicEmu/gme.dll. Elsewhere set SPRITEMINE_SMB1_GME to its absolute path. The DLL is required for extraction only. The reviewed local DLL SHA-256 is 406b6bc5c80b5b6126b27aa483d4230f8ed8d7697102c23fb79b4a4022ab3687.

On the first Open ROM after this change, a verified SMB1 creative-v1 cache supplies the visual entries for a new creative-v2 library. The original is retained. A clean import also needs the visual runtime above. A completed library reopens without either runtime. The standalone visual CLI remains available. Add --gme 'F:\Dev\ROMMAGE\TOOLS\GameMusicEmu\gme.dll' to the --mesen command for the combined library.

## Private audio player

Run the separate audio pass from this checkout with the trusted local Game Music Emu library. Choose a new output filename on subsequent runs. The player is self-contained and contains private audio.

    Set-Location -LiteralPath 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-SMB1'
    $env:PYTHONPATH = 'F:\Dev\ROMMAGE\SOURCE\SpriteMine-SMB1\src'
    python -m spritemine.smb1.audio 'F:\Dev\ROMMAGE\FIXTURE\ROMs\Super Mario Bros..zip' --gme 'F:\Dev\ROMMAGE\TOOLS\GameMusicEmu\gme.dll' --out 'F:\Dev\ROMMAGE\FIXTURE\SMB1-Archive\Audio\SMB1-Audio-Archive.html'
    python -m pytest -q tests/test_smb1_audio.py

The adapter calls the supplied image's own driver at $F2D0 in memory. Each isolated request runs twice. The publisher checks for silence, full-scale clipping, repeatability and release tails. Looping cues use a separate diagnostic run to locate three recurring driver entries. The playback copy contains no markers. Converted audio is mono 48 kHz 16-bit PCM. The selected 40 requests include seven low-time variants, with descriptive names and no assertion that all variants occur during normal gameplay. Event $FC/$10 has no verified in-game trigger. Workbench includes this player as Audio/SMB1-Audio-Archive.html alongside the individual WAV files.

## ScummBucketBridge

The SpriteMine bundle build command recognises the verified SMB1 ROM or ZIP and builds or reuses the combined Workbench library under --cache. Pass --library to use a verified one. The default parts export all 277 entries.

- sprites exports 177 actions. All actions of one actor belong to one object, with the action as the sequence title.
- terrain exports 60 level views as rooms.
- audio exports 40 WAVs with the loop ranges found from the driver markers.

Frame timing comes from the recorded game ticks. A loop is marked verified only for clips of kind Loop, where the next period in the emulator showed the same pictures. The game has no maps part. Keep exports and catalogues private.
