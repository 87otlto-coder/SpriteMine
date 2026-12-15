import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "m5_objects"))
import enemy_batch as eb  # noqa: E402


def test_classify_separates_generators_blocked_and_unexplained():
    out = eb.classify(["0 OBJ_CFIRE_BULLETBILL", "1 OBJ_AUTOSCROLL", "2 OBJ_HAMMERBRO", "3 OBJ_REDPIRANHA", "4 OBJ_BOOMBOOMJUMP"])
    assert out["not_enemies"] == 2 and out["blocked"] == 1
    assert eb.classify(["3 OBJ_REDPIRANHA"], vertical=True) == {"not_enemies": 0, "blocked": 0, "vertical_level": 1, "unexplained": []}
    assert out["unexplained"] == ["3 OBJ_REDPIRANHA", "4 OBJ_BOOMBOOMJUMP"]
