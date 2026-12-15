"""Synthetic tests for the static draw-reachability check; no game data."""
from spritemine import draw_reach as dr

FILES = {
    "PRG/prg001.asm": """
Table:
    .word ObjNorm_Quiet   ; Object $10 - OBJ_QUIET
    .word ObjNorm_Shows   ; Object $11 - OBJ_SHOWS
    .word ObjNorm_Chain   ; Object $12 - OBJ_CHAIN
ObjNorm_Quiet:
    LDA #1
    JSR Helper
    RTS
Helper:
    INC Counter
    RTS
ObjNorm_Shows:
    JSR Paint
    RTS
Paint:
    STA Sprite_RAM+3,Y
    RTS
ObjNorm_Chain:
    BEQ Skip
    JMP Elsewhere
Skip:
    LDA #0
Elsewhere:
    JSR Object_DrawIt
    RTS
Object_DrawIt:
    RTS
""",
    "PRG/objects/1-1.asm": "    .byte OBJ_QUIET, $01, $02\n",
    "PRG/prg002.asm": "    CMP #OBJ_QUIET\n    BEQ Somewhere\n",
}


def test_object_that_cannot_reach_a_drawer_draws_nothing():
    result = dr.account(FILES, 0x10)
    assert result["norm"] == ["ObjNorm_Quiet"] and result["drawers_reached"] == 0


def test_object_that_stores_into_sprite_memory_reaches_a_drawer():
    result = dr.account(FILES, 0x11)
    assert result["drawers"] == ["Paint"]


def test_walk_follows_branches_jumps_and_fall_through():
    assert dr.account(FILES, 0x12)["drawers"] == ["Object_DrawIt"]


def test_unlisted_id_is_reported_as_not_in_tables():
    assert dr.account(FILES, 0x99) == {"in_object_tables": False}


def test_references_skip_object_lists_and_report_file_and_line():
    found = dr.references(FILES, "OBJ_QUIET")
    assert found == ["PRG/prg002.asm:1: CMP #OBJ_QUIET"]
