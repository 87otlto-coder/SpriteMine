"""World 1-1 enemies placed at their decoded spawn points and moving only by their own routines.

No emulator pictures and no run replay. The level's object list is copied in by the game's
``LevelLoad_CopyObjectList``; the game's ``Level_SpawnObjsAndBounce`` spawns the objects as a camera scrolls along
the level at a constant half pixel a frame with Mario parked at the left edge of the screen; the game's object
routines move and draw them (``Object_DoStateAction``, on ``spritemine.cpu6502``). Nothing touches the enemies, so
none is stomped or killed. Each enemy's life (from its spawn until the game removes it) is recorded and then all of
them are played at once from their own start, each looping, over the decoded terrain. Sprite art comes from the CHR
ROM and the colours from the game's ``Setup_PalData``.

Labels: terrain decoded; spawn and movement decoded (the game's code, not copied rules); poses drawn by the game's own
draw routines. Not shown: anything Mario does, and objects the enemies create (fire from the plants).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / d) for d in ("m4_levels", "m4_sprites")] + [str(HERE)]

import native_check  # noqa: E402
import sprite_run  # noqa: E402
import world11_objects as w11  # noqa: E402
import world11_playback as pb  # noqa: E402
import enemy_check as ec  # noqa: E402
import asset_rebuild as ar  # noqa: E402
import loop_config as lc  # noqa: E402
import creative_panorama as cp  # noqa: E402
from PIL import Image  # noqa: E402

from spritemine import cpu6502, creative_loop as cl, gif_frames as gf, inventory, level_build as lb, object_spawn, sprite_capture as sp  # noqa: E402
from spritemine.enemy_loops import object_list_for as el_pick  # noqa: E402
from spritemine.unified.quality import changed_fraction  # noqa: E402

SPEED = 2                 # frames per camera pixel (half a pixel a frame)
MAX_LIFE = 600           # frames of one enemy's life that are kept
SLACK = 1100             # extra frames recorded when the first ones may be trimmed away
CARD_SKIP = 30           # frames of a new card (empty box, half drawn) left out of its loop
DRY_BONES = 63           # OBJ_DRYBONES
LOOP = 640               # frames of the loop of the other levels (a multiple of every enemy cycle below)
ROTO_CYCLE = 160         # a Roto-Disc is back at the same place every 160 frames (measured)
BOOM_CYCLE = 320         # the loop taken from the boss's running and crouching
STOMPS = (360,)      # life frames at which an authored stomp collapses a Dry Bones (it then stands up by itself)
POOF_FRAMES = 31         # the SObj_Poof animation length in the library
PERIOD = MAX_LIFE + 2 * POOF_FRAMES + 8


SUN_COLUMN = 5 * 256 + 180     # where the Angry Sun is started (see life); left unchanged in levels too narrow for it
AUTHORED_MARIO = True     # False: Mario parked at the camera's left edge, as before PR 95
BOO_MARIO_UP = 96         # composed rooms only: Mario's authored height for recording a Boo, above the floor (a Boo follows Mario's height)
MARIO_Y_OVERRIDE: int | None = None   # set around one recording; None: the usual height
SWEEP_SPAN = 320          # frames of Mario's authored path, out and back; divides the 640-frame loop twice


def sweep_mario_x(tick: int, camera_x: int) -> int:
    """Authored Mario path for the panoramas: from 24 px to 184 px right of the camera's left edge and back, one pixel a frame.
    Enemies that seek or flee Mario (Koopalings, Boos, Hot Foots, the Angry Sun, Thwomps, Lakitus) read his position; a Mario
    parked at the left edge made them all go left. The path is authored, not a recording of play."""
    return camera_x + 24 + abs((tick % SWEEP_SPAN) - SWEEP_SPAN // 2)


def sweep_mario_flip(tick: int) -> int:
    """Player_FlipBits for the same path: $40 (facing right) on the way out, $00 (facing left) on the way back."""
    return 0x40 if (tick % SWEEP_SPAN) < SWEEP_SPAN // 2 else 0x00


def _steady(entry: dict) -> bool:
    """Walkers and plants keep the camera they were recorded with, so their recordings do not change."""
    from spritemine import enemy_loops as el
    name = entry.get("name")
    return bool(name) and (el.is_walker(name) or el.is_plant(name))


def life(make_game, entry: dict, width: int, labels: dict, trim: bool = False, stomp_at: tuple | None = None,
         height: int = 0, alone: bool = False, camera_y: int | None = None, mario_at=None) -> dict | None:
    # mario_at: staged recording (staging.json). A function of the life frame (frames recorded so far) that says whether Mario stands
    # at the object (True) or far away (False, half a 256-px wrap from it: the game compares only the low byte of the X distance).
    # alone: also remove every other object while waiting for this one. The game has five enemy slots and spawns an entry
    # only on the frame its column is looked at, so earlier enemies still alive can keep a later one from ever appearing.
    """Run the game with only this one decoded entry kept alive (every other object slot is cleared as soon as it is
    spawned) and a camera that scrolls up to it, then follows it so the game never despawns it for being off screen.
    Returns its life from spawn until the game removes it (walked off a ledge, killed by the level) or MAX_LIFE."""
    game = make_game()
    m, L = game.m, labels
    # A Hammer Bro (and the other Bros) in a treasure-box battle room only stays if the game was entered from the map
    # through that battle: ObjInit_HammerBro compares Map_EnterViaID with BattleEnemy_ByEnterID and otherwise removes it.
    for name, enter in (("OBJ_HAMMERBRO", 3), ("OBJ_BOOMERANGBRO", 4), ("OBJ_HEAVYBRO", 5), ("OBJ_FIREBRO", 6)):
        if L.get(name) == entry["id"]:
            m.write(L["Map_EnterViaID"], enter)
    ex, ey = entry["x"] * 16, entry["y"] * 16
    state = {"slot": None, "snap": None}
    stomped: list = []
    # A Roto-Disc is placed at its pivot but the object is the disc, which starts a radius away from it
    discs = {v for k, v in labels.items() if k.startswith("OBJ_ROTODISC")}      # single and dual discs
    bosses = {v for k, v in labels.items() if k.startswith("OBJ_BOOMBOOM")}
    # The decoded y of a Boom-Boom is not where the game puts it (measured in 4-F2: decoded 624, spawned at 368), so a
    # boss is matched by its column only.
    reach = (96, 96) if entry["id"] in discs else (16, 4000) if entry["id"] in bosses else (16, 32)

    def before(slot: int):
        if state["slot"] is not None and slot != state["slot"]:
            m.write(L["Objects_State"] + slot, 0)
        else:
            for i in range(256):
                m.write(L["Sprite_RAM"] + i, 0xF8 if i % 4 == 0 else 0)
            if slot == state["slot"] and entry["id"] == DRY_BONES and len(frames) in (STOMPS if stomp_at is None else stomp_at):
                # Authored: the stomp Mario would give. This is what the game's own hit code does to Dry Bones (it does not
                # die: Var5 = 9 and it stops); crumbling, reassembling and standing up again are then the game's routine.
                m.write(L["Objects_Var5"] + slot, 9)
                m.write(L["Objects_XVel"] + slot, 0)
                stomped.append(len(frames))

    def after(slot: int):
        st, ident = m.read(L["Objects_State"] + slot), m.read(L["Level_ObjectID"] + slot)
        x = m.read(L["Objects_XHi"] + slot) << 8 | m.read(L["Objects_X"] + slot)
        y = m.read(L["Objects_YHi"] + slot) << 8 | m.read(L["Objects_Y"] + slot)
        if alone and state["slot"] is None and st == 2 and (ident != entry["id"] or abs(x - ex) > reach[0] or abs(y - ey) > reach[1]):
            m.write(L["Objects_State"] + slot, 0)
            return
        if state["slot"] is None and st == 2 and ident == entry["id"] and abs(x - ex) <= reach[0] and abs(y - ey) <= reach[1]:
            state["slot"] = slot
            if ident == L.get("OBJ_ENEMYSUN"):
                # Authored start: the Angry Sun hangs in the corner of the screen and only starts to circle and swoop once
                # the level has scrolled to its fifth screen (Sun_WaitFarEnough: Objects_XHi = 5 and X >= 176). The panorama
                # starts it there; what it then does (circling, swooping down toward Mario, climbing back) is the game's.
                m.write(L["Objects_XHi"] + slot, SUN_COLUMN >> 8)
                m.write(L["Objects_X"] + slot, SUN_COLUMN & 0xFF)
                state["jump_cx"] = max(0, min(width - 256, SUN_COLUMN - 100))
        if slot == state["slot"]:
            state["snap"] = (st, ident, x, y,
                             bytes(m.read(L["Sprite_RAM"] + i) for i in range(256)),
                             bytes(m.read(L["PatTable_BankSel"] + i) for i in range(8)),
                             m.read(L["Objects_Var5"] + slot))

    cx = max(0, ex - 300)
    vertical = height > 240          # a vertically scrolling level: the camera goes down to the enemy and then follows it
    cy = max(0, ey - 300) if vertical else 239 if camera_y is None else camera_y
    frames: list = []
    natural = False
    for tick in range(4000):
        row = SimpleNamespace(camera_x=cx, camera_y=cy, mario_x=sweep_mario_x(tick, cx) if AUTHORED_MARIO else cx + 8, mario_flip=sweep_mario_flip(tick), mario_y=MARIO_Y_OVERRIDE if MARIO_Y_OVERRIDE is not None else cy + 200 if vertical else 384)
        if mario_at is not None:
            row.mario_x = ex + 8 if state["slot"] is not None and mario_at(len(frames)) else ex + (128 if ex < 128 else -128)
        state["snap"] = None
        game.frame(row, hooks=(before, after))
        snap = state["snap"]
        if state.get("jump_cx") is not None:
            cx, state["jump_cx"] = state["jump_cx"], None
            continue
        if state["slot"] is None:
            if tick % SPEED == 0:
                cx = min(cx + 1, width - 256)
                if vertical:
                    cy = min(cy + 1, height - 240)
            continue
        if snap is None or snap[0] != 2 or snap[1] != entry["id"]:
            natural = True
            break
        frames.append({"camera_x": cx, "camera_y": cy, "x": snap[2], "y": snap[3], "oam": snap[4], "banks": snap[5], "var5": snap[6]})
        target = max(0, min(width - 256, snap[2] - 128))
        cx += max(-1, min(1, target - cx))          # the camera follows at up to a pixel a frame
        if vertical:
            cy += max(-1, min(1, max(0, min(height - 240, snap[3] - 120)) - cy))
        if len(frames) >= MAX_LIFE + (SLACK if trim else 0):
            break
    # Other levels only (the World 1-1 panorama stays as approved): leave out the frames before the enemy is drawn well inside
    # the view. An object the game has spawned but not drawn yet (a Podoboo waiting in the lava), or one still entering at the
    # edge of the camera, would otherwise leave the first frame of the loop without a sprite.
    if trim:
        def inside(f):
            xs = [f["oam"][4 * k + 3] for k in range(64) if f["oam"][4 * k] < 0xEF]
            return bool(xs) and 40 <= min(xs) and max(xs) <= 208
        lead = next((i for i, f in enumerate(frames) if inside(f)), 0)
        frames = frames[lead:]
        state["lead"] = lead
    turned = None
    if trim and entry["id"] == DRY_BONES and stomped:
        # A Dry Bones that has stood up again walks back (it faces the parked Mario); the loop ends where it is back at its
        # starting spot, and the loop's restart is the one authored turn to face its first way again.
        up = next((i for i, f in enumerate(frames) if i and frames[i - 1]["var5"] and not f["var5"]), None)
        if up is not None:
            back = next((i for i in range(up, len(frames)) if frames[i]["x"] <= frames[0]["x"]), None)
            if back is not None:
                frames, turned = frames[:back], back
    if not frames:
        return None
    return {"id": entry["id"], "slot": state["slot"], "start": (frames[0]["x"], frames[0]["y"]), "frames": frames,
            "removed_by_game": natural, "entry_index": None, "authored_stomps_at_life_frame": stomped, "loop_closed_by_walking_back": turned is not None,
            "lead": state.get("lead", 0)}


def is_cfire(entry: dict) -> bool:
    return (entry.get("name") or "").startswith("OBJ_CFIRE_")


CHNGTILE_4WAY = 0x15            # CHNGTILE_4WAYCANNON
CFIRE_FOLLOW = True                 # the camera follows the shot of a cannon to the edge of the level (--no-follow-shots: hold it at the generator)
CFIRE_FRAMES = LOOP * 2 + 20     # a cannon's recording: two loops, so the closing window search has something to choose from


def cfire_life(make_game, entry: dict, width: int, labels: dict, height: int = 0) -> dict | None:
    """The life of a cannon-fire generator (``OBJ_CFIRE_*``, kept in the CannonFire arrays, not in an object slot). The harness
    never ran CannonFire_UpdateAndDraw, so none of them ever fired. Here the game's own routine runs each frame with the camera
    held where the generator is in range (it fires only within the screen, 32 px or more from its edge), every other generator
    and every object it did not create is removed, and the sprites of the bullets it creates (and whatever it draws) are
    recorded. Returns ``None`` when nothing was ever drawn. Bullets and wrenches fired are the game's; the Mario path is authored."""
    game = make_game()
    m, L = game.m, labels
    ex, ey = entry["x"] * 16, entry["y"] * 16
    mine: set = set()
    stepping = {"on": False}
    four_way = entry["name"] == "OBJ_CFIRE_4WAY"
    cannon_phase = 0                      # 0 = the tiles as the level was loaded (90 degrees in both airships), 1 = 45 degrees

    def before(slot: int):
        if slot not in mine and stepping["on"]:
            m.write(L["Objects_State"] + slot, 0)

    cx = max(0, ex - 300)
    goal = max(0, min(width - 256, ex - 100))
    # the generator fires only while it is not above the top of the screen (CannonFire_Y >= Level_VertScroll), so the camera
    # is held at the generator's height, not at the bottom of the scroll range
    cy = max(0, min(239 if height <= 240 else height - 240, ey + 16 - 120))
    frames: list = []
    arrived = False
    for tick in range(CFIRE_FRAMES + 900):
        row = SimpleNamespace(camera_x=cx, camera_y=cy, mario_x=sweep_mario_x(tick, cx) if AUTHORED_MARIO else cx + 8,
                              mario_flip=sweep_mario_flip(tick), mario_y=cy + 200 if height > 240 else 384)
        for s in range(8):                                  # only this generator
            cid = m.read(L["CannonFire_ID"] + s)
            gx = m.read(L["CannonFire_XHi"] + s) << 8 | m.read(L["CannonFire_X"] + s)
            if cid and abs(gx - ex) > 8:
                m.write(L["CannonFire_ID"] + s, 0)
        stepping["on"] = True
        game.frame(row, hooks=(before, None))
        stepping["on"] = False
        known = {s for s in range(8) if m.read(L["Objects_State"] + s)}
        game.pages(7, game.c000)
        if four_way:                  # its balls are special objects, the smoke a brick-bust effect (neither ran before)
            m.write(L["Player_HaltGame"], 0)
            m.call(L["SpecialObjs_UpdateAndDraw"])
        m.x = 7
        m.call(L["CannonFire_UpdateAndDraw"])
        if four_way:
            m.call(L["BrickBusts_DrawAndUpdate"])
            if m.read(L["Level_ChgTileEvent"]) == CHNGTILE_4WAY:      # ChngTile_32x32 swaps the 2x2 tiles between 90 and 45 degrees
                m.write(L["Level_ChgTileEvent"], 0)
                cannon_phase ^= 1
        game.pages(5, game.c000)
        for s in range(8):
            if m.read(L["Objects_State"] + s) and s not in known:
                mine.add(s)
        mine = {s for s in mine if m.read(L["Objects_State"] + s)}
        if not arrived and cx < goal and tick % SPEED == 0:
            cx = min(cx + 1, goal)
            continue
        if not arrived and cx < goal:
            continue
        arrived = True
        shot = next((s for s in sorted(mine) if m.read(L["Objects_State"] + s)), None) if CFIRE_FOLLOW and not four_way else None
        frames.append({"camera_x": cx, "camera_y": cy, "x": ex, "y": ey,
                       "oam": bytes(m.read(L["Sprite_RAM"] + i) for i in range(256)),
                       "banks": bytes(m.read(L["PatTable_BankSel"] + i) for i in range(8)), "var5": 0,
                       "cannon_phase": cannon_phase})
        # A shot the generator made flies on until the game removes it. The camera that holds the generator in range lets the game
        # remove it 256 px from the generator (off screen); follow it instead (up to 3 px a frame, authored) so it goes on to the edge
        # of the level, and come back to the generator once the shot is gone.
        if shot is not None:
            sx = m.read(L["Objects_XHi"] + shot) << 8 | m.read(L["Objects_X"] + shot)
            want = max(0, min(width - 256, sx - 128))
        else:
            want = goal
        cx += max(-3, min(3, want - cx))
        if len(frames) >= CFIRE_FRAMES:
            break
    if not any(any(f["oam"][4 * k] < 0xEF for k in range(64)) for f in frames):
        return None
    return {"id": entry["id"], "slot": 0, "start": (ex, ey), "frames": frames, "removed_by_game": False, "entry_index": None,
            "authored_stomps_at_life_frame": [], "loop_closed_by_walking_back": False, "cfire": True,
            "four_way": four_way}


