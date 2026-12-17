"""Synthetic tests for the uncaptured-id outcomes and the run's slot history; no game data."""
from test_sprite_library import load_tool

from spritemine import sprite_leftovers as left

FILES = {"PRG/prg001.asm": """
Table:
    .word ObjNorm_Quiet   ; Object $10 - OBJ_QUIET
    .word ObjNorm_Bare    ; Object $AB (no name in the table comment)
    .word ObjNorm_Shows   ; Object $08 - OBJ_SHOWS
ObjNorm_Quiet:
    RTS
ObjNorm_Bare:
    RTS
ObjNorm_Shows:
    STA Sprite_RAM,Y
    RTS
"""}
NAMES = {0x10: "QUIET", 0x08: "SHOWS", 0x72: "GOOMBA"}


def outcome(ident, captured=frozenset(), routines=(), cannons=None, events=None):
    return left.outcome(FILES, ident, NAMES, True, set(captured), list(routines), cannons or {}, events or {})


def test_every_cannon_fire_id_has_an_entry():
    assert set(left.CANNONS) == set(range(left.FIRST_CANNON, left.LAST_CANNON + 1))


def test_cannon_fire_reports_its_output_and_the_runs_that_set_it():
    row = outcome(0xC0, captured={0x72}, cannons={5: ["a", "b"]})
    assert row["outcome"] == "controller" and row["seen_set_in_runs"] == 2
    assert row["outputs"] == [{"kind": "object", "name": "GOOMBA", "captured": True}]


def test_projectile_routine_matches_its_tile_set_names():
    assert outcome(0xC2, routines=["SObj_Cannonball (tile set 1 of 2)"])["outputs"][0]["captured"]
    assert not outcome(0xD0)["outputs"][0]["captured"]


def test_level_event_with_no_output_lists_none():
    row = outcome(0xB6, events={3: ["a"]})
    assert row["outputs"] == [] and row["seen_set_in_runs"] == 1


def test_objects_without_a_drawer_draw_nothing_even_without_a_table_name():
    assert outcome(0x10)["outcome"] == "draws nothing"
    assert outcome(0xAB)["outcome"] == "draws nothing"


def test_object_that_could_draw_is_not_claimed_to_draw_nothing():
    assert outcome(0x08)["outcome"] == "not captured"


def test_slot_history_reads_ids_cannon_fires_and_events():
    text = ("frame,state,id,frame,cannon,event\n"
            "1,02 00,2B 72,00 00,00 05,00\n"
            "7,00 00,2B 72,00 00,00 00,07\n")
    assert load_tool().slot_history(text) == ({0x2B}, {5}, {7})


def test_worn_shoe_drawn_from_another_bank_is_set_apart():
    tool = load_tool()
    good, bad = bytes([8, 0x60, 0x53, 4, 0x0B, 0x4F]), bytes([8, 0x60, 0x53, 4, 0x4E, 0x4F])
    for owner in (("player", "big"), ("routine", "SObj_KuriboShoe")):
        assert tool.wrong_shoe_bank(owner, True, bad) and not tool.wrong_shoe_bank(owner, True, good)
    assert not tool.wrong_shoe_bank(("player", "big"), False, bad)
    assert not tool.wrong_shoe_bank(("object", 0x2B), True, bad)
