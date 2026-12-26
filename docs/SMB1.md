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

Replace the --mesen argument and its value with --inventory-only for inventory.json and SMB1.html. The full build also provides index.html, a verified JSON/SQLite Workbench library, the grouped character viewer and the environment atlas. Keep the output private. The temporary ROM copy and raw observations are discarded. Workbench reuses a verified cache.

## Verification and scope

- The 857 inventory rows include candidate sprite parts and audio references. Audio playback, music extraction and bridge support are outside this builder.
- inputs.json holds controller instructions and RAM staging rules. Each of 133 recordings is replayed and compared before publishing. Workers check pixels against the emulator and compare consecutive periods for loops. The 177 entries include staged poses and short sequences. PNG strips and timing JSON preserve source timing. APNG previews use rounded milliseconds at 60 ticks per second.
- The terrain parser runs in 55 area/world combinations. Workers compare tile numbers and palette attributes against PPU nametables and independently check output pixels. The 60 entries cover 32 stages, 19 bonus visits and 9 connections across 34 layouts. The top 32 pixels are omitted. Shared rooms repeat by route. Castles 4-4, 7-4 and 8-4 are linearised. Panoramas exclude sprite layers, moving platforms and dynamic palette effects.
- The workers run with interpreter optimisation disabled for data checks. The source ROM stays read only. Staging changes emulated state and does not demonstrate gameplay reachability.