STAGING = json.loads((HERE / "staging.json").read_text("utf-8")) if (HERE / "staging.json").exists() else {}
KING_FRAMES = 960                       # 5 cycles of the 192-frame pose cycle the game's own king code repeats
KING_FIRST_TICK = 1                     # the poses repeat every 192 ticks from tick 1 (tick 0 is the set-up call)
KING_PALETTE_GROUP = 3                  # BG palette of the dialogue box (matches MesenCE: border 2C, fill 3C, text and edge black)


def king_life(make_game, entry: dict, labels: dict, world: int, height: int = 0, chr_rom: bytes = b"") -> dict | None:
    """The throne-room scene (OBJ_TOADANDKING). The object list holds one entry that only starts the scene; the king, Toad and
    the courtiers are drawn by ``Cinematic_ToadAndKing`` (PRG024), which the harness never called. Run it the way the game does
    after the room is loaded (``Cine_ToadKing`` set, World_Num of the room's world, the "HELP" bubble still on the map so the
    first message is the one shown) and record its sprites and the nametable writes it queues in Graphics_Buffer (the dialogue
    box and the typed text; the harness plays the NMI's part by emptying the buffer after each frame).
    Decoded: positions, poses, box, text and timing are the game's routine, on ``spritemine.cpu6502``. Authored: the scene stays
    on the finished message until the loop restarts (the game waits for the A button, which nothing here presses). Not shown:
    Mario."""
    from spritemine import nametable_writes as nw
    game = make_game()
    m, L = game.m, labels
    m.write(L["World_Num"], world)
    m.write(L["Cine_ToadKing"], 1)
    m.write(L["Map_Objects_IDs"], 1)
    frames: list = []
    tiles: dict = {}
    snaps: list = [()]
    cy = max(0, height - 192)       # the throne room fills the bottom 192 lines of the 432-line room, the status bar the rest (MesenCE: same rows)
    bank = None
    for tick in range(KING_FIRST_TICK + KING_FRAMES):
        game.frame(SimpleNamespace(camera_x=0, camera_y=cy, mario_x=8, mario_y=200))
        game.pages(24, game.c000)
        m.x = 0
        m.call(L["Cinematic_ToadAndKing"])
        count = m.read(L["Graphics_BufCnt"])
        if count:
            nw.apply(tiles, bytes(m.read(L["Graphics_Buffer"] + i) for i in range(count)))
            m.write(L["Graphics_BufCnt"], 0)
            m.write(L["Graphics_Buffer"], 0)
            snaps.append(tuple(sorted(tiles.items())))
        bank = m.read(L["PatTable_BankSel"] + 1) or bank
        if tick >= KING_FIRST_TICK:
            frames.append({"camera_x": 0, "camera_y": cy, "x": entry["x"] * 16, "y": entry["y"] * 16,
                           "oam": bytes(m.read(L["Sprite_RAM"] + i) for i in range(256)),
                           "banks": bytes(m.read(L["PatTable_BankSel"] + i) for i in range(8)), "var5": 0, "nt": len(snaps) - 1})
    if not any(any(f["oam"][4 * k] < 0xEF for k in range(64)) for f in frames):
        return None
    # the writes of the set-up ticks belong to the first frame of the loop only if they happened before it: the scene restarts blank
    first = frames[0]["nt"]
    return {"id": entry["id"], "slot": 0, "start": (entry["x"] * 16, entry["y"] * 16), "frames": frames, "removed_by_game": False,
            "entry_index": None, "authored_stomps_at_life_frame": [], "loop_closed_by_walking_back": False, "king": True,
            "king_snaps": snaps, "king_first_snap": first, "king_bank": bank}


