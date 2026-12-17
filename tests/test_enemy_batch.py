import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m5_objects"))
import enemy_batch as eb  # noqa: E402


def test_classify_separates_generators_blocked_and_unexplained():
    out = eb.classify(["0 OBJ_CFIRE_BULLETBILL", "1 OBJ_AUTOSCROLL", "2 OBJ_HAMMERBRO", "3 OBJ_REDPIRANHA", "4 OBJ_BOOMBOOMJUMP"])
    assert out["not_enemies"] == 2 and out["blocked"] == 1
    assert eb.classify(["3 OBJ_REDPIRANHA"], vertical=True) == {"not_enemies": 0, "blocked": 0, "vertical_level": 1, "beyond_width": 0, "out_of_order": 0, "unexplained": []}
    assert out["unexplained"] == ["3 OBJ_REDPIRANHA", "4 OBJ_BOOMBOOMJUMP"]


def test_classify_counts_entries_placed_past_the_level_width():
    out = eb.classify(["14 OBJ_ENDLEVELCARD", "3 OBJ_REDPIRANHA"], beyond=["14 OBJ_ENDLEVELCARD"])
    assert out["beyond_width"] == 1 and out["unexplained"] == ["3 OBJ_REDPIRANHA"]


def test_classify_treats_cheep_swarm_events_as_generators():
    assert eb.classify(["1 OBJ_GREENCHEEPBEGIN"])["not_enemies"] == 1


def test_classify_counts_entries_out_of_screen_order():
    out = eb.classify(["3 OBJ_PIRANHASIDEWAYSLEFT"], unreachable=["3 OBJ_PIRANHASIDEWAYSLEFT"])
    assert out["out_of_order"] == 1 and out["unexplained"] == []
