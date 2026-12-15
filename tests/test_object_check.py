"""Synthetic tests for comparing decoded object lists with an object log; no game data."""
import pytest

from spritemine import object_check as oc

HEADER = "frame,camera_x,camera_y,mario_x,mario_y,slots\n"


def row(frame, *slots, camera=0):
    cells = list(slots) + ["0:0:0:0"] * (8 - len(slots))
    return f"{frame},{camera},0,10,20," + ",".join(cells) + "\n"


def log(*rows):
    return HEADER + "".join(rows)


def test_parse_rejects_wrong_field_count():
    with pytest.raises(ValueError):
        oc.parse_rows(HEADER + "1,2,3\n")


def test_instance_starts_when_slot_fills_and_ends_when_empty():
    rows = oc.parse_rows(log(row(1), row(2, "1:114:224:400"), row(3, "2:114:222:400"), row(4),
                             row(5, "2:114:300:400")))
    found = oc.instances(rows)
    assert [(i.ident, i.first_frame, i.x, i.y) for i in found] == [(114, 2, 224, 400), (114, 5, 300, 400)]
    assert (found[0].normal_frame, found[0].normal_x) == (3, 222)
    assert found[0].last_frame == 3


def test_new_id_in_same_slot_is_a_new_instance():
    rows = oc.parse_rows(log(row(1, "2:114:10:10"), row(2, "2:109:10:10")))
    assert [i.ident for i in oc.instances(rows)] == [114, 109]


def test_match_takes_nearest_entry_and_reports_the_rest():
    decoded = [{"id": 114, "x": 14, "y": 25}, {"id": 114, "x": 15, "y": 25}, {"id": 160, "x": 50, "y": 24}]
    rows = oc.parse_rows(log(row(1, "1:114:240:400", "1:114:900:400"), row(2, "1:77:5:5")))
    result = oc.match(decoded, oc.instances(rows))
    assert [i.x for i in result["pairs"][1]] == [240]       # 240 is the corner of the second entry
    assert result["pairs"][0] == [] and result["pairs"][2] == []
    assert sorted(i.ident for i in result["unmatched"]) == [77, 114]


def test_spawn_offsets_use_the_median_per_id():
    decoded = [{"id": 114, "x": 14, "y": 25}, {"id": 114, "x": 33, "y": 25}, {"id": 114, "x": 52, "y": 24}]
    rows = oc.parse_rows(log(row(1, "1:114:224:400"), row(2), row(3, "1:114:528:400"), row(4),
                             row(5, "1:114:832:384")))
    result = oc.match(decoded, oc.instances(rows))
    assert oc.spawn_offsets(decoded, result["pairs"]) == {114: (0, 0)}


def test_stationary_needs_same_position_either_side():
    rows = oc.parse_rows(log(row(1, "2:1:10:10"), row(2, "2:1:10:10"), row(3, "2:1:10:10"),
                             row(4, "2:1:11:10"), row(5, "2:1:12:10")))
    assert oc.stationary(rows, 0) == {2}


def test_mode_anchor():
    assert oc.mode_anchor([]) is None
    assert oc.mode_anchor([(1, 2), (1, 2), (3, 4)]) == ((1, 2), 2)


def test_resting_position_and_raised_y():
    rows = oc.parse_rows(log(row(1, "2:109:576:352"), row(2, "2:109:578:360"), row(3, "2:109:581:368"),
                             row(4, "2:109:590:368"), row(5, "2:109:593:368"), row(6, "6:109:595:352")))
    inst = oc.instances(rows)[0]
    points = oc.track(rows, inst)
    assert len(points) == 6
    assert oc.resting_position(points) == (581, 368)      # first normal frame at the common y
    assert oc.raised_y(points) == 352
    assert oc.resting_position([(1, 0, 0, 1)]) is None
    assert oc.raised_y([]) is None