def camera_candidates(entry: dict, vertical: bool) -> list[int]:
    """Fixed camera heights to try, in order, for an object of a horizontally scrolling level that was never drawn with the usual
    camera (bottom of the 240-line scroll range, 239): the height that centres the object, then the top. Nothing for a vertical
    level, whose camera already follows the object."""
    if vertical:
        return []
    centred = max(0, min(239, entry["y"] * 16 + 16 - 120))
    return [c for c in dict.fromkeys((centred, 0)) if c != 239]


def drawn_frames(inst: dict | None) -> int:
    """Frames of a recording in which the game drew at least one hardware sprite (a Y byte below $EF)."""
    return sum(any(f["oam"][4 * k] < 0xEF for k in range(64)) for f in inst["frames"]) if inst else 0


def screen_top_risk(inst: dict, margin: int = 48) -> bool:
    """True when the object, in some recorded frame, is within ``margin`` px of the top of the view it was recorded in."""
    return any("y" in f and "camera_y" in f and f["y"] - f["camera_y"] < margin for f in inst["frames"])


def life_any_camera(make_game, entry: dict, width: int, labels: dict, trim: bool = True, height: int = 0) -> dict | None:
    inst = _life_any_camera(make_game, entry, width, labels, trim, height)
    return _lift_camera(make_game, entry, width, labels, trim, height, inst)


