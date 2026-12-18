import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m4_sprites"))
import sprite_run as sr  # noqa: E402


def stretch(run, *steps):
    return {"run": run, "slot": 0, "first_frame": 100, "frames": sum(f for _, f in steps),
            "steps": [{"pose": p, "frames": f, "object_state": 2} for p, f in steps]}


def shown(reel):
    return {s["pose"] for q in reel for s in q["steps"]}


def test_reel_shows_every_confirmed_pose():
    walk = stretch("a", (0, 8), (1, 8), (0, 8))
    squashed = stretch("b", (0, 200), (2, 500))           # a pose no other stretch has, held for a long time
    reel = sr.animation_reel([walk, squashed], 3, walk)
    assert shown(reel) == {0, 1, 2}
    assert reel[0]["steps"] == walk["steps"]              # the best stretch is as captured
    assert max(s["frames"] for s in reel[1]["steps"]) == sr.LONGEST_ADDED_HOLD


def test_reel_leaves_out_what_was_never_recorded():
    walk = stretch("a", (0, 8), (1, 8))
    assert shown(sr.animation_reel([walk], 3, None)) == {0, 1}


def test_between_poses_use_only_tiles_of_confirmed_poses():
    def pose(*tiles):
        return {"sprites": tuple((0, 0, t, t + 16, 0, ()) for t in tiles)}

    assert sr.between_poses([pose(32), pose(64)], [pose(0), pose(32)]) == [pose(32)]
