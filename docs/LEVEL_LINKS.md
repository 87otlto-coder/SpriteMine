# SMB3 level links and unreached layout blocks

`spritemine.level_links` decodes how areas lead to one another in SMB3 US PRG1 and what the 40
"special" layout blocks are. Outputs contain game data and stay private. Evidence labels:
`decoded` (read from ROM bytes by a rule taken from the disassembly, or produced by running the game's own
routine on `spritemine.cpu6502`) and `hypothesis` (consistent with the code, not confirmed in play).
The pinned [Southbird disassembly](https://github.com/captainsouthbird/smb3/tree/09b1bd81a788de8ceec664a34094e84ddb463117)
is read at run time only, after every byte is checked against the ROM; no source text is written out.

## Run

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$fixture = "F:\Dev\ROMMAGE\FIXTURE\SMB3"
python -m spritemine.level_links "F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip" "F:\Dev\ROMMAGE\OUTPUT\SMB3\Links-$stamp" "F:\Dev\ROMMAGE\REPORTS\SMB3\Links-$stamp" --fetch-reference --rgb-profile "$fixture\Palettes\MesenCE_2.2.1_2C02_default_rgb24.bin"
```

It takes about half a minute. Output: `level_links.json` (nodes and edges, the data a map UI needs),
`links.html` (every link in a table), `special_blocks.json` and `special_blocks.html` (the 40 blocks, drawn
when `--rgb-profile` is given), and the report folder's `level_links_report.json`. Optional test:
set `SPRITEMINE_TEST_ROM` and `SPRITEMINE_TEST_REFERENCE` (a checkout of the pinned disassembly) and run `python -m pytest tests\test_level_links.py`.

## Level header (9 bytes), decoded

`inventory_decode.level_header` read byte 6 incompletely; `level_links.decode_header` takes every field from the
`LEVEL1_` to `LEVEL5_` constants and `LevelLoad` (PRG030): alternate layout and objects pointers, alternate tileset
(low nibble of byte 6), vertical flag (bit 4), vertical scroll mode (bits 5-6), **pipes do not exit (bit 7)**, size,
start row, the 2P Vs flag, palettes, start column, background bank, initial action, music and clock. In all 222
built maps the header decodes. The block's own tileset is not in its bytes; it comes from the map slot or the
table that reaches it.

## How areas connect (all read from the code)

| Link | Trigger | Rule |
| --- | --- | --- |
| Map slot to level | world map tile | `Wn_ByRowType` (tileset), `Wn_LevelLayout`, `Wn_ObjSets` tables, from the earlier inventory |
| Alternate area ("alt") | enterable pipe tile or door in a level whose header has bit 7 of byte 6 set | `Level_JctCtl = 3`; the destination is the header's alternate layout, objects and tileset (`Level_JctInit`) |
| Exit to map | the same pipe or door when bit 7 is clear | `PipeEntryPrepare` action 1: `Level_JctCtl = 1`, `Level_ExitToMap` (`Level_PipeEnter`) |
| Big [?] area | pipe tile `TILE1_PIPETB2` | `Level_JctCtl = 2`; per world `LevelJctBQ_Layout`, tileset from `LevelJctBQ_Tileset`; inside it every such pipe toggles back |
| Generic end area | `TILE3_PIPETB5` (tileset mask bit 7) or `TILE8_PIPEH3_B` (bit 6) | `Level_JctCtl = 4`; `LevelJctGE_Layout` by world (World 4 has its own, `GenericW4L`) |
| In-level transit | `TILE1_PIPETB4`, or `TILE8_SCENPIPE_ENDV*` and `_ENDH1B` in vertical levels | action 5; the far end is not resolved here |
| Doors | `TILEA_DOOR2` anywhere, `TILEA_DOOR1` only in tileset 2 | same two outcomes as an alt pipe (`Player_DoSpecialTiles`) |
| End of level | end-of-level card object, treasure box (hypothesis), P-switch door object | `EndLevelCard_Exit`, `LevelEvent_TreasureBox`, `ObjNorm_PDoor`, each present in the reference and listed in the report |

Tile identity follows the game exactly: the tile ids are tested without regard to what the tile looks like in a
tileset, gated only by the vertical flag, `PipeTile_EnableByTileset` (read from the ROM) and the door tileset rule.
The same rules are unit tested with synthetic data.

**Arrival position.** After a level is loaded by its own loader, the game's `Level_JctCtl_Do` is run on the 6502
core for every pipe, door or object, with `Player_XHi` set to the entrance's screen. Destination pointers, tileset,
player x/y, vertical scroll and exit direction are what that code produced, not a transcription. The per-screen start
table (`Level_JctXLHStart` / `Level_JctYLHStart`) is filled by the departing level's own commands
(`LoadLevel_StoreJctStart`, commands whose top three bits are set); layout commands differ in length, so the tool
preloads the arrays with values the loader cannot write and sees which entries the loader replaced.
For World 1-1: the pipe on screen 8 leads to `W101_BonusL`, arriving on screen 0 at x $88, y $F0, coming out of the
bottom of a pipe, and the bonus area's header points back to `W101L`.

## Result (2026-12-17, from the ROM on this machine; not yet seen in the emulator)

| Measure | Result |
| --- | --- |
| Level maps analysed (block and tileset) | 222 of 222, no failures |
| Map slots | 340; 320 resolve to a level, 20 do not (19 are `$0000` placeholders; one, World 3 screen 1 row 7 column 8, points at the World 3 Hammer Bro layout under a Hills tileset and lands inside `W703L`, so it is not a block start) |
| Junction links with an arrival decoded by the game's code | 264 of 264, no errors |
| Links using the per-screen start table whose screen has an entry | 255 of 256; the exception is `BigQBlock8L`, screen 1: the game then uses whatever entry is left in RAM from the previous area (hypothesis, not tested) |
| Alt-area links | 229; 183 lead into an area whose own alt pointer returns to the origin, 41 into an area with no alt pointer, 5 are neither: chains through three areas (`W503L`, `W5T1L`, `W5T2L`) and one end area whose alt pointer does not resolve to a block (`W309_EndL`) |
| Other links | 11 into the Big [?] area, 16 returns from it, 8 generic end area, 105 in-level transit, 179 exits to the map |
| Exit to map by cause | end card objects, treasure box objects (hypothesis), pipes and doors in levels whose header says pipes exit |

Pipe tiles of the kinds above also occur in levels the player cannot use them in; the list is what the game's
tile test accepts, not a statement about reachability in play.

## The 40 other layout blocks

The earlier inventory left 151 of 372 layout blocks unattempted: 102 empty placeholders (header only), 9
byte-identical copies in the Underground bank, and 40 others. The tool classifies all 151 with three independent
checks: a label search of the pinned reference (tokens only), the ROM tables that name each block, and a scan of the
whole PRG for any 16-bit word equal to the block's address (a lead, not proof: operands in code collide).

- **Reached by a table (7)**: the 2P Vs battlefields `Vs_BattlefieldTypical` (entries 0-6 and 8-10), `Vs_BattlefieldLadders` (11) and `Vs_BattlefieldFountain` (7) through `Vs_Battlefields` (tileset 18); `GenericW4L` through `LevelJctGE_Layout[3]`; and three bonus-game layouts in `Bonus_LayoutData`. The code that reads that table fixes the index at 0, so only `BonusLayout_Typical` is used (reference comment, `MO_NSpade`).
- **No table reaches it (33)**: the Hammer Bro arenas `W8HBA`, `W8HBB`, `W2HBU` and `WxHBx`, `Vs_Unused`, `EmptyAirshipL`, and the `Unused*` levels. Several are linked to each other by header pointers (for example `Unused4L` and `Unused4_InnerL`, `Unused3L` and `Unused3_CHL`), so they form small pairs that nothing else enters. `UnusedPipeJc1L` and `UnusedPipeJc2L` are byte-identical to each other.
- Their tileset is a guess: the block's bytes do not name one. The tool tries every tileset whose A000 page holds the block (`PAGE_A000_ByTileset`) and draws the first that loads; the page states which. Three blocks (the Underground-bank duplicates of `Unused2E`, `Generic4` and `WxHBx`) cannot be loaded there and are drawn only through their twins.
- "Not reached" means no pointer table, label reference or header link in the pinned reference reaches the block. It does not prove the game never loads it: code that builds an address by arithmetic is not searched, and the byte scan lists leads for each block (`byte_pointer_hits`).

No World 8 map table in the reference names `W8HBA` or `W8HBB`. That is a statement about the reference tables, not an observation of the game.

## Not verified

- The rules are the disassembly's and the junction code ran on the project's 6502 core, which has no PPU and no
  interrupts. What MesenCE has confirmed is listed under the probe results below; the rest is unobserved.
- Where a pipe sits inside a level (which tile a player stands on) and whether a player can reach it is not checked.
- In-level transit pipes: only their positions are listed. The probe records where the game put the player out; no
  rule for the far end is derived.
- Vertical levels use the game's screen index formula from `LevelJct_GetVScreenH`, applied to the pipe's row.
- Table-started areas (airship, coin ship, King's room, Toad shop, junction tables, Vs, bonus) are `table_entry` edges
  read from the reference tables. Which of them the game really starts, and when, is not observed.

## Emulator probe (MesenCE)

`tools/m4_levels/link_probe.py` and `link_probe.lua` try each pipe and door link in the emulator and compare what
the game does (`Level_JctCtl`, `Level_PipeMove`, `Level_ExitToMap`, tileset, arrival position, layout pointer)
with the decoded edge. Each attempt loads the level the way `capture_level.lua` does, places the player beside the
entrance, holds a direction and logs the watched bytes per frame. Verdicts: `match`, `differs` (the game did
something else, a finding about the decoder), `not_entered` (no junction began; says nothing about the edge).
Player placement is a heuristic and is not a claim about gameplay: only positions and buttons (and the star and
invincibility timers, where stated) are written, never tiles, objects, velocities or power-ups.

```powershell
Set-Location F:\Dev\ROMMAGE\SOURCE\SpriteMine-Main
python tools\m4_levels\link_probe.py "F:\Dev\ROMMAGE\FIXTURE\Super Mario Bros. 3.zip" <level_links.json> <work dir> <report dir> --mesen <Mesen.exe> --fetch-reference --only W101L
```

Results are written to `link_probe.json` in the report folder. `--retry <earlier link_probe.json> --mode <mode>` tries
the entrances the earlier report did not decide again, in another way, and merges the results; a decided verdict is never
undone by a later attempt that does not trigger the entrance.

| Mode | How the entrance is reached |
| --- | --- |
| `drop` (default) | the player is dropped beside the entrance |
| `star_drag` | dragged there with the star timer held, as the star bot moves |
| `ride` | autoscroll levels: the level's own scroll is left running and the player kept on screen until the entrance appears. Needs an object list; `CoinShipL` has none in its header pairing and takes `CoinShipO`, the list the world map gives it (name it with `--only`) |
| `chain` | Big [?] return pipes: a pipe that arrives on the same screen of the area is entered first, then the return pipe is probed live |
| `vertical` | vertical levels: dragged from the start so the camera follows |
| `pswitch_door` | dragged to a P-switch (breaking the block first if needed), which is stomped, then on to the door |
| `below`, `lift` | ceiling pipes: jumping or swimming up into them, or being raised into them by position writes |
| `transit` | in-level transit pipes (all levels): where the game puts the player out is recorded |
| `transit_retry` | missed transit mouths: from underneath with a jump, or from above the level for a mouth on its top row |

### Probe finding: doors never exit to the map

The first probe run (346 entrances: 221 match, 40 differ, 85 not entered) showed the decoder wrongly called doors in
Bowser's castle (W80FL and W80F_AltL) map exits. In the code, a door only sets `Level_JctCtl` (1 when the level's pipes
exit, else 3); only `Level_PipeEnter`, reached by pipes, sets `Level_ExitToMap`. Control 1 runs `Level_JctInit`, the
alternate area. Doors and the P-switch door are therefore always `alt_area` links, and each two-tile-tall door is listed once.

The second probe run (259 entrances after the door fix: 174 match, 16 differ, 69 not entered) showed that for these
door links `Level_JctInit` does not move Mario. He arrives at the door he used. The decoder's position, from running the
junction routine on stale RAM, was wrong for control 1, so those arrivals now carry `keeps_player_position` and no x/y.

### Probe results (2026-12-17, MesenCE 2.2.1 on the project PC)

272 pipe and door entrances (each door listed once): **248 match the decoder, 0 differ, 24 not entered.** The 259 of
non-vertical levels were probed first (217 matched, 42 not entered); the 13 others (vertical levels, P-switch doors) are new.

| How it was decided | Matched | Still not entered after this mode |
| --- | --- | --- |
| plain drop | 213 | |
| star drag | 4 | 9 |
| ride (8 airship pipes, `W8BSL` and the coin ship) | 10 | 1 |
| chain (Big [?] return pipes) | 9 | 7 |
| vertical levels | 6 | 0 |
| P-switch doors | 6 | 1 |
| below, then lift (ceiling and covered pipes) | 0 | 6 |

For P-switch doors "match" covers the junction control, tileset and layout the game loaded, not the landing position.
Position is written by the probe, so this checks what the game does at an entrance, not that a player can reach it.
For doors in Bowser's castle, "match" covers the area loaded, not the landing position (the game keeps Mario at the door).

Real play: a recording of World 1-1 (private, not committed) was replayed without any position writes. The pipe at column
141 arrives in `W101_BonusL` at screen 0, x 136, y 240 (out of the bottom of a pipe), and the return pipe (column 22, row 16)
arrives in 1-1 at screen 9, x 24, y 384 (out of the top of a pipe). Both equal the decoded arrivals.

Not entered (untested, not shown wrong), 24 entrances:

| Entrances | Why the probe cannot enter them |
| --- | --- |
| 5 Big [?] return pipes (`BigQBlock2L` 77,13 and 17,25; `3L` 29,21; `4L` 61,21; `8L` 17,25) | no decoded pipe arrives on their screen of the area, so nothing leads the player there |
| 2 Big [?] return pipes (`BigQBlock5L` 125,20; `6L` 109,20) | the pipes that arrive there (`W505L`, `W610L`) could not be entered |
| `W505L` 36,23; `W610L` 76,24; `W203L` 139,22 | the mouth is covered by bricks or frozen munchers; opening it needs a power-up or a thrown object |
| `W501L` 12,7; `W5F2_AltL` 125,20; `W7F1_AltL` 18,4 | ceiling pipes with no footing within jumping distance (an empty drop, lava, a floor far below). Raising the player by position writes does not count as hitting the ceiling, so the game does not start the pipe; a player would fly in |
| 7 doors in `W3F1_AltL`; `W6F3_AltL` 14,9; `W80FL` 206,19; `W80F_AltL` 41,17 | no floor under the door (the game opens a door only for a player on the ground); `W6F3_AltL`'s door also never scrolled into view when the level's own scroll was left running |
| P-switch door in `W7F1L` 12,11 | its switch brick (17,12) is inside a solid brick floor three rows deep, so it cannot be bumped from below; breaking the bricks beside it needs a power-up |

#### In-level transit pipes

The decoder lists these mouths but names no far end, so there is nothing to compare the far end with. `match` here means
only that the game started the pipe movement it uses inside an area (`Level_PipeMove` action 5), started no junction, and
put the player out again inside the same map. Of 105 mouths: **81 match, 0 differ, 24 not entered.**

Observed exits (recorded in `link_probe.json` as `far_end`; no decoding rule is derived from them):

- 78 of the 81 came out at another listed mouth of the same level (within one column and four rows).
- 3 horizontal mouths in `W701_MazeL` (3,45; 7,45; 5,47) all came out at tile (1,44), which is not a listed mouth.

The coin ship had stayed frozen because the earlier attempts loaded it with an empty object list: it starts in the
state that waits for the autoscroll, which then never came.

Not entered, 24 mouths. The reasons come from the tiles around each mouth and, for the ceiling mouths, from the heights
reached in the emulator:

| Mouths | Why |
| --- | --- |
| 5 in each of `W7I1_PrizeL` and `W7I2_PrizeL` (4,12; 0,13; 0,14; 0,21; 14,21) | another pipe piece sits directly against the mouth, so there is no room for the player in front of it. In the game these are presumably only passed through (hypothesis) |
| `W701_MazeL` 6,35 and 6,43 | the same: a horizontal pipe lies against the mouth |
| `W701_MazeL` 6,20; 9,47; 10,67; 13,67; 0,99 (horizontal) | no floor at the mouth's height, and the game enters a sideways pipe only from the ground |
| `W705_UnderL` 66,17 and 29,18; `W702L` 118,16; `W701_MazeL` 2,77 and 14,84; `W706_MazeL` 13,66 and 4,70 (ceiling) | the floor underneath is too far down: the best jump left Mario's head 25 pixels or more short of the mouth |

"Not reachable by the probe" is not a claim that a player with a power-up, a platform or a moving object cannot get there.

Over all 377 entrances of the three kinds: 329 match, 0 differ, 48 not entered.
