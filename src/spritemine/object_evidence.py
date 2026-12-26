"""What the reference disassembly says about how some objects pick their animation frame.

Each entry was read from the object's own routine in the reference (the file and routine are recorded), not guessed from the
capture. It is used two ways: to name a captured sequence only when the capture agrees with the routine (same number of poses, same
hold length), and to give the length of one full loop to compare an exported loop with. Anything not listed here keeps a neutral
descriptive name.

``hold`` is game frames per pose, ``poses`` how many different poses the routine cycles, ``period`` frames for one full loop.
"""
from __future__ import annotations

# routine, file: what the routine does
_GROUND = ("ObjNorm_GroundTroop (PRG004)", "Objects_Frame = (Var5 >> 2) & 1; Var5 rises when Var7 += $80 carries, which is every 2nd game frame at walking speed, so the frame changes every 8 game frames")
_RED = ("ObjNorm_RedTroopa (PRG004)", "Objects_Frame = (Var5 >> 3) & 1 with Var5 incremented once per game frame")

EVIDENCE: dict[str, dict] = {}


def _add(names, action, poses, hold, basis):
    for n in names:
        EVIDENCE[n] = {"action": action, "poses": poses, "hold": hold, "period": poses * hold,
                       "routine": basis[0], "rule": basis[1]}


_add(("GREENTROOPA", "BUZZYBEATLE", "SPINY", "GOOMBA", "BIGGREENTROOPA", "BIGGOOMBA"), "walk", 2, 8, _GROUND)
_add(("REDTROOPA", "BIGREDTROOPA"), "walk", 2, 8, _RED)
_add(("PARAGOOMBA",), "flap", 2, 8, ("ObjNorm_ParaGoomba (PRG004)", "Objects_Frame = (Var5 >> 3) & 1"))
_add(("FLYINGREDPARATROOPA",), "flap", 2, 8, ("ObjNorm_FlyingRedTroopa (PRG004)", "Objects_Frame = (Var5 >> 3) & 1"))
_add(("ROTODISC", "ROTODISCCLOCKWISE", "ROTODISCCCLOCKWISE"), "spin", 2, 1,
     ("ObjNorm_RotoDisc (PRG003)", "Objects_Frame = Counter_1 & 1, so it alternates every game frame"))
_add(("PODOBOO",), "burn", 3, 4, ("ObjNorm_Podoboo (PRG005)", "frame 0,1,2 advanced every 4th tick, then back to 0"))


def name_sequence(object_name: str, seq: dict, tolerance: int = 1) -> dict | None:
    """Evidence for naming ``seq`` (a sequences.json entry of a non-player), or None when the capture does not match the routine."""
    ev = EVIDENCE.get(object_name)
    if ev is None or seq["kind"] not in ("cycle", "short") or seq.get("object_states") not in ([], ["normal"]):
        return None
    holds = list(seq["typical_hold_frames"].values())
    if len(seq["poses"]) != ev["poses"] or any(abs(h - ev["hold"]) > tolerance for h in holds):
        return None
    return ev