def bottom_risk(inst: dict | None, limit: int = 0xB0) -> int:
    """The lowest hardware sprite top (Y byte) of a recording that is drawn, or 0: below ``limit`` (176) a 16-line sprite reaches the
    status bar at line 192, and the game hides the lower sprites of an object there."""
    ys = [f["oam"][4 * k] for f in (inst["frames"] if inst else []) for k in range(64) if f["oam"][4 * k] < 0xEF]
    return max(ys, default=0)


def _lift_camera(make_game, entry, width, labels, trim, height, inst):
    """An object that dives (a Thwomp drop, a flying Paratroopa) is cut at the bottom of the playfield when the fixed camera sits too
    high for it: record it again with the camera moved down until its lowest sprite is at line 160 (at most 239). Authored camera;
    walkers and plants are not touched."""
    if not inst or not trim or height > 240 or _steady(entry) or "PODOBOO" in (entry.get("name") or "") or bottom_risk(inst) <= 0xB0:
        return inst
    cam = inst["frames"][0].get("camera_y", 239)
    new = min(239, cam + bottom_risk(inst) - 160)
    if new <= cam:
        return inst
    for alone in (bool(inst.get("alone")), not inst.get("alone")):
        other = life(make_game, entry, width, labels, True, height=height, alone=alone, camera_y=new)
        if other and drawn_frames(other) >= 0.9 * drawn_frames(inst) and bottom_risk(other) < bottom_risk(inst) and not screen_top_risk(other, 8):
            other["alone"] = alone
            other["camera_override"] = new
            other["lifted_from_camera"] = cam
            return other
    return inst


def _life_any_camera(make_game, entry: dict, width: int, labels: dict, trim: bool = True, height: int = 0) -> dict | None:
    """life() as the panoramas have always run it (camera 239, then alone), and only if that recorded no frame with a sprite
    drawn, the other camera heights of camera_candidates. An entry that was drawn the old way is therefore recorded exactly as
    before. If no camera shows it, the usual recording is returned (the object exists but is never drawn)."""
    inst = life(make_game, entry, width, labels, trim, height=height)
    if not inst and trim:
        inst = life(make_game, entry, width, labels, True, height=height, alone=True)
        if inst:
            inst["alone"] = True
    if inst and trim and drawn_frames(inst) and height <= 240 and screen_top_risk(inst):
        # recorded with the camera at the bottom of the scroll range (239): an object whose y is within 48 px of the top of that
        # view (a Roto-Disc swinging up from its pivot) loses the part drawn above it. Record it again with the camera centred.
        cam = camera_candidates(entry, False)[0] if camera_candidates(entry, False) else None
        if cam is not None:
            for alone in (bool(inst.get("alone")), not inst.get("alone")):
                other = life(make_game, entry, width, labels, True, height=height, alone=alone, camera_y=cam)
                if other and drawn_frames(other) >= 0.9 * drawn_frames(inst) and not screen_top_risk(other):
                    other["alone"] = alone
                    other["camera_override"] = cam
                    other["moved_from_camera_239"] = True
                    return other
    if drawn_frames(inst) == 0 and trim:
        for cam in camera_candidates(entry, height > 240):
            for alone in (False, True):
                other = life(make_game, entry, width, labels, True, height=height, alone=alone, camera_y=cam)
                if drawn_frames(other):
                    other["alone"] = alone
                    other["camera_override"] = cam
                    return other
    return inst


def plant_pages(prg: bytes, table: int) -> list[int]:
    """PlantInfest_PatTablePerACnt as far as the game reads it: the byte in front holds the counter's limit (26), and the
    counter goes back to 0 on reaching it, so the table's last byte is never shown."""
    return list(prg[table:table + prg[table - 1]])


def animation_pages(tileset: int, base: int, regular: list[int], plant: list[int]) -> tuple[list[int], int]:
    """The CHR pages the game swaps into the second background half, and the frames each stays (prg030, the animation
    code). ``base`` is the level's own page, ``regular`` the four PT2_Anim pages, ``plant`` the plant infestation table.
    Not modelled: a running P-switch."""
    if tileset == 5:                               # World 7 plant levels have their own table, a step every 8 frames
        return plant, 8
    if tileset == 7:                               # toad houses do not animate
        return [base], 8
    if tileset == 10:                              # airship tileset: page $6A stands still, others step by two to $74
        if base == 0x6A:
            return [base], 4
        pages, page = [], base
        while page not in pages:
            pages.append(page)
            page = 0x70 if page + 2 == 0x76 else page + 2
        return pages, 4
    return regular, 8


def terrain_layer(checker, worker, level: dict, level_name: str, seed: bytes, make_game):
    """What the panorama draws behind the sprites: (level with the loader's grid, CHR pages, the animated page numbers it
    cycles with the frames each stays, palette override or None). terrain_check.py compares exactly this with the emulator."""
    grid = lb.run_loader(worker.rom.prg, worker.assembly, level["prg_offset"], level["tileset"],
                         max((level["world"] or 1) - 1, 0), seed)["grid"]
    shown = dict(level, grid=grid)
    pages0 = checker.renderer.pages(shown, level["tileset"])
    offsets = worker.assembly.label_offsets
    table = offsets["PlantInfest_PatTablePerACnt"]
    anim, ticks = animation_pages(level["tileset"], pages0[2], [worker.rom.prg[offsets["PT2_Anim"] + i] for i in range(4)],
                                  plant_pages(worker.rom.prg, table))
    # The level decoder's static palette table is only verified for World 1-1; for any other level the background
    # colours are the ones the game's own Setup_PalData produced.
    palette = list(make_game().palette[:16]) if level_name != w11.LEVEL else None
    return shown, pages0, (anim, ticks), palette


