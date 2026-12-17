"""Outcome, with evidence, for each placed SMB3 object id that no run captured a sprite for.

Many ids in the level object lists are not objects. The spawn code turns ``$B4``-``$BB`` into a level
event, ``$BC``-``$D0`` into a cannon-fire slot and ``$D3``-``$D6`` into a setting. They have no art of
their own; what they produce is captured, if at all, under another object or routine. The tables below
were read from the reference (``Level_ObjectsSpawnByScroll``, ``LevelEvent_Do`` and
``CannonFire_DrawAndUpdate``), and each run records which events and cannon fires were actually set.
"""
from __future__ import annotations

from spritemine import draw_reach

FIRST_EVENT, FIRST_CANNON, LAST_CANNON = 0xB4, 0xBC, 0xD0

# id -> (what the game does with it, object ids it spawns, routines that draw its projectiles)
EVENTS = {
    0xB4: ("level event 1: jumping Cheep Cheeps", (0x76,), ()),
    0xB5: ("level event 2: Spike Cheeps float past", (0x77,), ()),
    0xB6: ("level event 3: clears Lakitu_Active so Lakitu leaves", (), ()),
    0xB8: ("level event 5: background clouds", (0x49,), ()),
    0xBA: ("level event 7: treasure box", (0x52,), ()),
    0xBB: ("level event 8: clears the level event", (), ()),
}
_BALL = ((), ("SObj_Cannonball",))
SETTINGS = {
    0xD3: ("starts auto-scroll (ObjAutoScroller_Init)", ()),
    0xD4: ("sets the map bonus type and coin count", ()),
    0xD5: ("starts the Toad and King scene", ("KingToad",)),
    0xD6: ("sets which treasure the level gives (Level_TreasureItem)", ()),
}
# cannon-fire id -> (spawned object constant names, projectile routines)
CANNONS = {
    0xBC: (("BULLETBILL",), ()), 0xBD: (("BULLETBILLHOMING",), ()), 0xBE: (("ROCKYWRENCH",), ()),
    0xBF: _BALL, 0xC0: (("GOOMBA",), ()), 0xC1: (("GOOMBA",), ()),
    **{i: _BALL for i in range(0xC2, 0xCE)},
    0xC3: (("BIGCANNONBALL",), ()), 0xCD: (("BIGCANNONBALL",), ()),
    0xCE: (("BOBOMBEXPLODE",), ()), 0xCF: (("BOBOMBEXPLODE",), ()),
    0xD0: ((), ("Laser_PrepSpritesAndHit",)),
}


def outcome(files: dict[str, str], ident: int, names: dict[int, str], ran: bool, captured: set[int],
            routines: list[str], cannon_runs: dict[int, list[str]], event_runs: dict[int, list[str]]) -> dict:
    """One id's result. ``cannon_runs``/``event_runs`` map the game's slot values to the runs that set them."""
    name = names.get(ident)
    out = {"id": f"{ident:02X}", "name": name, "ran_in_an_object_slot": ran}
    by_name = {v: k for k, v in names.items()}

    def outputs(spawned: list[int], projectiles: tuple) -> list[dict]:
        rows = [{"kind": "object", "name": names.get(i, f"{i:02X}"), "captured": i in captured} for i in spawned]
        rows += [{"kind": "routine", "name": r, "captured": any(x.startswith(r) for x in routines)}
                 for r in projectiles]
        return rows

    if FIRST_CANNON <= ident <= LAST_CANNON:
        spawned, projectiles = CANNONS[ident]
        value = ident - FIRST_CANNON + 1
        out.update(outcome="controller", does=f"cannon fire {value}: no sprite of its own",
                   outputs=outputs([by_name[s] for s in spawned if s in by_name], projectiles),
                   seen_set_in_runs=len(cannon_runs.get(value, [])))
    elif ident in EVENTS:
        does, spawned, projectiles = EVENTS[ident]
        value = ident - FIRST_EVENT + 1
        out.update(outcome="controller", does=does, outputs=outputs(list(spawned), projectiles),
                   seen_set_in_runs=len(event_runs.get(value, [])))
    elif ident in SETTINGS:
        does, projectiles = SETTINGS[ident]
        out.update(outcome="controller", does=does, outputs=outputs([], projectiles))
    else:
        out.update(draw_reach.account(files, ident))
        if name:
            out["code_references"] = draw_reach.references(files, f"OBJ_{name}")
        if out["in_object_tables"] and not out["drawers_reached"]:
            out.update(outcome="draws nothing", does="its code cannot reach a sprite-drawing routine")
        else:
            out.update(outcome="not captured", does=("ran in a slot and drew nothing in these runs"
                                                     if ran else "never ran in a slot in these runs"))
    return out