def run(rom_path: Path, levels: Path, library: Path, movie_capture: Path | None, output: Path, report: Path, files: dict,
        rgb_profile: Path, step: int, level_name: str = w11.LEVEL, stack: int = 0, loops: Path | None = None,
        mode: str = 'source', dump_frames: Path | None = None) -> dict:
    # dump_frames: write each entry's closed loop (the frames after its loop setting is applied) to this file and stop, without
    # drawing the panorama. The composed rooms (enemy_loops_run) read it. Nothing is created under output or report.
    if mode not in ('source', 'creative') or step < 1:
        raise ValueError('Invalid panorama mode or export step')
    for target in (output, report):
        if target.exists() and not dump_frames:
            raise FileExistsError(f"Refusing to overwrite: {target}")
    if dump_frames and dump_frames.exists():
        raise FileExistsError(f"Refusing to overwrite: {dump_frames}")
    scratch = Path(tempfile.mkdtemp(prefix="enemies-"))
    try:
        checker = native_check.Checker(rom_path, scratch, files, Path(sys.executable), rgb_profile)
        worker = sprite_run.Worker(rom_path, scratch, files, Path(sys.executable), rgb_profile)
        rgb = rgb_profile.read_bytes()
        level_json = next(p for p in sorted(levels.glob("world*/*.json"))
                          if json.loads(p.read_text("utf-8"))["name"] == level_name)
        level = json.loads(level_json.read_text("utf-8"))
        seed = bytes.fromhex((movie_capture / "seed.txt").read_text().strip()) if movie_capture else b"\x00" * 8
        game = None
        labels = {**worker.assembly.constants, **worker.assembly.labels}
        width = len(level["tiles"][0]) * 16
        height = len(level["tiles"]) * 16 if level["vertical"] else 0
        entries = el_pick(level)["objects"]

        def make_game():
            return ar.Rebuild(worker.rom.prg, worker.assembly, level, el_pick(level)["prg_offset"], 0, seed)

        lives = []
        for n, entry in enumerate(entries):
            if entry["name"] == "OBJ_TOADANDKING":
                inst = king_life(make_game, entry, labels, int(level_name[3]) - 1 if level_name.startswith("KNG") else 0, len(level["tiles"]) * 16, worker.rom.chr)
                if inst:
                    inst["entry"] = n
                    lives.append(inst)
                continue
            from spritemine import enemy_loops as el
            why = el.undecoded_spot(entry, level["tiles"])
            if why:
                print(f"asset_enemies: {level_name} entry {n} {entry['name']} left out: {why}", file=sys.stderr)
                continue
            global MARIO_Y_OVERRIDE
            if dump_frames and entry["id"] == labels.get("OBJ_BOO") and height <= 240:
                MARIO_Y_OVERRIDE = 384 - BOO_MARIO_UP
            try:
                inst = life_any_camera(make_game, entry, width, labels, level_name != w11.LEVEL, height=height)
            finally:
                MARIO_Y_OVERRIDE = None
            if (not inst or drawn_frames(inst) == 0) and is_cfire(entry) and level_name != w11.LEVEL:
                inst = cfire_life(make_game, entry, width, labels, height) or inst
            if inst:
                inst["entry"] = n
                lives.append(inst)
        shown, pages0, (anim, ticks), override = terrain_layer(checker, worker, level, level_name, seed, make_game)
        cache: dict = {}

        def terrain(bank1: int):
            if bank1 not in cache:
                cache[bank1] = checker.renderer.image(
                    shown, level["tileset"], (pages0[0], pages0[1], bank1 & 0x7E, (bank1 & 0x7E) + 1),
                    override).convert("RGBA")
            return cache[bank1]

        size = terrain(anim[0]).size      # every page gives the same size
        cy = min(239, size[1] - pb.VIEW_H)
        palette = make_game().palette
        quant = Image.new("P", (1, 1))
        quant.putpalette(list(rgb[:192]) + [0] * 576)
        smooth = level_name != w11.LEVEL      # other levels: a plain loop of each enemy, no respawn puff
        total = PERIOD
        loop_specs: dict = {}
        if mode == 'creative':
            terrain_model = cp.terrain_model(shown['grid'], level['tileset'], worker.rom.prg, worker.assembly.label_offsets)
            recipe = json.loads(loops.read_text('utf-8')) if loops else {}
            if recipe and (recipe.get('mode') != 'creative' or recipe.get('schema') != 2 or recipe.get('level') != level_name):
                raise ValueError('Creative loop recipe must be schema 2 for this level')
            overrides = recipe.get('entries', {})
            for inst in lives:
                key = str(inst['entry'])
                actor = overrides.get(key) or cp.default_actor(inst, entries[inst['entry']]['name'], terrain_model)
                actor = {**actor, 'source': 'authored motion, timing, direction and lifecycle; pose art from source game routines and ROM CHR'}
                cp.validate_actor(actor, inst['frames'], terrain_model)
                loop_specs[key] = actor
            if set(overrides) - set(loop_specs):
                raise ValueError('Creative recipe refers to unavailable actors')
            total = cl.scene_period(list(loop_specs.values()), len(anim) * ticks, step, recipe.get('loop_frames', 0))
        elif smooth:
            # The loop must also close for the terrain, whose animation is 32 frames, or 208 in the plant infestation levels
            span = LOOP - LOOP % (len(anim) * ticks)
            consts = worker.assembly.constants
            ids = {"podoboo": consts.get("OBJ_PODOBOO"), "boss": consts.get("OBJ_BOOMBOOMJUMP"),
                   "discs": (consts.get("OBJ_ROTODISCCLOCKWISE"), consts.get("OBJ_ROTODISCCCLOCKWISE"))}
            overrides = lc.load(loops)["entries"] if loops else {}

            def visible(f):
                return any(f["oam"][4 * k] < 0xEF for k in range(64))

            def showing(inst) -> list[int]:
                """Pixels of the object that are seen over the terrain, per recorded frame."""
                base = terrain(anim[0]).convert("RGB")
                out = []
                for f in inst["frames"]:
                    rec = SimpleNamespace(oam=f["oam"], banks=f["banks"], palette=palette)
                    won = pb.won_pixels(rec, worker.rom.chr, lambda r, i: True, False)
                    origin = (f["camera_x"], f.get("camera_y", cy))
                    spots = [(x + origin[0], y + origin[1]) for x, y in won]
                    spots = [(x, y) for x, y in spots if 0 <= x < base.width and 0 <= y < base.height]
                    if not spots:
                        out.append(0)
                        continue
                    box = (min(x for x, _ in spots), min(y for _, y in spots),
                           max(x for x, _ in spots) + 1, max(y for _, y in spots) + 1)
                    before = base.crop(box)
                    after = before.copy()
                    pb.draw(after, rec, won, rgb, (origin[0] - box[0], origin[1] - box[1]))
                    out.append(sum(a != b for a, b in zip(before.getdata(), after.getdata())))
                return out

            def measure(inst) -> dict:
                """The loop the game's own recording suggests, with the reason; the user's settings are laid over it."""
                fr = inst["frames"]
                if inst.get("king"):
                    return {"mode": "cut", "start": 0, "length": len(fr),
                            "source": f"decoded: the game's Cinematic_ToadAndKing, {len(fr)} frames (five turns of its 192-frame pose cycle): "
                                      "box, typing, then the finished message; authored: the scene holds there until the loop restarts "
                                      "(the game waits for the A button); Mario not shown"}
                if inst["id"] == DRY_BONES:
                    return {"mode": "own_life", "length": span, "pad_to": span, "stomp_at": None,
                            "source": "decoded: walk, collapse, stand-up and walk back by the game's routine; authored: the one stomp"}
                if inst["id"] in ids["discs"] and len(fr) >= 60 + ROTO_CYCLE:
                    return {"mode": "cycle", "start": 60, "length": ROTO_CYCLE,
                            "source": f"decoded; the orbit was measured to repeat every {ROTO_CYCLE} frames"}
                if inst["id"] == ids["podoboo"]:
                    rises = [k for k in range(1, len(fr)) if visible(fr[k]) and not visible(fr[k - 1])]
                    if len(rises) >= 2 and rises[1] - rises[0] <= ROTO_CYCLE:
                        return {"mode": "cycle", "start": rises[0], "length": rises[1] - rises[0], "pad_to": ROTO_CYCLE,
                                "source": f"decoded jump ({rises[1] - rises[0]} frames in the game); authored: the wait in the lava is held to {ROTO_CYCLE}"}
                if inst["id"] == ids["boss"]:
                    best = None
                    for a_ in range(300, len(fr) - BOOM_CYCLE):
                        miss = abs(fr[a_]["x"] - fr[a_ + BOOM_CYCLE]["x"]) + abs(fr[a_]["y"] - fr[a_ + BOOM_CYCLE]["y"]) \
                            + (0 if fr[a_]["oam"] == fr[a_ + BOOM_CYCLE]["oam"] else 4)
                        if best is None or miss < best[0]:
                            best = (miss, a_)
                    if best and best[0] <= 8:
                        return {"mode": "cycle", "start": best[1], "length": BOOM_CYCLE,
                                "source": f"decoded; start and end poses match to {best[0]} px"}
                name = entries[inst["entry"]]["name"] or ""           # a few object ids have no name
                if "BOBOMBEXPLODE" in name and inst["removed_by_game"] and len(fr) < span:
                    # An explosion is one short life that the game removes. Repeating it back to back (it was cut to 68 frames
                    # and looped) made it explode all the time; it now explodes once per loop and is gone in between (authored).
                    return {"mode": "cut", "length": len(fr), "pad_to": span, "pad_blank": True,
                            "source": f"decoded: the game's {len(fr)}-frame explosion; authored: once per {span}-frame loop, gone in between"}
                if "PIRANHA" in name or "VENUSFIRETRAP" in name:
                    plant = lc.hidden_cycle(showing(inst), span)
                    if plant:
                        return plant
                if inst["entry"] in periodic:
                    p_ = periodic[inst["entry"]]
                    extra = lc.stretch_for(p_, span)
                    if extra is not None:
                        t0 = 200
                        start = t0 + lc.best_cut(fr[t0:], p_)[0]
                        return {"mode": "cycle", "start": start, "length": p_, "hold_at": lc.longest_hold(fr, start, p_),
                                "hold": extra, "phase": (-start) % (p_ + extra),
                                "source": f"decoded: the object repeats every {p_} frames (measured); "
                                          f"authored: its longest wait is held {extra} frame(s) longer so the cycle divides the {span}-frame loop"}
                start, jump = lc.best_cut(fr, span)
                if start:
                    return {"mode": "cut", "start": start, "length": span,
                            "source": f"decoded; the {span}-frame window of the recording whose end meets its start best (starts at frame {start}, {jump} px/pose cost; the first {span} frames would not close)"}
                return {"mode": "cut", "length": span, "source": "decoded; cut to the loop length, no cycle of its own found"}

            # Long cycles (a fire jet repeats every 472 frames) that the cut at the loop length does not close: look for a loop
            # length that each can be stretched to divide (authored: its longest wait is lengthened by a few frames)
            periodic = {}
            for inst in lives:
                if inst["id"] == worker.assembly.constants["OBJ_ENDLEVELCARD"] or inst["id"] in (DRY_BONES, *ids["discs"], ids["podoboo"], ids["boss"]):
                    continue
                nm_ = entries[inst["entry"]]["name"] or ""
                if inst.get("king"):
                    continue
                if "PIRANHA" in nm_ or "VENUSFIRETRAP" in nm_ or "BOBOMBEXPLODE" in nm_:
                    continue
                found = lc.find_period(inst["frames"])
                if found and span % found[0]:
                    periodic[inst["entry"]] = found[0]
            if periodic:
                new_loop, _ = lc.choose_loop(list(periodic.values()), [len(i["frames"]) for i in lives if i["entry"] in periodic])
                if new_loop != LOOP:
                    span = new_loop - new_loop % (len(anim) * ticks)
                if span != LOOP - LOOP % (len(anim) * ticks):
                    print(f"note: loop of {span} frames so that long cycles close ({sorted(set(periodic.values()))})")
            for inst in lives:
                if inst["id"] == worker.assembly.constants["OBJ_ENDLEVELCARD"]:
                    continue
                spec = lc.merge(measure(inst), overrides.get(str(inst["entry"])))
                if spec["mode"] == "own_life" and inst["id"] == DRY_BONES:
                    at = spec["stomp_at"] or STOMPS[0]
                    for _ in range(6):                   # tune the authored stomp so the whole life fills the loop
                        again = life(make_game, entries[inst["entry"]], width, labels, True, (max(at, 20),), height, inst.get("alone", False))
                        if not again:
                            break
                        inst["frames"], inst["loop_closed_by_walking_back"] = again["frames"], again["loop_closed_by_walking_back"]
                        inst["authored_stomps_at_life_frame"] = again["authored_stomps_at_life_frame"]
                        if spec["stomp_at"] or (again["loop_closed_by_walking_back"] and abs(len(again["frames"]) - span) <= 4):
                            break
                        at += (span - len(again["frames"])) if again["loop_closed_by_walking_back"] else -60
                    spec["stomp_at"] = max(at, 20)
                inst["spec"] = spec
                inst["frames"] = lc.apply(inst["frames"], spec)
                loop_specs[str(inst["entry"])] = {"object": entries[inst["entry"]]["name"], **spec}
            for st in STAGING.get(level_name, []):
                by_entry = {i["entry"]: i for i in lives}
                thw, watch = by_entry.get(st["object"]), by_entry.get(st["watch"])
                if not thw or not watch:
                    print(f"note: staging {st} skipped, entry not recorded")
                    continue
                tx, wf = entries[st["object"]]["x"] * 16, watch["frames"]
                starts = lc.trigger_starts([f["x"] for f in wf], tx, st["near"], span, st.get("settle", 260))
                args = (make_game, entries[st["object"]], width, labels, True, None, height, thw.get("alone", False))
                lead = (life(*args, mario_at=lambda i: False) or {}).get("lead", 0)
                again = life(*args, mario_at=lambda i: any(a + lead <= i < a + lead + st.get("hold", 4) for a in starts))
                if not again or len(again["frames"]) < span:
                    print(f"note: staging of entry {st['object']} failed, recording too short")
                    continue
                spec = {"mode": "cut", "start": 0, "length": span,
                        "source": f"decoded: the game's Thwomp routine; authored: Mario is placed at the Thwomp for {st.get('hold', 4)} frames "
                                  f"whenever entry {st['watch']} is within {st['near']} px of it, so it drops when that Dry Bones passes (drops start at loop frames {starts})"}
                thw["spec"] = lc.merge(spec, None)
                thw["frames"] = lc.apply(again["frames"], spec)
                loop_specs[str(thw["entry"])] = {"object": entries[thw["entry"]]["name"], **spec}
            lengths = lc.cycle_lengths([(i["spec"]["mode"], len(i["frames"])) for i in lives if "spec" in i], span)
            total, seams = lc.loop_length(lengths, int((loops and lc.load(loops).get("loop_frames")) or 0))
            if seams:
                print(f"note: {len(seams)} loop(s) do not divide the {total}-frame loop and restart with a seam")
        if dump_frames:
            import gzip
            import pickle
            rows = [{"entry": i["entry"], "id": i["id"], "name": entries[i["entry"]]["name"], "spec": i.get("spec"),
                     "removed_by_game": i["removed_by_game"], "slot": i["slot"], "start": list(i["start"]),
                     "mario_y": 384 - BOO_MARIO_UP if entries[i["entry"]]["id"] == labels.get("OBJ_BOO") and height <= 240 else None,
                     "frames": [{k: f[k] for k in ("x", "y", "camera_x", "camera_y", "oam", "banks", "var5") if k in f} for f in i["frames"]]}
                    for i in lives if i.get("spec") and not i.get("king")]
            dump_frames.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(dump_frames, "wb") as fh:
                pickle.dump({"schema": 1, "level": level_name, "loop_frames": total, "span": span if smooth and mode != "creative" else None,
                             "entries": rows, "palette": bytes(palette), "tileset": level["tileset"]}, fh)
            return {"level": level_name, "dumped_entries": len(rows), "loop_frames": total}
        poof_poses = pb.load_poof(library, worker.rom.chr)
        card_id = worker.assembly.constants["OBJ_ENDLEVELCARD"]
        pose_cache = {}

        def centre(f):
            xs, ys = [], []
            for i in range(64):
                if f["oam"][4 * i] < 0xEF:
                    xs.append(f["oam"][4 * i + 3]); ys.append(f["oam"][4 * i])
            if not xs:                                 # nothing drawn that frame: use the object position
                return f["x"] + 8, f["y"] + 8
            return f["camera_x"] + (min(xs) + max(xs) + 8) // 2, f.get("camera_y", cy) + (min(ys) + max(ys) + 16) // 2 + 1

        def poof(image, g: int, f):
            x, y = centre(f)
            pb.draw_poof(image, poof_poses[g], x, y, rgb)

        swap_cache: dict = {}
        king_cache: dict = {}

        def cannon_block(bank1: int, cell: tuple) -> Image.Image:
            """The 32x32 pixels of the 4-way cannon at the other angle: the level grid with its four tiles swapped, drawn the same way."""
            key = (bank1, cell)
            if key not in swap_cache:
                consts = worker.assembly.constants
                col, row = cell
                other = [row_[:] for row_ in shown["grid"]]
                now = shown["grid"][row][col]
                names = ("90", "45") if now == consts["TILE10_4WAYCANNON_90_UL"] else ("45", "90")
                for k, part in enumerate(("UL", "UR", "LL", "LR")):
                    other[row + k // 2][col + k % 2] = consts[f"TILE10_4WAYCANNON_{names[1]}_{part}"]
                image = checker.renderer.image(dict(shown, grid=other), level["tileset"],
                                               (pages0[0], pages0[1], bank1 & 0x7E, (bank1 & 0x7E) + 1), override).convert("RGBA")
                swap_cache[key] = image.crop((col * 16, row * 16, col * 16 + 32, row * 16 + 32))
            return swap_cache[key]

        def render(g: int) -> Image.Image:
            page = anim[(g // ticks) % len(anim)]
            image = terrain(page).copy()
            for inst in lives:
                if inst.get("four_way") and inst["frames"][g % len(inst["frames"])].get("cannon_phase"):
                    cell = (entries[inst["entry"]]["x"], entries[inst["entry"]]["y"])
                    image.paste(cannon_block(page, cell), (cell[0] * 16, cell[1] * 16))
            for inst in lives:
                if inst.get("king"):
                    snap = inst["king_snaps"][inst["frames"][g % len(inst["frames"])]["nt"]]
                    if snap and not king_cache.get(snap):
                        group = palette[KING_PALETTE_GROUP * 4:KING_PALETTE_GROUP * 4 + 4]
                        colours = [tuple(rgb[c * 3:c * 3 + 3]) for c in (palette[0], *group[1:])]
                        from spritemine import nametable_writes as nw
                        king_cache[snap] = nw.draw_tiles(dict(snap), worker.rom.chr, (inst["king_bank"] & 0xFE) * 1024, 0x80,
                                                         colours, (256, 240))
                    if snap:
                        image.alpha_composite(king_cache[snap], (0, max(0, len(level["tiles"]) * 16 - 192)))
            for inst in lives:
                if mode == 'creative':
                    cp.draw_actor(image, loop_specs[str(inst['entry'])], inst, g, palette,
                                  worker.rom.chr, rgb, poof_poses, pose_cache)
                    continue
                frames, n = inst["frames"], len(inst["frames"])
                if inst["id"] == card_id:                      # a roulette card: its own loop, no respawn needed
                    f = frames[CARD_SKIP + g % (n - CARD_SKIP)]   # the first frames are the card still settling
                elif smooth:
                    f = frames[g % n]
                elif g < n:
                    f = frames[g]
                elif not inst["removed_by_game"] and n <= g < n + POOF_FRAMES:
                    poof(image, g - n, frames[-1])             # authored: puff where the loop took it away
                    continue
                elif g >= PERIOD - POOF_FRAMES:
                    poof(image, g - (PERIOD - POOF_FRAMES), frames[0])   # authored: puff where it comes back
                    continue
                else:
                    continue
                rec = SimpleNamespace(oam=f["oam"], banks=f["banks"], palette=palette)
                won = pb.won_pixels(rec, worker.rom.chr, lambda r, i: True, False)
                pb.draw(image, rec, won, rgb, (f["camera_x"], f.get("camera_y", cy)))
            return image.convert("RGB").quantize(palette=quant, dither=Image.Dither.NONE)

        scene_phase = 0
        if mode == 'creative':
            if 'scene_phase' in recipe:
                scene_phase = recipe['scene_phase']
                if type(scene_phase) is not int or not 0 <= scene_phase < total or scene_phase % step:
                    raise ValueError('Creative scene phase must be an export sample within the scene duration')
            else:
                scene_phase = cl.choose_phase(total, step, lambda a,b: changed_fraction(
                    render(a).convert('RGB'), render(b).convert('RGB')))

        def export_frame(g: int) -> Image.Image:
            return render(g + scene_phase)

        output.mkdir(parents=True)
        report.mkdir(parents=True)
        delay = round(step * 1000 / sp.FRAME_RATE)
        indexes = list(range(0, total, step))
        delays = [delay] * len(indexes)
        if mode == 'creative':
            delays = [round((g+step)*1000/sp.FRAME_RATE)-round(g*1000/sp.FRAME_RATE) for g in indexes]
        gif = output / f"{level_name}_enemies_panorama.gif"
        head = export_frame(0)
        if mode == 'creative':
            if any(cl.actor_state(actor, scene_phase) != cl.actor_state(actor, scene_phase + total) for actor in loop_specs.values()):
                raise ValueError('Creative scene actor clocks fail to close')
            if head.tobytes() != export_frame(total).tobytes():
                raise ValueError('Creative scene pixels fail to close')
        head.save(gif, format="GIF", save_all=True, append_images=(export_frame(g) for g in indexes[1:]),
                  duration=sp.gif_delays(delays), loop=0, optimize=False)
        stacked = None
        if stack > 1:
            # The panorama is very wide, so a viewer scales it down until little is seen to move: the same frames cut into
            # `stack` strips laid one under another (every part of the level is shown; nothing is added).
            def strips(g: int) -> Image.Image:
                full = export_frame(g).convert("RGB")
                w = -(-full.width // stack)
                out = Image.new("RGB", (w, full.height * stack))
                for n in range(stack):
                    out.paste(full.crop((n * w, 0, min(full.width, (n + 1) * w), full.height)), (0, n * full.height))
                return out.quantize(palette=quant, dither=Image.Dither.NONE)
            stacked = output / f"{level_name}_enemies_panorama_stacked.gif"
            strips(0).save(stacked, format="GIF", save_all=True, append_images=(strips(g) for g in indexes[1:]),
                            duration=sp.gif_delays(delays), loop=0, optimize=False)
        for g in (0, total // 3):
            export_frame(g).convert("RGB").save(output / f"still_{g:04d}.png")
        names = {v: k[4:] for k, v in sorted(worker.assembly.constants.items(), reverse=True)
                 if k.startswith("OBJ_") and 0 <= v <= 0xD6}
        found = sorted({i["entry"] for i in lives if i["entry"] is not None})
        summary = {
            "schema": 1, "level": level_name, "tileset": level["tileset"], "tool_git_commit": inventory.tool_commit(),
            "labels": {"terrain": "decoded", "spawn_and_movement": "the game's own spawn and object routines on the 6502, "
                       "no Mario interaction", "sprites": "drawn by the game's own routines; art from CHR ROM; "
                       "colours from Setup_PalData"},
            "camera_speed": "0.5 px per frame, Mario parked at the screen's left edge",
            "decoded_entries": len(entries), "entries_with_an_instance": len(found),
            "entries_unreachable_by_spawn_walk": [f"{n} {entries[n]['name']}"
                                                  for n in object_spawn.unreachable(entries, bool(level["vertical"]))],
            "entries_beyond_level_width": [f"{n} {entries[n]['name']}" for n in range(len(entries)) if entries[n]["x"] * 16 >= width],
            "entries_without_an_instance": [f"{n} {entries[n]['name']}" for n in range(len(entries)) if n not in found],
            "instances": [{"entry": i["entry"], "object": names.get(i["id"], str(i["id"])), "slot": i["slot"],
                           "spawn_xy": list(i["start"]), "life_frames": len(i["frames"]), "loop": i.get("loop_how"), "spawned_alone": i.get("alone", False), "camera_override": i.get("camera_override"), "moved_from_camera_239": bool(i.get("moved_from_camera_239")), "cannon_generator": bool(i.get("cfire")),
                           "frames_with_behind_background_sprites": sum(any(f["oam"][4 * k + 2] & 0x20 for k in range(64) if f["oam"][4 * k] < 0xEF) for f in i["frames"])} for i in lives],
            "loop_frames": total, "loop_settings": loop_specs,
            "authored": "the respawn puff (SObj_Poof from the asset library) and the loop itself are authored to fit a "
                        "panorama; the game has no such respawn. Movement before that is the game's",
            "removed_by_the_game": [f"{i['entry']} {names.get(i['id'], i['id'])}" for i in lives if i["removed_by_game"]], **gf.frame_count_fields(len(indexes), gf.written_frame_count(gif)), "stacked_gif": stacked.name if stacked else None, "gif_bytes": gif.stat().st_size}
        if mode == 'creative':
            summary['labels']['spawn_and_movement'] = 'authored independent world-coordinate actor tracks; source object placements and poses from game routines'
            summary['camera_speed'] = 'none during authored playback; source camera used to recover local pose pixels'
            summary['authored'] = 'per-actor motion, direction, phases, animation selection, lifecycle and optional respawn puff'
            summary['playback_mode'] = 'creative'
            summary['scene_phase'] = scene_phase
            summary['closure'] = {'actor_states_equal_at_wrap': True, 'rendered_pixels_equal_at_wrap': True}
            (report / f'{level_name}_loops.json').write_text(json.dumps({'schema': 2, 'mode': 'creative',
                'level': level_name, 'loop_frames': total, 'background_period': len(anim) * ticks,
                'export_step': step, 'scene_phase': scene_phase, 'entries': loop_specs}, indent=1) + '\n', 'utf-8')
        elif smooth:
            lc.dump(report / f"{level_name}_loops.json", level_name, total, loop_specs)
        (report / "asset_enemies.json").write_text(json.dumps(summary, indent=1) + "\n", "utf-8")
        return summary
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("rom", type=Path)
    p.add_argument("levels", type=Path)
    p.add_argument("library", type=Path, help="Sprite library folder (catalogue.json) for the SObj_Poof puff")
    p.add_argument("output", type=Path)
    p.add_argument("report", type=Path)
    p.add_argument("--rgb-profile", type=Path, required=True)
    p.add_argument("--seed-from", type=Path, help="Capture folder with seed.txt (the run's random decorations)")
    p.add_argument("--every", type=int, default=2)
    p.add_argument("--stack", type=int, default=0, help="Also write the panorama cut into this many strips laid one under another")
    p.add_argument("--loops", type=Path, help="Loop settings JSON (as written to the report folder) laid over the measured loops")
    p.add_argument('--mode', choices=('source', 'creative'), default='source', help='Choose source or authored Creative Loop playback')
    p.add_argument("--level", default=w11.LEVEL, help="Level name in the decoded levels folder (default W101L, World 1-1)")
    p.add_argument("--no-follow-shots", action="store_true", help="cannon shots: hold the camera at the generator, as before")
    p.add_argument("--dump-frames", type=Path, help="Write the closed loop frames of every entry to this new file and stop (no panorama)")
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--reference-dir", type=Path)
    source.add_argument("--fetch-reference", action="store_true")
    a = p.parse_args(argv)
    global CFIRE_FOLLOW
    CFIRE_FOLLOW = not a.no_follow_shots
    try:
        files = inventory.read_reference_dir(a.reference_dir) if a.reference_dir else inventory.fetch_reference()
        summary = run(a.rom, a.levels, a.library, a.seed_from, a.output, a.report, files, a.rgb_profile, a.every, a.level, a.stack, a.loops, a.mode, a.dump_frames)
    except (OSError, ValueError, RuntimeError, KeyError, StopIteration, cpu6502.CpuError) as exc:
        print(f"asset_enemies: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
